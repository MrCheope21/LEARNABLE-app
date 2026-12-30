"""What a final outcome does, all in one transaction: the schedule, the XP and the day's
activity, and the session moving on."""

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.types import utc_now
from app.models.enums import (
    EvaluationClassification,
    MemoryState,
    ReviewOutcome,
    SessionIntent,
)
from app.models.learning import LearningItem
from app.models.review import Answer, ReviewSession
from app.models.user import User
from app.services.review import progress
from app.services.review.schedule import apply_schedule
from app.services.review.session_state import commit_keeping_loaded, current_item, still_due
from app.services.rewards import service as rewards
from app.services.scheduling.policy import Transition

logger = logging.getLogger(__name__)

# A NEW item answered AGAIN in a LEARN session is asked again at the end, at most this often.
MAX_LEARN_ATTEMPTS = 3


def commit_finalization(db: Session) -> None:
    """Commits an answer's outcome, schedule change and award together. A concurrent duplicate
    (e.g. the same evaluation retried twice at once) loses on the database's unique constraints
    and is rolled back whole: the caller then reports the state the winner stored."""
    try:
        commit_keeping_loaded(db)
    except IntegrityError:
        db.rollback()
        logger.info("finalization_conflict: a concurrent request already finalized this answer")


def apply_outcome(
    db: Session,
    session: ReviewSession,
    item: LearningItem,
    answer: Answer,
    outcome: ReviewOutcome,
    *,
    classification: EvaluationClassification | None,
) -> Transition | None:
    """Final outcome known for the first time: the attempt is complete. Schedule (if this
    session may), record XP and activity, and move the session on. `classification` is the AI
    evaluation's; None when the user graded it themselves (no correctness XP then)."""
    now = utc_now()
    answer.finalized_at = now
    state_before, due_before = item.review_state.state, item.review_state.due_at
    level_before = item.review_state.level
    # Before the schedule moves: a reviewed item is no longer the current one.
    current = current_item(db, session)
    transition = None
    if session.affects_schedule and _moves_schedule(db, session, item, answer, outcome):
        transition = apply_schedule(db, item, answer, outcome, session.intent)
    user = db.get(User, session.user_id)
    if user is not None:
        occasion = rewards.occasion_for(
            db, session, item, state_before=state_before, due_before=due_before, at=now
        )
        if session.intent is SessionIntent.SCHEDULED_REVIEW and transition is None:
            occasion = None  # the policy refused the review: nothing was reviewed
        rewards.record_attempt(
            db,
            user,
            session,
            item,
            answer,
            occasion=occasion,
            classification=classification,
            at=now,
            level=level_before,
            self_grade=outcome if classification is None else None,
        )
    if current is not None and current.id == item.id:
        if _comes_back(db, session, item, answer, outcome, transition):
            # Not done with it yet: ask again after the rest of the session.
            session.item_ids = [*session.item_ids, str(item.id)]
        session.position += 1
        if session.position >= len(session.item_ids):
            session.ended_at = utc_now()
    return transition


def _moves_schedule(
    db: Session,
    session: ReviewSession,
    item: LearningItem,
    answer: Answer,
    outcome: ReviewOutcome,
) -> bool:
    """CONSOLIDATION (the first study of an item): it must be answered well three times, in a
    row or not, before it counts as learned. Only the answer that completes the third goes
    through the policy (process_learning), so the item starts at level 1 (4 hours) at most, like
    any first success. Until then it stays NEW; the answers before are kept as answers. An
    answer given with help never counts among the three."""
    if session.intent is SessionIntent.SCHEDULED_REVIEW:
        # Reviewed on another device while this answer waited for its grade: that one counts.
        return still_due(item)
    if session.intent is not SessionIntent.CONSOLIDATION:
        return True
    return (
        progress.counts_as_good(outcome, answer.hint_used)
        and progress.good_answers(db, session.id, item.id) >= progress.GOOD_ANSWERS_NEEDED
    )


def _comes_back(
    db: Session,
    session: ReviewSession,
    item: LearningItem,
    answer: Answer,
    outcome: ReviewOutcome,
    transition: Transition | None,
) -> bool:
    """Whether the item is asked again later in this same session.

    - LEARN: until it is encoded (a few attempts at most).
    - CONSOLIDATION: after an answer that wasn't good, or was given with help. Each good answer
      (without help) uses up one of the
      item's three slots and each other answer adds one, so the slots left are always the good
      answers still needed.
    - SCHEDULED_REVIEW: a failed item is back at level 0 and must be answered well once before
      it is no longer required in this session (and not forever: see MAX_RELEARN_ATTEMPTS).
    """
    state = item.review_state
    if session.intent is SessionIntent.LEARN:
        return (
            state.state is MemoryState.NEW
            and session.item_ids.count(str(item.id)) < MAX_LEARN_ATTEMPTS
        )
    if session.intent is SessionIntent.CONSOLIDATION:
        return session.affects_schedule and not progress.counts_as_good(outcome, answer.hint_used)
    if session.intent is SessionIntent.SCHEDULED_REVIEW and transition is not None:
        return (
            state.state is MemoryState.RELEARNING
            and state.level == 0
            and progress.attempts(db, session.id, item.id) < progress.MAX_RELEARN_ATTEMPTS
        )
    return False
