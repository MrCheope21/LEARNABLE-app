"""Review sessions: the learning loop (docs/PROJECT_SPEC.md §42, §49-51, §83-86).

    answer → Evaluation (AI evidence, kept as written) → ReviewOutcomeResolver (deterministic)
    → resolved outcome → [user override] → final outcome → SchedulingPolicy → Review row

Session intent decides what an answer may change:
- LEARN: encodes NEW items. Success initializes the schedule; AGAIN leaves the item NEW and
  asks it again later in the same session (up to MAX_LEARN_ATTEMPTS).
- SCHEDULED_REVIEW: due items; every final outcome goes through the SchedulingPolicy.
- PRACTICE: deliberate practice; answers are evaluated and kept but never touch memory state,
  unless the session was created with `update_schedule`.
- EXAM: not available yet (Phase 15); it must never affect the schedule by accident.

- CONSOLIDATION: "I have studied this concept". Each selected NEW item is asked three times in
  a row (three rounds, feedback after each); only the last round moves the schedule, once, as
  an encoding (docs/SCHEDULING.md §4a).

When an evaluation can't decide (AI failed or not configured, insufficient context, uncertain),
the answer is kept with no outcome and the item stays current: the user retries the evaluation,
grades it themselves, or skips it. An answer is never lost (spec §79).

The first final outcome of an answer also records its XP and the day's activity
(app/services/rewards), in the same transaction.

This module is the answer's own path: give it, evaluate it again, dispute it, override it, repeat
it. Around it: `sessions` (start, next card, skip, end), `queues` (what is due or still to come,
pick), `hints`, `evaluation` (the AI call), `grading` (what an outcome does), `schedule` (memory
state and history), `results` (reading answers back), `session_state` and `sources` (shared).
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.provider import AIProvider
from app.core.errors import ConflictError, InvalidRequestError
from app.db.types import utc_now
from app.models.enums import (
    AnswerMethod,
    EvaluationStatus,
    ReviewOutcome,
    SessionIntent,
)
from app.models.learning import LearningItem, QuestionFormulation
from app.models.review import Answer, Evaluation, Review, ReviewSession
from app.models.user import User
from app.schemas.review import (
    AnswerCreate,
    AnswerResult,
    DisputeCreate,
    OverrideCreate,
    RepeatCreate,
)
from app.services import drawings
from app.services.evaluation.resolver import RESOLVER_VERSION, repeat_offered, resolve_outcome
from app.services.learning import choices
from app.services.review.evaluation import evaluate, evidence_of
from app.services.review.grading import apply_outcome, commit_finalization
from app.services.review.results import latest_evaluation, owned_answer, question_of, result_of
from app.services.review.schedule import replay
from app.services.review.session_state import (
    commit_keeping_loaded,
    current_item,
    get_owned_session,
    pending_answer,
    round_of,
)
from app.services.rewards import service as rewards
from app.services.scheduling.policy import Transition
from app.storage.documents import DocumentStorage

MAX_SECOND_OPINIONS = 3


def submit_answer(
    db: Session,
    provider: AIProvider | None,
    storage: DocumentStorage,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    payload: AnswerCreate,
) -> AnswerResult:
    session = get_owned_session(db, user_id, session_id)
    item = current_item(db, session)
    if item is None:
        db.commit()
        raise ConflictError("This session is finished.", details={"reason": "session_finished"})
    question = next((q for q in item.questions if q.id == payload.question_formulation_id), None)
    if question is None:
        raise ConflictError(
            "That question isn't the current one in this session.",
            details={"reason": "not_current_question"},
        )
    pending = pending_answer(db, session, item)
    if pending is not None:
        raise ConflictError(
            "The previous answer to this question still needs an outcome.",
            details={"reason": "answer_pending", "answer_id": str(pending.id)},
        )

    drawing = _drawn_answer(item, payload)
    text = payload.text
    if item.answer_format == choices.CHOICE:
        text = choices.answer_text(item, payload.choices or [])
    now = utc_now()
    round_number, _ = round_of(db, session, item)
    help_used = rewards.hint_for_slot(db, session.id, session.position)
    answer = Answer(
        id=uuid.uuid4(),
        user_id=user_id,
        course_id=session.course_id,
        session_id=session.id,
        learning_item_id=item.id,
        question_formulation_id=question.id,
        intent=session.intent,
        method=payload.method,
        text=text,
        created_at=now,
        consolidation_round=round_number,
        # Decided by the server from the stored reveal, never by the client.
        hint_used=help_used is not None,
        concept_opened=help_used is not None and help_used.concept_opened,
        drawing_type=drawing[1] if drawing else None,
    )
    if drawing:
        # Stored before the row is committed: an answer never points at a missing drawing.
        storage.save(drawings.answer_key(answer), drawing[0])
    question.times_asked += 1
    question.last_asked_at = now
    db.add(answer)
    # Committed before the AI call: the answer is safe whatever happens next, and no
    # transaction is held open while the model thinks. The session and the memory state are read
    # again afterwards: another request may have moved them meanwhile.
    commit_keeping_loaded(db, reread=(session, item.review_state))

    transition = _evaluate_and_apply(db, provider, storage, session, item, answer, question)
    commit_finalization(db)
    return result_of(db, answer, session, item, transition)


def _drawn_answer(item: LearningItem, payload: AnswerCreate) -> tuple[bytes, str] | None:
    """The drawing of a drawing question; nothing for a text question, which needs words."""
    if item.answer_format == choices.CHOICE:
        options = len(item.choices or [])
        if not payload.choices or any(i >= options for i in payload.choices):
            raise InvalidRequestError("Pick at least one of the options.")
        return None
    if payload.choices is not None:
        raise InvalidRequestError("This question isn't multiple choice.")
    if item.answer_format == "DRAWING":
        if not payload.drawing:
            raise InvalidRequestError("This question is answered by drawing: send the drawing.")
        return drawings.decode_data_url(payload.drawing)
    if payload.drawing is not None:
        raise InvalidRequestError("This question is answered in words, not by drawing.")
    if not payload.text.strip():
        raise InvalidRequestError("Write an answer first.")
    return None


def _evaluate_and_apply(
    db: Session,
    provider: AIProvider | None,
    storage: DocumentStorage,
    session: ReviewSession,
    item: LearningItem,
    answer: Answer,
    question: QuestionFormulation,
) -> Transition | None:
    evaluation = evaluate(db, provider, storage, item, answer, question)
    db.add(evaluation)
    if evaluation.status is not EvaluationStatus.COMPLETED:
        return None
    evidence = evidence_of(evaluation)
    outcome = resolve_outcome(evidence)
    answer.resolved_outcome = outcome
    answer.resolver_version = RESOLVER_VERSION
    if outcome is None:
        return None  # inconclusive: the user grades it
    if (
        session.intent is not SessionIntent.PRACTICE
        and answer.drawing_type is None
        and item.answer_format != choices.CHOICE
        and repeat_offered(evidence, outcome)
    ):
        # Green on 3 of 4 scores but not a GOOD: not graded yet. The student reviews the
        # reference and repeats the answer (repeat_answer), and it then counts as correct.
        answer.repeat_offered = True
        return None
    answer.final_outcome = outcome
    return apply_outcome(
        db, session, item, answer, outcome, classification=evaluation.classification
    )


def retry_evaluation(
    db: Session,
    provider: AIProvider | None,
    storage: DocumentStorage,
    user_id: uuid.UUID,
    answer_id: uuid.UUID,
) -> AnswerResult:
    answer, session, item = owned_answer(db, user_id, answer_id)
    if answer.final_outcome is not None:
        raise ConflictError(
            "This answer already has an outcome.", details={"reason": "already_graded"}
        )
    latest = latest_evaluation(db, answer)
    if latest is not None and latest.status is EvaluationStatus.COMPLETED:
        raise ConflictError(
            "This answer was evaluated but the result was inconclusive: grade it yourself.",
            details={"reason": "evaluation_inconclusive"},
        )
    transition = _evaluate_and_apply(
        db, provider, storage, session, item, answer, question_of(db, answer)
    )
    commit_finalization(db)
    return result_of(db, answer, session, item, transition)


def dispute(
    db: Session,
    provider: AIProvider | None,
    storage: DocumentStorage,
    user_id: uuid.UUID,
    answer_id: uuid.UUID,
    payload: DisputeCreate,
) -> AnswerResult:
    """Asks the evaluator again with the student's objection. The result is stored and shown
    beside the first evaluation; it never changes the outcome, the schedule or XP: if the
    student agrees with it, they grade the answer themselves (override)."""
    answer, session, item = owned_answer(db, user_id, answer_id)
    if item.answer_format == choices.CHOICE:
        raise ConflictError(
            "A multiple-choice answer is checked against the correct options: grade it "
            "yourself if you disagree.",
            details={"reason": "choice_question"},
        )
    first = latest_evaluation(db, answer)
    if first is None or first.status is not EvaluationStatus.COMPLETED:
        raise ConflictError(
            "There is no completed evaluation to dispute yet.",
            details={"reason": "nothing_to_dispute"},
        )
    asked = db.scalar(
        select(func.count())
        .select_from(Evaluation)
        .where(Evaluation.answer_id == answer.id, Evaluation.user_argument.is_not(None))
    )
    if (asked or 0) >= MAX_SECOND_OPINIONS:
        raise ConflictError(
            "This answer already had the maximum number of second opinions.",
            details={"reason": "dispute_limit"},
        )
    question = question_of(db, answer)
    db.add(
        evaluate(db, provider, storage, item, answer, question, argument=payload.argument.strip())
    )
    commit_keeping_loaded(db)
    return result_of(db, answer, session, item, None)


def override(
    db: Session, user_id: uuid.UUID, answer_id: uuid.UUID, payload: OverrideCreate
) -> AnswerResult:
    """The user's own grade (task §5.6). The AI evaluation and the resolved outcome are kept as
    they were. If the answer already moved the schedule, the transition is replayed from the
    stored previous state with the new outcome, as a new history row superseding the old one;
    allowed only while it is the item's latest review, so later history is never rewritten."""
    answer, session, item = owned_answer(db, user_id, answer_id)
    if answer.final_outcome == payload.outcome:
        return result_of(db, answer, session, item, None)

    transition: Transition | None = None
    if answer.final_outcome is None:
        _set_override(answer, payload)
        # The user's grade completes the attempt and earns XP like an AI-correct answer.
        transition = apply_outcome(db, session, item, answer, payload.outcome, classification=None)
    else:
        applied = db.scalar(
            select(Review).where(Review.answer_id == answer.id, Review.superseded.is_(False))
        )
        if applied is not None:
            latest = db.scalar(
                select(Review)
                .where(Review.learning_item_id == item.id, Review.superseded.is_(False))
                .order_by(Review.created_at.desc())
                .limit(1)
            )
            if latest is None or latest.id != applied.id:
                raise ConflictError(
                    "This item has been reviewed again since; that answer can't be regraded.",
                    details={"reason": "later_reviews_exist"},
                )
            transition = replay(db, item, answer, applied, payload.outcome)
        _set_override(answer, payload)
        # A regrade to a success earns the XP the answer didn't get (never taken back).
        user = db.get(User, user_id)
        if user is not None:
            rewards.regrade(db, user, item, answer, utc_now())
    commit_finalization(db)
    return result_of(db, answer, session, item, transition)


