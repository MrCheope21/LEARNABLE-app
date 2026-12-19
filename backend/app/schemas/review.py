from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    AnswerMethod,
    EvaluationClassification,
    EvaluationStatus,
    MemoryState,
    QuestionType,
    ReviewOutcome,
    SelectionMode,
    SessionIntent,
    XpReason,
)
from app.schemas.common import InputModel, UTCTimestamp
from app.schemas.curriculum import ProposalSource


class SessionCreate(InputModel):
    intent: SessionIntent
    # Defaults per intent: LEARN → NEW, SCHEDULED_REVIEW → DUE, PRACTICE → COURSE_ORDER.
    selection_mode: SelectionMode | None = None
    chapter_id: UUID | None = None
    topic_id: UUID | None = None
    concept_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=200)
    # For selection_mode SELECTED.
    learning_item_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    limit: int = Field(default=20, ge=1, le=100)
    # PRACTICE only: let answers move the schedule. Off by default: practice never changes
    # memory state unless the user asks for it.
    update_schedule: bool = False


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    intent: SessionIntent
    selection_mode: SelectionMode
    affects_schedule: bool
    chapter_id: UUID | None
    topic_id: UUID | None
    concept_ids: list[UUID] | None = None
    total: int
    position: int
    # XP awarded for this session's answers so far.
    xp_earned: int = 0
    started_at: UTCTimestamp
    ended_at: UTCTimestamp | None


class CardQuestion(BaseModel):
    id: UUID
    question_type: QuestionType
    text: str


class Introduction(BaseModel):
    """LEARN only: what to encode, shown before the first retrieval."""

    title: str
    objective: str
    expected_knowledge: str
    essential_points: list[str]
    sources: list[ProposalSource]
    # The answer is a reference drawing (GET /learning-items/{id}/reference-drawing).
    drawing: bool = False


class PotentialXp(BaseModel):
    """What a correct answer to this card would earn, decided by the server (never sent back
    by the client). Not eligible: learning with the answer shown, practice, a review of an item
    that isn't due, or an item past its three XP-eligible consolidation rounds."""

    eligible: bool
    # The item's level now: a correct answer earns 10 * (level + 1).
    level: int
    xp: int
    xp_with_hint: int


class HintState(BaseModel):
    # Whether a hint exists for this question (a cue can be cut from its reference answer).
    available: bool
    # The hint's words were shown for this question slot. Stored on the server.
    revealed: bool
    text: str | None
    # What the hint shows once revealed: how many key points the answer covers and a few key terms.
    point_count: int | None = None
    terms: list[str] = []
    # Help was used for this question slot (the hint, or the concept looked at before answering):
    # the answer earns half XP and, if right, keeps the item at its level.
    helped: bool = False
    # The concept was opened: a right answer drops the item one level instead.
    concept_opened: bool = False


class Card(BaseModel):
    learning_item_id: UUID
    concept_id: UUID
    concept_title: str
    question: CardQuestion
    introduction: Introduction | None
    # An answer to this item that still has no outcome (evaluation failed or undecided):
    # retry its evaluation, grade it yourself, or skip.
    pending_answer_id: UUID | None
    # CONSOLIDATION: "Round {round} of {rounds_total}" for this item; null otherwise.
    round: int | None = None
    rounds_total: int | None = None
    potential_xp: PotentialXp | None = None
    hint: HintState | None = None
    # DRAWING: answered by drawing (GET /learning-items/{id}/reference-drawing after answering).
    # CHOICE: pick among `choices` (send their positions as AnswerCreate.choices).
    answer_format: str = "TEXT"
    # CHOICE only: the options, in stored order (the app shuffles them). Which are correct is
    # never sent before answering.
    choices: list[str] | None = None
    # CHOICE: more than one option is correct (check boxes, not radio buttons).
    multiple: bool = False
    # A picture goes with the question (GET /learning-items/{id}/question-image).
    question_image: bool = False


class QueueItem(BaseModel):
    learning_item_id: UUID
    question: str
    chapter_id: UUID
    chapter_title: str
    topic_id: UUID
    topic_title: str
    concept_id: UUID
    concept_title: str
    level: int
    marked_hard: bool
    # Whole days past its due time (0: due today).
    overdue_days: int
    # Only in a running session: this is the question on screen.
    current: bool = False


class ReviewQueue(BaseModel):
    total: int
    items: list[QueueItem]


class PickCreate(InputModel):
    learning_item_id: UUID


class SessionCard(BaseModel):
    session: SessionRead
    done: bool
    card: Card | None


class SessionStarted(SessionRead):
    """A session just created, with its first card: the app shows it without asking again."""

    first: SessionCard | None = None


class AnswerCreate(InputModel):
    question_formulation_id: UUID
    # Required for a text question; an optional note beside a drawing.
    text: Annotated[str, Field(max_length=10_000)] = ""
    method: AnswerMethod = AnswerMethod.TEXT
    # A drawing question's answer: the drawing as a data URL ("data:image/png;base64,...").
    drawing: Annotated[str, Field(max_length=5_000_000)] | None = None
    # A multiple-choice answer: the positions (0-based, as in Card.choices) of the picked options.
    choices: Annotated[list[Annotated[int, Field(ge=0, le=7)]], Field(max_length=8)] | None = None


class RepeatCreate(InputModel):
    """The answer written again after reviewing the reference."""

    text: Annotated[str, Field(min_length=1, max_length=10_000)]


class OverrideCreate(InputModel):
    outcome: ReviewOutcome
    note: Annotated[str, Field(max_length=500)] | None = None


class DisputeCreate(InputModel):
    argument: Annotated[str, Field(min_length=3, max_length=1000)]


class EvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: EvaluationStatus
    error_message: str | None
    classification: EvaluationClassification | None
    correctness: float | None
    completeness: float | None
    conceptual_understanding: float | None
    precision: float | None
    confidence: float | None
    correct_points: list[str]
    missing_points: list[str]
    misconceptions: list[str]
    source_corrections: list[str]
    context_sufficient: bool | None
    feedback: str
    # What the answer lacked, in one sentence ("" when nothing, and on older evaluations).
    gap: str = ""
    user_argument: str | None
    ai_provider: str | None
    ai_model: str | None
    ai_model_version: str | None
    prompt_version: str | None
    created_at: UTCTimestamp


class ScheduleChange(BaseModel):
    previous_state: MemoryState
    previous_level: int
    previous_due_at: UTCTimestamp | None
    next_state: MemoryState
    next_level: int
    next_due_at: UTCTimestamp | None
    lateness_seconds: int


class ChoiceOption(BaseModel):
    text: str
    correct: bool


class Reference(BaseModel):
    """The correct answer and where it comes from, shown with the feedback (spec §41, §66)."""

    expected_knowledge: str
    essential_points: list[str]
    sources: list[ProposalSource]
    # The answer is a reference drawing (GET /learning-items/{id}/reference-drawing).
    drawing: bool = False
    # Multiple choice: the options in stored order with the right ones, and the positions the
    # student picked (shown after answering).
    choices: list[ChoiceOption] | None = None
    picked: list[int] = []


class XpResult(BaseModel):
    """The XP decision for this answer, made once when it was first finalized."""

    reason: XpReason
    correct: bool
    ordinal: int | None
    # The item's level when it was asked (null on awards from before the level rule).
    level: int | None
    base_xp: int
    hint_used: bool
    xp: int


class AnswerResult(BaseModel):
    answer_id: UUID
    learning_item_id: UUID
    question_formulation_id: UUID
    intent: SessionIntent
    text: str
    # The latest evaluation attempt; `evaluations` on GET /answers/{id} has all of them.
    evaluation: EvaluationRead | None
    # The latest second opinion, asked for after the student disputed the grade; null if none.
    second_opinion: EvaluationRead | None = None
    # The evaluation of the student's repeat (the "review and repeat" step), when they made one.
    repeat: EvaluationRead | None = None
    resolved_outcome: ReviewOutcome | None
    resolver_version: str | None
    override_outcome: ReviewOutcome | None
    final_outcome: ReviewOutcome | None
    # No outcome yet: the user must grade it (POST /answers/{id}/override) or retry evaluation.
    needs_self_grade: bool
    # Green on at least 3 of 4 scores: review the reference answer and repeat it
    # (POST /answers/{id}/repeat); the attempt then counts as a correct first answer.
    needs_repeat: bool = False
    # Null when the answer didn't move the schedule (practice, or no outcome yet).
    schedule: ScheduleChange | None
    reference: Reference
    session: SessionRead
    consolidation_round: int | None = None
    hint_used: bool = False
    concept_opened: bool = False
    # Null when the attempt wasn't XP-eligible, or has no final outcome yet.
    xp: XpResult | None = None
    # A drawn answer (GET /answers/{id}/drawing).
    has_drawing: bool = False


class AnswerDetail(AnswerResult):
    evaluations: list[EvaluationRead]
    override_note: str | None
    overridden_at: UTCTimestamp | None
    created_at: UTCTimestamp


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    learning_item_id: UUID
    answer_id: UUID
    intent: SessionIntent
    outcome: ReviewOutcome
    previous_state: MemoryState
    previous_level: int
    previous_due_at: UTCTimestamp | None
    next_state: MemoryState
    next_level: int
    next_due_at: UTCTimestamp | None
    reviewed_at: UTCTimestamp
    lateness_seconds: int
    scheduling_policy: str
    scheduling_policy_version: str
    supersedes_review_id: UUID | None
    superseded: bool


class ConsolidationPlan(BaseModel):
    """What "I have studied this concept" would start, shown before starting (items, rounds,
    answers), or the unfinished batch it would resume."""

    concept_id: UUID
    concept_active: bool
    # A batch left unfinished: starting again resumes it, never resets its rounds.
    unfinished: SessionRead | None
    unfinished_items: int
    # NEW items waiting outside the unfinished batch.
    new_items: int
    batch_items: int
    rounds_per_item: int
    answers_in_batch: int
    # Left for later batches after the next one.
    remaining_after_batch: int


# --- Offline review (services/review/offline.py) ---


class OfflineCard(BaseModel):
    learning_item_id: UUID
    question_formulation_id: UUID
    question: str
    expected_knowledge: str
    essential_points: list[str]
    due_at: UTCTimestamp
    # Answered by drawing: offline the student compares with the reference in their head.
    drawing: bool
    # Multiple choice: options with which are correct (graded on the device offline).
    choices: list[ChoiceOption] | None = None


class OfflinePack(BaseModel):
    course_id: UUID
    title: str
    created_at: UTCTimestamp
    # Questions due until this moment are in the pack.
    until: UTCTimestamp
    cards: list[OfflineCard]


class OfflineAnswer(InputModel):
    # Made by the device, so sending the same answer twice applies it once.
    client_id: Annotated[str, Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    learning_item_id: UUID
    question_formulation_id: UUID
    text: Annotated[str, Field(max_length=10_000)] = ""
    outcome: ReviewOutcome
    # When it was answered, on the device (with its time zone).
    answered_at: datetime


class OfflineSync(InputModel):
    answers: Annotated[list[OfflineAnswer], Field(max_length=500)]


class OfflineSyncResult(BaseModel):
    applied: int
    # Reviewed meanwhile on another device, removed, paused, or already sent.
    skipped: int
