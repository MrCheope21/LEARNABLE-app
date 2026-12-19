"""Review sessions, answers, evaluation and history (docs/PROJECT_SPEC.md §42, §49-51, §83-86)."""

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.ai.factory import get_ai_provider
from app.ai.provider import AIProvider
from app.auth.dependencies import get_current_user
from app.core.rate_limit import per_user
from app.db.session import get_db
from app.models.review import Review
from app.models.user import User
from app.schemas.review import (
    AnswerCreate,
    AnswerDetail,
    AnswerResult,
    ConsolidationPlan,
    DisputeCreate,
    HintState,
    OfflinePack,
    OfflineSync,
    OfflineSyncResult,
    OverrideCreate,
    PickCreate,
    RepeatCreate,
    ReviewQueue,
    ReviewRead,
    SessionCard,
    SessionCreate,
    SessionRead,
    SessionStarted,
)
from app.services import drawings, quota
from app.services.quota import EVALUATION, ai_quota
from app.services.review import (
    answers,
    consolidation,
    hints,
    offline,
    queues,
    results,
    sessions,
)
from app.services.review.session_state import get_owned_session, session_read
from app.storage.documents import DocumentStorage, get_document_storage

router = APIRouter(tags=["review"])

CurrentUser = Depends(get_current_user)
DB = Depends(get_db)
Provider = Depends(get_ai_provider)
Storage = Depends(get_document_storage)


@router.post(
    "/courses/{course_id}/review-sessions",
    response_model=SessionStarted,
    status_code=status.HTTP_201_CREATED,
)
def create_session(
    course_id: uuid.UUID, payload: SessionCreate, db: Session = DB, user: User = CurrentUser
) -> SessionStarted:
    """Builds the pool now and stores it (409 `empty_pool` when nothing qualifies). `first`:
    what GET /review-sessions/{id}/next would return."""
    session = sessions.create_session(db, user.id, course_id, payload)
    first = sessions.next_card(db, user.id, session.id)
    return SessionStarted(**first.session.model_dump(), first=first)


