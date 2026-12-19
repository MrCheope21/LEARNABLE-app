"""Reading an answer back: its result as the API returns it, its evaluations, and an item's
review history."""

import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.learning import LearningItem, QuestionFormulation
from app.models.review import Answer, Evaluation, Review, ReviewSession
from app.schemas.review import (
    AnswerDetail,
    AnswerResult,
    ChoiceOption,
    EvaluationRead,
    Reference,
    ScheduleChange,
    XpResult,
)
from app.services.courses.service import get_owned_course
from app.services.learning import choices
from app.services.review.session_state import session_read
from app.services.review.sources import item_sources
from app.services.rewards import service as rewards
from app.services.scheduling.policy import Transition


def owned_answer(
    db: Session, user_id: uuid.UUID, answer_id: uuid.UUID
) -> tuple[Answer, ReviewSession, LearningItem]:
    answer = db.get(Answer, answer_id)
    if answer is None or answer.user_id != user_id:
        raise NotFoundError("Answer not found")
    get_owned_course(db, user_id, answer.course_id)
    session = db.get(ReviewSession, answer.session_id)
    item = db.get(LearningItem, answer.learning_item_id)
    if session is None or item is None:
        raise NotFoundError("Answer not found")
    return answer, session, item


def get_answer(db: Session, user_id: uuid.UUID, answer_id: uuid.UUID) -> AnswerDetail:
    answer, session, item = owned_answer(db, user_id, answer_id)
    result = result_of(db, answer, session, item, None)
    evaluations = db.scalars(
        select(Evaluation).where(Evaluation.answer_id == answer.id).order_by(Evaluation.created_at)
    ).all()
    return AnswerDetail(
        **result.model_dump(),
        evaluations=[EvaluationRead.model_validate(e) for e in evaluations],
        override_note=answer.override_note,
        overridden_at=answer.overridden_at,
        created_at=answer.created_at,
    )


def list_item_reviews(db: Session, user_id: uuid.UUID, item_id: uuid.UUID) -> list[Review]:
    item = db.get(LearningItem, item_id)
    if item is None:
        raise NotFoundError("Learning item not found")
    get_owned_course(db, user_id, item.course_id)
    return list(
        db.scalars(
            select(Review)
            .where(Review.learning_item_id == item.id, Review.course_id == item.course_id)
            .order_by(Review.created_at)
        )
    )


def latest_evaluation(db: Session, answer: Answer) -> Evaluation | None:
    """The latest first-line evaluation: never a second opinion, which can't stand in for it."""
    return db.scalar(
        select(Evaluation)
        .where(Evaluation.answer_id == answer.id, Evaluation.user_argument.is_(None))
        .order_by(Evaluation.created_at.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class _Shown:
    """The evaluations shown with an answer, the latest of each kind."""

    first: Evaluation | None
    # Asked for after an objection. The two never stand in for each other.
    second_opinion: Evaluation | None
    # Of the student's repeat of this answer, if they repeated it.
    repeat: Evaluation | None


def _evaluations_shown(db: Session, answer: Answer) -> _Shown:
    """All three in one query: an answer has a handful of evaluations at most."""
    repeats = select(Answer.id).where(Answer.repeat_of_id == answer.id)
    newest_first = db.scalars(
        select(Evaluation)
        .where(or_(Evaluation.answer_id == answer.id, Evaluation.answer_id.in_(repeats)))
        .order_by(Evaluation.created_at.desc())
    ).all()
    own = [e for e in newest_first if e.answer_id == answer.id]
    return _Shown(
        first=next((e for e in own if e.user_argument is None), None),
        second_opinion=next((e for e in own if e.user_argument is not None), None),
        repeat=next((e for e in newest_first if e.answer_id != answer.id), None),
    )


def question_of(db: Session, answer: Answer) -> QuestionFormulation:
    question = db.get(QuestionFormulation, answer.question_formulation_id)
    if question is None:
        raise NotFoundError("Question not found")
    return question


def _read(evaluation: Evaluation | None) -> EvaluationRead | None:
    return EvaluationRead.model_validate(evaluation) if evaluation else None


def result_of(
    db: Session,
    answer: Answer,
    session: ReviewSession,
    item: LearningItem,
    transition: Transition | None,
) -> AnswerResult:
    shown = _evaluations_shown(db, answer)
    schedule = None
    if transition is not None:
        schedule = ScheduleChange(
            previous_state=transition.before.state,
            previous_level=transition.before.level,
            previous_due_at=transition.before.due_at,
            next_state=transition.after.state,
            next_level=transition.after.level,
            next_due_at=transition.after.due_at,
            lateness_seconds=int(transition.lateness.total_seconds()),
        )
    return AnswerResult(
        answer_id=answer.id,
        learning_item_id=answer.learning_item_id,
        question_formulation_id=answer.question_formulation_id,
        intent=answer.intent,
        text=answer.text,
        evaluation=_read(shown.first),
        second_opinion=_read(shown.second_opinion),
        repeat=_read(shown.repeat),
        resolved_outcome=answer.resolved_outcome,
        resolver_version=answer.resolver_version,
        override_outcome=answer.override_outcome,
        final_outcome=answer.final_outcome,
        needs_self_grade=answer.final_outcome is None,
        needs_repeat=answer.repeat_offered
        and answer.repeated_at is None
        and answer.final_outcome is None,
        schedule=schedule,
        reference=Reference(
            expected_knowledge=item.expected_knowledge,
            essential_points=list(item.essential_points),
            sources=item_sources(db, item),
            drawing=item.answer_format == "DRAWING",
            choices=[ChoiceOption(**c) for c in item.choices] if item.choices else None,
            picked=choices.picked_positions(item, answer.text) if item.choices else [],
        ),
        session=session_read(db, session),
        consolidation_round=answer.consolidation_round,
        hint_used=answer.hint_used,
        concept_opened=answer.concept_opened,
        xp=_xp_result(db, answer),
        has_drawing=answer.drawing_type is not None,
    )


def _xp_result(db: Session, answer: Answer) -> XpResult | None:
    """The award decided when the answer was finalized; null before that, and for attempts
    that weren't XP-eligible (learning with the answer shown, practice)."""
    award = rewards.award_for(db, answer.id)
    if award is None:
        return None
    return XpResult(
        reason=award.reason,
        correct=award.correct,
        ordinal=award.ordinal,
        level=award.level,
        base_xp=award.base_xp,
        hint_used=award.hint_used,
        xp=award.xp,
    )
