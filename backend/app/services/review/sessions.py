"""Starting a session, its current card, skipping and ending it."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, InvalidRequestError, NotFoundError
from app.db.types import utc_now
from app.models.course import Chapter, Concept, Topic
from app.models.enums import (
    SessionIntent,
)
from app.models.review import ReviewSession
from app.schemas.review import (
    Card,
    CardQuestion,
    Introduction,
    PotentialXp,
    SessionCard,
    SessionCreate,
    SessionRead,
)
from app.services.courses.service import get_owned_course
from app.services.learning import choices
from app.services.review import pool
from app.services.review.hints import hint_state
from app.services.review.session_state import (
    commit_keeping_loaded,
    current_item,
    get_owned_session,
    pending_answer,
    pick_question,
    round_of,
    session_read,
)
from app.services.review.sources import item_sources
from app.services.rewards import service as rewards


def create_session(
    db: Session, user_id: uuid.UUID, course_id: uuid.UUID, payload: SessionCreate
) -> ReviewSession:
    get_owned_course(db, user_id, course_id)
    if payload.intent is SessionIntent.CONSOLIDATION:
        raise InvalidRequestError(
            "Start consolidation from its Concept: POST /concepts/{id}/consolidation.",
            details={"reason": "use_concept_consolidation"},
        )
    mode = pool.resolve_mode(payload.intent, payload.selection_mode)
    if payload.update_schedule and payload.intent is not SessionIntent.PRACTICE:
        raise InvalidRequestError(
            "update_schedule applies to PRACTICE sessions only.",
            details={"reason": "update_schedule_not_allowed"},
        )
    _check_scope(db, course_id, payload)
    now = utc_now()
    item_ids = pool.select_pool(
        db,
        course_id,
        payload.intent,
        mode,
        chapter_id=payload.chapter_id,
        topic_id=payload.topic_id,
        concept_ids=payload.concept_ids,
        item_ids=payload.learning_item_ids,
        limit=payload.limit,
        now=now,
    )
    if not item_ids:
        raise ConflictError(
            "There is nothing to study in this selection right now.",
            details={"reason": "empty_pool"},
        )
    session = ReviewSession(
        user_id=user_id,
        course_id=course_id,
        intent=payload.intent,
        selection_mode=mode,
        affects_schedule=payload.intent in (SessionIntent.LEARN, SessionIntent.SCHEDULED_REVIEW)
        or payload.update_schedule,
        chapter_id=payload.chapter_id,
        topic_id=payload.topic_id,
        concept_ids=[str(c) for c in payload.concept_ids] if payload.concept_ids else None,
        item_ids=[str(i) for i in item_ids],
        started_at=now,
    )
    db.add(session)
    commit_keeping_loaded(db)
    return session


def _check_scope(db: Session, course_id: uuid.UUID, payload: SessionCreate) -> None:
    """Scope ids must be this Course's: anything else is a 404, identical to a missing id."""
    if payload.chapter_id is not None:
        chapter = db.get(Chapter, payload.chapter_id)
        if chapter is None or chapter.course_id != course_id:
            raise NotFoundError("Chapter not found")
    if payload.topic_id is not None:
        topic = db.get(Topic, payload.topic_id)
        if topic is None or topic.course_id != course_id:
            raise NotFoundError("Topic not found")
    if payload.concept_ids:
        found = set(
            db.scalars(
                select(Concept.id).where(
                    Concept.course_id == course_id, Concept.id.in_(payload.concept_ids)
                )
            )
        )
        if found != set(payload.concept_ids):
            raise NotFoundError("Concept not found")


def next_card(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> SessionCard:
    return card_of(db, get_owned_session(db, user_id, session_id))


def card_of(db: Session, session: ReviewSession) -> SessionCard:
    """The card on screen, or `done`."""
    item = current_item(db, session)
    # position/ended_at may have moved past items that are gone.
    commit_keeping_loaded(db)
    if item is None:
        return SessionCard(session=session_read(db, session), done=True, card=None)
    question = pick_question(item)
    pending = pending_answer(db, session, item)
    concept_title = db.scalar(select(Concept.title).where(Concept.id == item.concept_id))
    introduction = None
    if session.intent is SessionIntent.LEARN:
        introduction = Introduction(
            title=item.title,
            objective=item.objective,
            expected_knowledge=item.expected_knowledge,
            essential_points=list(item.essential_points),
            sources=item_sources(db, item),
            drawing=item.answer_format == "DRAWING",
        )
    round_number, rounds_total = round_of(db, session, item)
    potential = rewards.potential(db, session, item, utc_now())
    hint = hint_state(db, session, item, question)
    return SessionCard(
        session=session_read(db, session),
        done=False,
        card=Card(
            learning_item_id=item.id,
            answer_format=item.answer_format,
            choices=[c["text"] for c in item.choices or []] or None,
            multiple=len(choices.correct_texts(item)) > 1,
            question_image=item.question_image_type is not None,
            concept_id=item.concept_id,
            concept_title=concept_title or "",
            question=CardQuestion(
                id=question.id, question_type=question.question_type, text=question.text
            ),
            introduction=introduction,
            pending_answer_id=pending.id if pending else None,
            round=round_number,
            rounds_total=rounds_total,
            potential_xp=PotentialXp(
                eligible=potential.eligible,
                level=potential.level,
                xp=potential.xp,
                xp_with_hint=potential.xp_with_hint,
            ),
            hint=hint,
        ),
    )


def skip(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> SessionCard:
    """Moves past the current item without an outcome; its memory state is untouched."""
    session = get_owned_session(db, user_id, session_id)
    if current_item(db, session) is not None:
        session.position += 1
    return card_of(db, session)


def end_session(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> SessionRead:
    session = get_owned_session(db, user_id, session_id)
    if session.ended_at is None:
        session.ended_at = utc_now()
    commit_keeping_loaded(db)
    return session_read(db, session)
