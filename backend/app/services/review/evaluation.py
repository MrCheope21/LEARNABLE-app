"""One evaluation of an answer: by the AI, or by comparison for multiple choice. Returns the
evidence and never raises for an AI failure; what it means is decided by the resolver."""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.provider import AIProvider
from app.ai.schemas import (
    DrawingEvaluationRequest,
    DrawingImage,
    EvaluationOutput,
    EvaluationRequest,
)
from app.core.errors import AppError, InvalidRequestError
from app.models.course import Course
from app.models.enums import (
    EvaluationStatus,
)
from app.models.learning import LearningItem, QuestionFormulation
from app.models.review import Answer, Evaluation
from app.services import drawings
from app.services.learning import choices
from app.services.review.sources import item_passages
from app.storage.documents import DocumentStorage, StoredFileMissingError

logger = logging.getLogger(__name__)

_NOT_CONFIGURED = "AI evaluation isn't configured on this server. Grade this answer yourself."
_UNEXPECTED_FAILURE = "The answer couldn't be evaluated. Try again, or grade it yourself."


def evaluate(
    db: Session,
    provider: AIProvider | None,
    storage: DocumentStorage,
    item: LearningItem,
    answer: Answer,
    question: QuestionFormulation,
    argument: str | None = None,
) -> Evaluation:
    base = Evaluation(answer_id=answer.id, course_id=answer.course_id, user_argument=argument)
    if item.answer_format == choices.CHOICE:
        # Graded by comparing the picked options with the correct ones: no AI.
        return choices.grade(item, answer.text, base, _language(db, item))
    if provider is None:
        base.status = EvaluationStatus.NOT_CONFIGURED
        base.error_message = _NOT_CONFIGURED
        return base
    language = _language(db, item)
    passages = item_passages(db, item)
    try:
        if answer.drawing_type is not None:
            result = provider.evaluate_drawing(
                _drawing_request(storage, item, answer, question, language, argument)
            )
        else:
            result = provider.evaluate_answer(
                EvaluationRequest(
                    language=language,
                    question=question.text,
                    objective=item.objective,
                    expected_knowledge=item.expected_knowledge,
                    essential_points=list(item.essential_points),
                    passages=passages,
                    answer=answer.text,
                    user_argument=argument,
                )
            )
    except AppError as exc:
        base.status = EvaluationStatus.FAILED
        base.error_message = exc.message[:500]
        return base
    except Exception:
        logger.exception("Unexpected failure evaluating answer %s", answer.id)
        base.status = EvaluationStatus.FAILED
        base.error_message = _UNEXPECTED_FAILURE
        return base
    out, info = result.output, result.info
    base.status = EvaluationStatus.COMPLETED
    base.classification = out.classification
    base.correctness = out.correctness
    base.completeness = out.completeness
    base.conceptual_understanding = out.conceptual_understanding
    base.precision = out.precision
    base.confidence = out.confidence
    base.correct_points = list(out.correct_points)
    base.missing_points = list(out.missing_points)
    base.misconceptions = list(out.misconceptions)
    base.source_corrections = list(out.source_corrections)
    # Without passages the reference answer is the authority, and the item has one: a model that
    # still reports the material as insufficient must not leave the grade to the student.
    base.context_sufficient = out.context_sufficient or (
        answer.drawing_type is None and not passages and bool(item.expected_knowledge.strip())
    )
    base.feedback = out.feedback
    base.gap = out.gap.strip()
    base.ai_provider = info.provider[:50]
    base.ai_model = info.model[:200]
    base.ai_model_version = info.model_version[:200]
    base.prompt_version = info.prompt_version[:100]
    return base


def _language(db: Session, item: LearningItem) -> str:
    return db.scalar(select(Course.language).where(Course.id == item.course_id)) or "en"


def _drawing_request(
    storage: DocumentStorage,
    item: LearningItem,
    answer: Answer,
    question: QuestionFormulation,
    language: str,
    argument: str | None,
) -> DrawingEvaluationRequest:
    if item.reference_drawing_type is None or answer.drawing_type is None:
        raise InvalidRequestError("This question has no reference drawing to compare with.")
    try:
        reference = storage.load(drawings.reference_key(item))
        drawing = storage.load(drawings.answer_key(answer))
    except StoredFileMissingError as exc:
        raise InvalidRequestError("A drawing file is missing.") from exc
    return DrawingEvaluationRequest(
        language=language,
        question=question.text,
        objective=item.objective,
        expected_knowledge=item.expected_knowledge,
        reference=DrawingImage(reference, item.reference_drawing_type),
        drawing=DrawingImage(drawing, answer.drawing_type),
        note=answer.text,
        user_argument=argument,
    )


def evidence_of(evaluation: Evaluation) -> EvaluationOutput:
    """The stored evaluation, as the resolver's input."""
    if evaluation.classification is None:
        raise ValueError("only a completed evaluation can be resolved")
    return EvaluationOutput(
        classification=evaluation.classification,
        correctness=evaluation.correctness or 0.0,
        completeness=evaluation.completeness or 0.0,
        conceptual_understanding=evaluation.conceptual_understanding or 0.0,
        precision=evaluation.precision or 0.0,
        confidence=evaluation.confidence or 0.0,
        context_sufficient=bool(evaluation.context_sufficient),
    )
