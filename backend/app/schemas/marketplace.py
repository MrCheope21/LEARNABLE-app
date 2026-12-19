"""Marketplace API shapes. Authors are shown by display name only, never by email.

Before getting access, a listing shows only what its author wrote about it (title, description,
category, tags) and its size: the chapter titles with their question counts. No question, answer
or drawing is shown until the course is in the user's courses, and none can be downloaded even
then: it is studied inside Recallable.
"""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import InputModel, UTCTimestamp

Tag = Annotated[str, Field(min_length=1, max_length=40)]


class Category(StrEnum):
    LAW = "law"
    ECONOMICS_BUSINESS = "economics_business"
    ACCOUNTING_FINANCE = "accounting_finance"
    MEDICINE_HEALTH = "medicine_health"
    SCIENCES = "sciences"
    MATHEMATICS = "mathematics"
    ENGINEERING = "engineering"
    COMPUTER_SCIENCE = "computer_science"
    LANGUAGES = "languages"
    HUMANITIES = "humanities"
    ARTS = "arts"
    PROFESSIONAL_EXAMS = "professional_exams"
    OTHER = "other"


class ListingSort(StrEnum):
    POPULAR = "popular"
    NEWEST = "newest"
    LARGEST = "largest"
    BEST_RATED = "best_rated"


# Browse filter: free courses only, or paid ones only.
ListingPrice = Literal["free", "paid"]


# By number of questions.
ListingSize = Literal["small", "medium", "large"]
SIZE_BOUNDS: dict[str, tuple[int, int | None]] = {
    "small": (0, 49),
    "medium": (50, 299),
    "large": (300, None),
}


class Level(StrEnum):
    ALL = "all"
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class StudyLevel(StrEnum):
    """Who studies with it, by school stage (owner's list, 2026-11-29)."""

    MIDDLE_SCHOOL = "middle_school"
    HIGH_SCHOOL = "high_school"
    BACHELOR = "bachelor"
    MASTER = "master"
    STATE_EXAM = "state_exam"
    PUBLIC_COMPETITION = "public_competition"
    PROFESSIONAL = "professional"
    GENERAL = "general"


Outcome = Annotated[str, Field(min_length=1, max_length=200)]


class ListingInfo(InputModel):
    """The course's sales page, written by its author: all a buyer sees before getting access,
    with the chapter titles and question counts. Editable at any time, published or not."""

    title: Annotated[str, Field(min_length=1, max_length=200)]
    # One line under the title, e.g. "All 300 questions of the oral exam, with model answers".
    subtitle: Annotated[str, Field(max_length=200)] = ""
    # What the course covers, how it was made, how to use it.
    description: Annotated[str, Field(min_length=1, max_length=5000)]
    # "What you'll learn": up to 8 points.
    outcomes: list[Outcome] = Field(default_factory=list, max_length=8)
    # "About the author": who wrote it and why they can be trusted.
    author_about: Annotated[str, Field(max_length=2000)] = ""
    # Who it's for, e.g. "Candidates for the chartered accountant exam (first session)".
    audience: Annotated[str, Field(max_length=1000)] = ""
    level: Level = Level.ALL
    study_level: StudyLevel = StudyLevel.GENERAL
    category: Category
    tags: list[Tag] = Field(default_factory=list, max_length=8)
    # In cents of a euro; 0 is free. A price needs payments set up (GET /payments/payout).
    # People who already have the course keep it whatever the price becomes.
    price_cents: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    # No longer used: every sales page shows its first chapter as the sample (2026-11-29). Kept
    # so older clients can still send it.
    preview_count: Annotated[int, Field(ge=0, le=5)] = 0


class ListingPublish(ListingInfo):
    # The author confirms the content is theirs to share (their own questions and answers, or
    # material they have the rights to). Required.
    rights_confirmed: Literal[True]
    # On a republish: what changed and what it means for who has the course. Everyone with
    # access is told (a notification, and an email unless they turned it off).
    update_note: Annotated[str, Field(max_length=2000)] = ""


class Announcement(InputModel):
    """A message from the author to everyone who has the course, without a new version."""

    message: Annotated[str, Field(min_length=1, max_length=2000)]


class UpdateRead(BaseModel):
    id: UUID
    # Null for an announcement between versions.
    version: int | None
    note: str
    created_at: UTCTimestamp


class Announced(BaseModel):
    recipients: int


class ReviewWrite(InputModel):
    rating: Annotated[int, Field(ge=1, le=5)]
    comment: Annotated[str, Field(max_length=2000)] = ""


class ReviewReply(InputModel):
    # Empty removes the reply.
    reply: Annotated[str, Field(max_length=2000)]


class ListingReview(BaseModel):
    id: UUID
    author: str
    rating: int
    comment: str
    created_at: UTCTimestamp
    updated_at: UTCTimestamp
    is_mine: bool
    # The course author's answer.
    reply: str
    replied_at: UTCTimestamp | None


class ListingReviews(BaseModel):
    count: int
    # Null with no reviews.
    average: float | None
    # How many reviews gave 1, 2, 3, 4 and 5 stars.
    distribution: list[int]
    # The viewer's own review, when they wrote one.
    mine: ListingReview | None
    # The viewer has the course and isn't its author.
    can_review: bool
    items: list[ListingReview]


