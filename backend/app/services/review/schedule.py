"""Moving an item's memory state through the SchedulingPolicy, and the history row of each
move."""

import logging
from dataclasses import replace

from sqlalchemy.orm import Session

from app.db.types import utc_now
from app.models.enums import (
    MemoryState,
    ReviewOutcome,
    SessionIntent,
)
from app.models.learning import LearningItem
from app.models.review import Answer, Review
from app.services.scheduling.policy import SchedulingError, Transition
from app.services.scheduling.store import (
    policy_for,
    snapshot_from_json,
    snapshot_of,
    snapshot_to_json,
    store,
)

logger = logging.getLogger(__name__)


def _held(answer: Answer) -> bool:
    """Whether a success keeps the item at its level: a hint was used, or the answer was only a
    near miss and had to be repeated (owner decision, 2026-12-19)."""
    return answer.hint_used or answer.repeat_offered


def apply_schedule(
    db: Session,
    item: LearningItem,
    answer: Answer,
    outcome: ReviewOutcome,
    intent: SessionIntent,
) -> Transition | None:
    state = item.review_state
    policy = policy_for(state)
    before = snapshot_of(state)
    reviewed_at = utc_now()
    try:
        if before.state is MemoryState.NEW:
            transition = policy.process_learning(before, outcome, reviewed_at)
        else:
            transition = policy.process_review(
                before,
                outcome,
                reviewed_at,
                assisted=_held(answer),
                concept_opened=answer.concept_opened,
            )
    except SchedulingError:
        logger.warning("scheduling_refused item=%s intent=%s", item.id, intent)
        return None
    store(state, transition.after)
    add_history(db, item, answer, intent, transition, policy.name, policy.version, None)
    return transition


def replay(
    db: Session, item: LearningItem, answer: Answer, applied: Review, outcome: ReviewOutcome
) -> Transition | None:
    """Re-runs the original transition with the user's outcome, from the stored state and at
    the original review time."""
    state = item.review_state
    policy = policy_for(state)
    before = snapshot_from_json(applied.previous_snapshot)
    try:
        if before.state is MemoryState.NEW:
            transition = policy.process_learning(before, outcome, applied.reviewed_at)
        else:
            transition = policy.process_review(
                before,
                outcome,
                applied.reviewed_at,
                assisted=_held(answer),
                concept_opened=answer.concept_opened,
            )
    except SchedulingError:
        return None
    # A pause that happened since the answer is kept.
    after = transition.after
    if state.paused_at is not None and after.paused_at is None:
        after = replace(after, paused_at=state.paused_at)
    store(state, after)
    applied.superseded = True
    add_history(db, item, answer, applied.intent, transition, policy.name, policy.version, applied)
    return transition


def add_history(
    db: Session,
    item: LearningItem,
    answer: Answer,
    intent: SessionIntent,
    t: Transition,
    policy_name: str,
    policy_version: str,
    supersedes: Review | None,
) -> None:
    db.add(
        Review(
            course_id=item.course_id,
            learning_item_id=item.id,
            answer_id=answer.id,
            intent=intent,
            outcome=t.outcome,
            previous_state=t.before.state,
            previous_level=t.before.level,
            previous_due_at=t.before.due_at,
            next_state=t.after.state,
            next_level=t.after.level,
            next_due_at=t.after.due_at,
            reviewed_at=t.reviewed_at,
            lateness_seconds=int(t.lateness.total_seconds()),
            scheduling_policy=policy_name,
            scheduling_policy_version=policy_version,
            previous_snapshot=snapshot_to_json(t.before),
            supersedes_review_id=supersedes.id if supersedes else None,
        )
    )
