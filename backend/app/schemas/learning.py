from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import LearningItemRole, MemoryState, QuestionType
from app.schemas.common import InputModel, PatchModel, UTCTimestamp
from app.schemas.courses import Description, Order, Title

ExpectedKnowledge = Annotated[str, Field(max_length=5000)]
EssentialPoints = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=500)]], Field(max_length=10)
]
Difficulty = Annotated[int, Field(ge=1, le=5)]
# 1 Essential, 2 Important, 3 Extra.
# 1 Essential, 2 Important, 3 Useful, 4 Accessory, 5 In depth (models/enums.py).
Priority = Annotated[int, Field(ge=1, le=5)]
QuestionText = Annotated[str, Field(min_length=1, max_length=2000)]


class Choice(InputModel):
    """One option of a multiple-choice question."""

    text: Annotated[str, Field(min_length=1, max_length=500)]
    correct: bool = False


# 2-8 options, at least one correct (checked in services/learning/choices.py).
Choices = Annotated[list[Choice], Field(max_length=8)]


class ChoiceRead(BaseModel):
    text: str
    correct: bool


class QuestionCreate(InputModel):
    question_type: QuestionType
    text: QuestionText


class QuestionGenerate(InputModel):
    """Ask the AI for more formulations of one Learning Item (spec §27-29)."""

    count: int = Field(default=3, ge=1, le=5)
    # Empty: explanation, application and scenario questions.
    question_types: list[QuestionType] | None = Field(default=None, min_length=1, max_length=5)


class QuestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question_type: QuestionType
    text: str
    times_asked: int
    last_asked_at: UTCTimestamp | None


class MemoryRead(BaseModel):
    """The item's memory state (spec §23, §48). Read-only: only the SchedulingPolicy moves it."""

    model_config = ConfigDict(from_attributes=True)

    state: MemoryState
    level: int
    due_at: UTCTimestamp | None
    last_reviewed_at: UTCTimestamp | None
    review_count: int
    successful_review_count: int
    failed_review_count: int
    lapse_count: int
    hard_count: int
    marked_hard: bool


class LearningItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # TEXT, DRAWING (answered by drawing, against a reference drawing) or CHOICE (multiple
    # choice: `choices`, graded without AI).
    answer_format: str
    choices: list[ChoiceRead] | None = None
    # A picture shown with the question (GET /learning-items/{id}/question-image).
    question_image_type: str | None = None
    # In a marketplace course `priority` is the user's own and `origin_priority` the author's.
    priority: int
    origin_priority: int | None
    concept_id: UUID
    topic_id: UUID
    chapter_id: UUID
    course_id: UUID
    title: str
    objective: str
    expected_knowledge: str
    essential_points: list[str]
    hint: str | None = None
    role: LearningItemRole
    in_training: bool
    difficulty: int
    order: int
    paused: bool
    review_state: MemoryRead
    questions: list[QuestionRead]
    ai_provider: str | None
    ai_model: str | None
    prompt_version: str | None
    created_at: UTCTimestamp
    updated_at: UTCTimestamp


class LearningItemCreate(InputModel):
    """A Learning Item the user writes by hand, e.g. for a Concept with no source material."""

    title: Title
    objective: Description = ""
    expected_knowledge: ExpectedKnowledge = ""
    essential_points: EssentialPoints = Field(default_factory=list)
    # A hint for "Show hint", written by the author; it must not give the answer away.
    hint: Annotated[str, Field(max_length=300)] | None = None
    role: LearningItemRole = LearningItemRole.CORE_TRAINABLE
    difficulty: Difficulty = 3
    # None: from the role (CORE_TRAINABLE → Essential, ...).
    priority: Priority | None = None
    questions: list[QuestionCreate] = Field(default_factory=list, max_length=5)
    # Makes it a multiple-choice question.
    choices: Choices | None = None


class LearningItemUpdate(PatchModel):
    title: Title | None = None
    objective: Description | None = None
    expected_knowledge: ExpectedKnowledge | None = None
    essential_points: EssentialPoints | None = None
    # "" removes the author's hint (the automatic cues come back).
    hint: Annotated[str, Field(max_length=300)] | None = None
    role: LearningItemRole | None = None
    difficulty: Difficulty | None = None
    priority: Priority | None = None
    order: Order | None = None
    # Multiple-choice options; [] turns it back into a written-answer question.
    choices: Choices | None = None


class QuestionUpdate(PatchModel):
    question_type: QuestionType | None = None
    text: QuestionText | None = None


class BulkItemAction(InputModel):
    """One action on many Learning Items of a Course (all or nothing)."""

    item_ids: list[UUID] = Field(min_length=1, max_length=500)
    action: Literal["delete", "pause", "resume", "move", "set_priority"]
    # set_priority only.
    priority: Priority | None = None
    # move: exactly one destination. Into a concept: the items join it. Into a topic: each item
    # keeps a concept of its own there (whole concepts move; partly selected ones are split).
    target_concept_id: UUID | None = None
    target_topic_id: UUID | None = None
    # delete/move: concepts left without any item by this request are deleted too.
    delete_emptied_concepts: bool = True


class BulkItemResult(BaseModel):
    affected: int
    created_concepts: int
    deleted_concepts: int
