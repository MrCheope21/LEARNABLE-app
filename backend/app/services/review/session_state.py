"""Where a session is: loading it for its owner, its current item, the wording to ask next and
the answer still waiting for an outcome. Shared by every other module of the review loop."""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.errors import NotFoundError
from app.db.types import utc_now
from app.models.course import Course
from app.models.enums import (
    MemoryState,
    SessionIntent,
)
from app.models.learning import LearningItem, QuestionFormulation
from app.models.review import Answer, ReviewSession
from app.schemas.review import (
    SessionRead,
)
from app.services.review import progress
from app.services.rewards import service as rewards

# What a list of questions needs of each item, loaded together instead of item by item.
WITH_QUESTIONS = (selectinload(LearningItem.questions), selectinload(LearningItem.review_state))
# The same for the one item on screen, in a single query.
_ONE_WITH_QUESTIONS = (joinedload(LearningItem.questions), joinedload(LearningItem.review_state))


def commit_keeping_loaded(db: Session, reread: Iterable[object] = ()) -> None:
    """Commits without dropping what is already in memory: a plain commit makes the next use of
    every object a new query. `reread` are the objects another request may change before they
    are used again: those are read afresh. A commit that fails still drops everything."""
    before, db.expire_on_commit = db.expire_on_commit, False
    try:
        db.commit()
    finally:
        db.expire_on_commit = before
    for obj in reread:
        db.expire(obj)


def get_owned_session(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> ReviewSession:
    """404 unless both the session and its Course are this user's (one query for the two)."""
    row = (
        db.execute(
            select(ReviewSession, Course.user_id)
            .join(Course, Course.id == ReviewSession.course_id, isouter=True)
            .where(ReviewSession.id == session_id)
        )
        .tuples()
        .one_or_none()
    )
    if row is None or row[0].user_id != user_id:
        raise NotFoundError("Review session not found")
    session, course_owner = row
    if course_owner != user_id:
        raise NotFoundError("Course not found")
    return session


def session_read(db: Session, session: ReviewSession) -> SessionRead:
    return SessionRead(
        id=session.id,
        course_id=session.course_id,
        intent=session.intent,
        selection_mode=session.selection_mode,
        affects_schedule=session.affects_schedule,
        chapter_id=session.chapter_id,
        topic_id=session.topic_id,
        concept_ids=[uuid.UUID(c) for c in session.concept_ids] if session.concept_ids else None,
        total=len(session.item_ids),
        position=session.position,
        xp_earned=rewards.session_xp(db, session.id),
        started_at=session.started_at,
        ended_at=session.ended_at,
    )


def current_item(db: Session, session: ReviewSession) -> LearningItem | None:
    """The item at `position`, skipping items that can no longer be asked in this session
    (deleted, taken out of training, paused, or already encoded when learning)."""
    if session.ended_at is not None:
        return None
    while session.position < len(session.item_ids):
        item_id = uuid.UUID(session.item_ids[session.position])
        item = db.get(LearningItem, item_id, options=_ONE_WITH_QUESTIONS)
        if item is not None and still_askable(session, item):
            return item
        session.position += 1
    session.ended_at = utc_now()
    return None


def still_askable(session: ReviewSession, item: LearningItem) -> bool:
    if item.course_id != session.course_id or not item.in_training or item.paused:
        return False
    if not item.questions:
        return False
    is_new = item.review_state.state is MemoryState.NEW
    if session.intent in (SessionIntent.LEARN, SessionIntent.CONSOLIDATION):
        return is_new
    if session.intent is SessionIntent.SCHEDULED_REVIEW:
        return not is_new and still_due(item)
    return not is_new


def still_due(item: LearningItem) -> bool:
    """A failed item stays due until it is answered well. One reviewed meanwhile (on another
    device, or regraded by the student) isn't: asking it again would move it up twice."""
    due_at = item.review_state.due_at
    return due_at is not None and due_at <= utc_now()


def pick_question(item: LearningItem) -> QuestionFormulation:
    """Rotate wording (spec §27, §58): the least asked, then least recently asked, formulation.
    All of them share the item's one memory state."""
    return min(
        item.questions,
        key=lambda q: (
            q.times_asked,
            q.last_asked_at.timestamp() if q.last_asked_at else 0.0,
            q.created_at.timestamp(),
        ),
    )


def pending_answer(db: Session, session: ReviewSession, item: LearningItem) -> Answer | None:
    """This session's answer to the current item that still has no outcome."""
    return db.scalar(
        select(Answer)
        .where(
            Answer.session_id == session.id,
            Answer.learning_item_id == item.id,
            Answer.final_outcome.is_(None),
            Answer.repeat_of_id.is_(None),
            Answer.created_at >= session.started_at,
        )
        .order_by(Answer.created_at.desc())
        .limit(1)
    )


def round_of(
    db: Session, session: ReviewSession, item: LearningItem
) -> tuple[int | None, int | None]:
    """CONSOLIDATION: which good answer the item is on ("Good answer 2 of 3"): it needs three,
    in a row or not, so a wrong answer doesn't move this on."""
    if session.intent is not SessionIntent.CONSOLIDATION:
        return None, None
    needed = progress.GOOD_ANSWERS_NEEDED
    return min(progress.good_answers(db, session.id, item.id) + 1, needed), needed