def repeat_answer(
    db: Session,
    provider: AIProvider | None,
    storage: DocumentStorage,
    user_id: uuid.UUID,
    answer_id: uuid.UUID,
    payload: RepeatCreate,
) -> AnswerResult:
    """The student reviewed the reference answer and repeated it, and the repeat is evaluated
    like any answer. Repeated well (GOOD): the first answer counts as correct, with the full XP,
    and the item keeps its level. Not well: the first answer is failed (AGAIN), the item goes
    back to level 0 and must be answered well again. The AI's own evaluation of the first answer
    and its resolved outcome stay as they were, for the record. If the repeat can't be judged,
    the student grades the first answer themselves."""
    answer, session, item = owned_answer(db, user_id, answer_id)
    if not answer.repeat_offered:
        raise ConflictError(
            "This answer can't be repeated.", details={"reason": "repeat_not_offered"}
        )
    if answer.final_outcome is not None:
        raise ConflictError(
            "This answer already has its grade.", details={"reason": "already_graded"}
        )
    question = question_of(db, answer)
    now = utc_now()
    answer.repeat_text = payload.text
    answer.repeated_at = now
    repeat = Answer(
        id=uuid.uuid4(),
        user_id=user_id,
        course_id=answer.course_id,
        session_id=answer.session_id,
        learning_item_id=answer.learning_item_id,
        question_formulation_id=answer.question_formulation_id,
        intent=answer.intent,
        method=AnswerMethod.TEXT,
        text=payload.text,
        created_at=now,
        repeat_of_id=answer.id,
    )
    db.add(repeat)
    commit_keeping_loaded(db, reread=(session, answer, item.review_state))

    evaluation = evaluate(db, provider, storage, item, repeat, question)
    db.add(evaluation)
    judged = (
        resolve_outcome(evidence_of(evaluation))
        if evaluation.status is EvaluationStatus.COMPLETED
        else None
    )
    repeat.resolved_outcome = judged
    repeat.resolver_version = RESOLVER_VERSION
    if judged is None:
        # Can't tell how well it was repeated: the first answer waits for the student's grade.
        commit_finalization(db)
        return result_of(db, answer, session, item, None)
    outcome = ReviewOutcome.GOOD if judged is ReviewOutcome.GOOD else ReviewOutcome.AGAIN
    answer.final_outcome = outcome
    # classification=None credits the attempt like a grade the student gave: a GOOD earns XP as
    # a correct answer, an AGAIN earns none.
    transition = apply_outcome(db, session, item, answer, outcome, classification=None)
    commit_finalization(db)
    return result_of(db, answer, session, item, transition)


def _set_override(answer: Answer, payload: OverrideCreate) -> None:
    answer.override_outcome = payload.outcome
    answer.override_note = payload.note
    answer.overridden_at = utc_now()
    answer.final_outcome = payload.outcome