@router.get("/review-sessions/{session_id}", response_model=SessionRead)
def get_session(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> SessionRead:
    return session_read(db, get_owned_session(db, user.id, session_id))


@router.get("/concepts/{concept_id}/consolidation", response_model=ConsolidationPlan)
def consolidation_plan(
    concept_id: uuid.UUID, db: Session = DB, user: User = CurrentUser
) -> ConsolidationPlan:
    """What "I have studied this concept" would do: resume an unfinished batch, or start the
    next batch (item count, rounds and answers, shown before starting)."""
    return consolidation.plan(db, user.id, concept_id)


@router.post("/concepts/{concept_id}/consolidation", response_model=SessionRead)
def start_consolidation(
    concept_id: uuid.UUID, db: Session = DB, user: User = CurrentUser
) -> SessionRead:
    """ "I have studied this concept": resumes the unfinished batch, or starts the next one
    (each item asked three times in a row). 409 `nothing_to_consolidate` when no NEW item is
    waiting. Answer it through the usual review-session endpoints."""
    return session_read(db, consolidation.start(db, user.id, concept_id))


@router.post("/review-sessions/{session_id}/hint", response_model=HintState)
def reveal_hint(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> HintState:
    """Reveals the hint for the current question. Stored before it is returned: the answer to
    this question earns half XP, whatever the client does next. 409 `hint_unavailable` when the
    question has no hint (nothing is recorded then)."""
    return hints.reveal_hint(db, user.id, session_id)


@router.post("/review-sessions/{session_id}/concept-help", response_model=HintState)
def look_at_concept(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> HintState:
    """Records that the concept was opened before answering the current question: it counts as
    help (half XP, no level up for a right answer). Call it before showing the concept."""
    return hints.look_at_concept(db, user.id, session_id)


@router.get("/review-sessions/{session_id}/next", response_model=SessionCard)
def next_card(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> SessionCard:
    """The current question; the same one until it has an outcome or is skipped."""
    return sessions.next_card(db, user.id, session_id)


@router.post(
    "/review-sessions/{session_id}/answers",
    response_model=AnswerResult,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(per_user("answers", 600, 3600))],
)
def submit_answer(
    session_id: uuid.UUID,
    payload: AnswerCreate,
    db: Session = DB,
    user: User = CurrentUser,
    provider: AIProvider | None = Provider,
    storage: DocumentStorage = Storage,
) -> AnswerResult:
    """Stores the answer, evaluates it, resolves the outcome and applies it. Always 201 once
    the answer is stored, even if evaluation failed (`needs_self_grade`). A drawing question
    takes `drawing` (a PNG/JPEG/WebP data URL) instead of `text`; a multiple-choice question
    takes `choices`, is graded without AI and doesn't count against the AI allowance."""
    if payload.choices is None:
        quota.charge(db, user, EVALUATION)
    return answers.submit_answer(db, provider, storage, user.id, session_id, payload)


@router.get("/courses/{course_id}/review-queue", response_model=ReviewQueue)
def review_queue(course_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> ReviewQueue:
    """Every question due now, in the order they were added to the course, to choose from."""
    return queues.due_queue(db, user.id, course_id)


@router.get("/review-sessions/{session_id}/queue", response_model=ReviewQueue)
def session_queue(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> ReviewQueue:
    """The questions still to come in this session, the one on screen first."""
    return queues.session_queue(db, user.id, session_id)


@router.post("/review-sessions/{session_id}/pick", response_model=SessionCard)
def pick(
    session_id: uuid.UUID, payload: PickCreate, db: Session = DB, user: User = CurrentUser
) -> SessionCard:
    """Makes a question still to come the next one (the one that was next moves back a slot)."""
    return queues.pick(db, user.id, session_id, payload.learning_item_id)


@router.post("/review-sessions/{session_id}/skip", response_model=SessionCard)
def skip(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> SessionCard:
    return sessions.skip(db, user.id, session_id)


@router.post("/review-sessions/{session_id}/end", response_model=SessionRead)
def end_session(session_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> SessionRead:
    return sessions.end_session(db, user.id, session_id)


@router.get("/answers/{answer_id}", response_model=AnswerDetail)
def get_answer(answer_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> AnswerDetail:
    return results.get_answer(db, user.id, answer_id)


@router.post(
    "/answers/{answer_id}/evaluate",
    response_model=AnswerResult,
    dependencies=[Depends(per_user("evaluate", 60, 3600)), Depends(ai_quota(EVALUATION))],
)
def retry_evaluation(
    answer_id: uuid.UUID,
    db: Session = DB,
    user: User = CurrentUser,
    provider: AIProvider | None = Provider,
    storage: DocumentStorage = Storage,
) -> AnswerResult:
    """Evaluates again after a failed (or unconfigured) attempt."""
    return answers.retry_evaluation(db, provider, storage, user.id, answer_id)


@router.post(
    "/answers/{answer_id}/repeat",
    response_model=AnswerResult,
    dependencies=[Depends(per_user("evaluate", 60, 3600)), Depends(ai_quota(EVALUATION))],
)
def repeat_answer(
    answer_id: uuid.UUID,
    payload: RepeatCreate,
    db: Session = DB,
    user: User = CurrentUser,
    provider: AIProvider | None = Provider,
    storage: DocumentStorage = Storage,
) -> AnswerResult:
    """Review the reference answer and repeat it (409 `repeat_not_offered` otherwise). The
    repeat is evaluated: repeated well, the first answer counts as correct; not well, it is
    failed and the item goes back to level 0."""
    return answers.repeat_answer(db, provider, storage, user.id, answer_id, payload)


@router.post(
    "/answers/{answer_id}/dispute",
    response_model=AnswerResult,
    dependencies=[Depends(per_user("dispute", 30, 3600)), Depends(ai_quota(EVALUATION))],
)
def dispute(
    answer_id: uuid.UUID,
    payload: DisputeCreate,
    db: Session = DB,
    user: User = CurrentUser,
    provider: AIProvider | None = Provider,
    storage: DocumentStorage = Storage,
) -> AnswerResult:
    """A second opinion: the evaluator sees the student's objection. Changes no grade."""
    return answers.dispute(db, provider, storage, user.id, answer_id, payload)


@router.get("/answers/{answer_id}/drawing", response_class=Response)
def answer_drawing(
    answer_id: uuid.UUID,
    db: Session = DB,
    user: User = CurrentUser,
    storage: DocumentStorage = Storage,
) -> Response:
    """The drawing given as this answer (owner only)."""
    data, media_type = drawings.load_answer_drawing(db, storage, user.id, answer_id)
    return Response(data, media_type=media_type, headers={"Cache-Control": "private, no-store"})


@router.post("/answers/{answer_id}/override", response_model=AnswerResult)
def override(
    answer_id: uuid.UUID, payload: OverrideCreate, db: Session = DB, user: User = CurrentUser
) -> AnswerResult:
    """The user's own grade. Keeps the AI evaluation; see docs/API.md for replay rules."""
    return answers.override(db, user.id, answer_id, payload)


@router.get("/learning-items/{item_id}/reviews", response_model=list[ReviewRead])
def list_reviews(item_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> list[Review]:
    return results.list_item_reviews(db, user.id, item_id)


# --- Offline review (services/review/offline.py) ---


@router.get("/courses/{course_id}/offline-pack", response_model=OfflinePack)
def offline_pack(course_id: uuid.UUID, db: Session = DB, user: User = CurrentUser) -> OfflinePack:
    """The questions due in the next 7 days with their reference answers, to review offline."""
    return offline.pack(db, user.id, course_id)


@router.post(
    "/courses/{course_id}/offline-sync",
    response_model=OfflineSyncResult,
    dependencies=[Depends(per_user("offline_sync", 120, 3600))],
)
def offline_sync(
    course_id: uuid.UUID, payload: OfflineSync, db: Session = DB, user: User = CurrentUser
) -> OfflineSyncResult:
    """Self-graded answers given offline, each applied as a review at the moment it was given."""
    return offline.sync(db, user, course_id, payload.answers)
