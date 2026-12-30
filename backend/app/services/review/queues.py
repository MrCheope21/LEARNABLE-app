"""The questions due now or still to come in a session, and picking the one to answer next."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.db.types import utc_now
from app.models.course import Chapter, Concept, Topic
from app.models.enums import (
    MemoryState,
    SessionIntent,
)
from app.models.learning import LearningItem, ReviewState
from app.models.review import ReviewSession
from app.models.rewards import HintReveal
from app.schemas.review import (
    QueueItem,
    ReviewQueue,
    SessionCard,
)
from app.services.courses.service import get_owned_course
from app.services.review import pool
from app.services.review.session_state import (
    WITH_QUESTIONS,
    commit_keeping_loaded,
    current_item,
    get_owned_session,
    pick_question,
    still_askable,
)
from app.services.review.sessions import card_of


def _titles(
    db: Session, course_id: uuid.UUID, item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, str, str]]:
    """Concept id → its chapter, topic and concept titles, for these items of one Course."""
    rows = db.execute(
        select(Concept.id, Chapter.title, Topic.title, Concept.title)
        .join(Topic, Topic.id == Concept.topic_id)
        .join(Chapter, Chapter.id == Concept.chapter_id)
        .where(
            Concept.course_id == course_id,
            Concept.id.in_(select(LearningItem.concept_id).where(LearningItem.id.in_(item_ids))),
        )
    ).tuples()
    return {concept_id: (chapter, topic, concept) for concept_id, chapter, topic, concept in rows}


def _queue_item(
    item: LearningItem,
    titles: dict[uuid.UUID, tuple[str, str, str]],
    now: datetime,
    current: bool = False,
) -> QueueItem:
    question = pick_question(item)
    state = item.review_state
    chapter, topic, concept = titles.get(item.concept_id, ("", "", ""))
    overdue = 0
    if state.due_at is not None and state.due_at < now:
        overdue = (now - state.due_at).days
    return QueueItem(
        learning_item_id=item.id,
        question=question.text,
        chapter_id=item.chapter_id,
        chapter_title=chapter,
        topic_id=item.topic_id,
        topic_title=topic,
        concept_id=item.concept_id,
        concept_title=concept,
        level=state.level,
        marked_hard=state.marked_hard,
        overdue_days=overdue,
        current=current,
    )


def due_queue(db: Session, user_id: uuid.UUID, course_id: uuid.UUID) -> ReviewQueue:
    """Every question due for review now, in the order they were added to the course (chapter,
    topic, concept, question): what a scheduled review would ask, to choose from."""
    get_owned_course(db, user_id, course_id)
    now = utc_now()
    stmt = pool.eligible_items(course_id).where(
        ReviewState.state != MemoryState.NEW,
        ReviewState.due_at <= now,
        ReviewState.paused_at.is_(None),
    )
    items = db.scalars(stmt.options(*WITH_QUESTIONS)).all()
    titles = _titles(db, course_id, [i.id for i in items])
    return ReviewQueue(total=len(items), items=[_queue_item(i, titles, now) for i in items])


def session_queue(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> ReviewQueue:
    """The questions still to come in a running session (the one on screen first), to pick from."""
    session = get_owned_session(db, user_id, session_id)
    _check_pickable(session)
    now = utc_now()
    first = current_item(db, session)
    current_id = first.id if first else None
    commit_keeping_loaded(db)
    # An item can come back later in the session: each is listed once, where it comes first.
    ids = list(dict.fromkeys(uuid.UUID(raw) for raw in session.item_ids[session.position :]))
    found = {
        item.id: item
        for item in db.scalars(
            select(LearningItem).where(LearningItem.id.in_(ids)).options(*WITH_QUESTIONS)
        )
    }
    titles = _titles(db, session.course_id, ids)
    items = [
        _queue_item(item, titles, now, current=item.id == current_id)
        for item in (found[i] for i in ids if i in found)
        if still_askable(session, item)
    ]
    return ReviewQueue(total=len(items), items=items)


def _check_pickable(session: ReviewSession) -> None:
    if session.intent is SessionIntent.CONSOLIDATION:
        raise ConflictError(
            "Consolidation asks each question in a fixed order.",
            details={"reason": "pick_not_available"},
        )
    if session.ended_at is not None:
        raise ConflictError("This session is finished.", details={"reason": "session_finished"})


def pick(db: Session, user_id: uuid.UUID, session_id: uuid.UUID, item_id: uuid.UUID) -> SessionCard:
    """Makes a question that is still to come the next one. The question that was next moves
    to the following slot: nothing is dropped, nothing is answered or skipped."""
    session = get_owned_session(db, user_id, session_id)
    _check_pickable(session)
    remaining = list(session.item_ids[session.position :])
    wanted = str(item_id)
    if wanted not in remaining:
        raise NotFoundError("That question isn't left in this session")
    offset = remaining.index(wanted)
    remaining.pop(offset)
    session.item_ids = [*session.item_ids[: session.position], wanted, *remaining]
    _move_help(db, session, session.position + offset)
    return card_of(db, session)


def _move_help(db: Session, session: ReviewSession, picked_slot: int) -> None:
    """The help already shown follows its question: the picked one comes first, those before it
    go one slot down."""
    first = session.position
    shown = db.scalars(
        select(HintReveal).where(
            HintReveal.session_id == session.id, HintReveal.slot.between(first, picked_slot)
        )
    ).all()
    if picked_slot == first or not shown:
        return
    moved = {row: first if row.slot == picked_slot else row.slot + 1 for row in shown}
    # Out of the way first: a slot holds one row at a time.
    for row in shown:
        row.slot = -1 - row.slot
    db.flush()
    for row, slot in moved.items():
        row.slot = slot
    db.flush()