class PayoutStatus(BaseModel):
    """Whether the viewer can sell paid courses."""

    # Payments are set up on this server.
    enabled: bool
    # The viewer started setting up their account with the payment provider.
    account: bool
    # ... and it can take payments.
    ready: bool
    fee_percent: int
    price_min_cents: int
    price_max_cents: int


class CheckoutStart(InputModel):
    # A discount code from the author, if the buyer has one.
    code: Annotated[str, Field(max_length=40)] = ""


class DiscountCreate(InputModel):
    # Letters and digits; stored uppercase.
    code: Annotated[str, Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
    percent_off: Annotated[int, Field(ge=1, le=90)]
    max_uses: Annotated[int, Field(ge=1, le=100_000)] | None = None
    # Valid for this many days from now; null: until removed.
    days: Annotated[int, Field(ge=1, le=365)] | None = None


class DiscountRead(BaseModel):
    id: UUID
    code: str
    percent_off: int
    max_uses: int | None
    used_count: int
    expires_at: UTCTimestamp | None


class DiscountQuote(BaseModel):
    """What a code does to a listing's price, before paying."""

    code: str
    percent_off: int
    price_cents: int
    currency: str


class Redirect(BaseModel):
    """An address on the payment provider's site to send the browser to."""

    url: str


class OrderStatus(BaseModel):
    # PENDING, PAID, EXPIRED or REFUNDED.
    status: str
    # The course in the buyer's account, once paid.
    course_id: UUID | None


class Sale(BaseModel):
    id: UUID
    listing_id: UUID
    title: str
    amount_cents: int
    # After the platform's fee (the payment provider's own fee is on their statement).
    net_cents: int
    currency: str
    paid_at: UTCTimestamp
    refunded: bool
    discount_code: str | None = None


class Sales(BaseModel):
    count: int
    gross_cents: int
    net_cents: int
    currency: str
    items: list[Sale]


class ListingSummary(BaseModel):
    id: UUID
    title: str
    subtitle: str
    description: str
    outcomes: list[str]
    audience: str
    author_about: str = ""
    level: Level
    study_level: StudyLevel = StudyLevel.GENERAL
    category: Category
    language: str
    tags: list[str]
    author: str
    price_cents: int
    currency: str
    version: int
    chapter_count: int
    item_count: int
    acquisition_count: int
    rating_count: int
    # Mean of the reviews' stars, one decimal; null with no reviews.
    rating_average: float | None
    # Null while a draft that was never published.
    published_at: UTCTimestamp | None
    updated_at: UTCTimestamp
    # DRAFT (sales page saved, never published), PUBLISHED or UNPUBLISHED.
    status: str
    # Set when the viewer has access and the course is in their courses.
    course_id: UUID | None


class ChapterSize(BaseModel):
    title: str
    questions: int


class PreviewQuestion(BaseModel):
    question: str
    answer: str
    # The author's priority, 1 (essential) to 5 (in depth).
    priority: int = 2


class PriorityCount(BaseModel):
    priority: int
    questions: int


class ListingStats(BaseModel):
    """Counted from the published content; the students' figures are totals only."""

    open_questions: int
    choice_questions: int
    drawing_questions: int
    picture_questions: int
    with_hint: int
    # A rough first study: three good answers a question, 45 seconds each.
    study_minutes: int
    students: int
    # Share of students who answered at least once; None under 5 students.
    started_percent: int | None = None


class ListingDetail(ListingSummary):
    chapters: list[ChapterSize]
    # The free sample: the first chapter's questions with their answers, to read only (at most
    # 40). Studying them needs the course.
    preview: list[PreviewQuestion] = []
    preview_chapter: str | None = None
    # How many of the course's questions the author marked at each priority (1-5, all listed),
    # so a buyer sees what is essential and what is in depth.
    priorities: list[PriorityCount] = []
    stats: ListingStats | None = None
    # Other published courses of the same subject or study level.
    related: list[ListingSummary] = []
    is_mine: bool
    # The viewer got access earlier (the course may since have been removed from their courses).
    has_access: bool
    # A paid course can be bought now (payments are on and the author can take them).
    can_buy: bool
    # What the author said about new versions and announcements, newest first.
    updates: list[UpdateRead]


class MyListing(ListingSummary):
    source_course_id: UUID | None
    preview_count: int = 0


class Acquired(BaseModel):
    course_id: UUID


class GiftCreate(BaseModel):
    # The friend's username or email address.
    to: Annotated[str, Field(min_length=1, max_length=320)]


class GiftRead(BaseModel):
    # How the friend is shown: their display name, else their username.
    name: str
    given_at: UTCTimestamp


class Gifts(BaseModel):
    """The author's gifts of one published course (at most `limit`)."""

    items: list[GiftRead]
    limit: int
    # Only a published course (free or paid) can be given.
    can_give: bool


class CourseOrigin(BaseModel):
    """On a course reached through the marketplace."""

    listing_id: UUID
    author: str
    version: int
