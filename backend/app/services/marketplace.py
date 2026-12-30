"""The course marketplace: authors publish a course, others get access to it.

A listing carries a snapshot of the study content only: the chapter/topic/concept structure, each
learning item (expected answer, key points, priority, answer format), its questions, and the
reference drawings of drawing questions. Never the author's uploaded documents (so there is
nothing to download), answers, progress or schedule.

Getting access puts a course in the user's account that mirrors the listing: read-only
(services/managed_courses.py), updated whenever the author republishes, matched row by row
through `origin_key` so the user's study (activation, pauses, schedule, answers, XP, their own
priority for each question) carries over. Access is for good: removing the course from one's
courses and adding it back is free, and unpublishing only stops new people from getting it.

Before getting access, a listing shows its presentation and size only (schemas/marketplace.py).
"""

import logging
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import ConflictError, InvalidRequestError, NotFoundError
from app.db.types import utc_now
from app.models.course import Chapter, Concept, Course, CourseSettings, Topic
from app.models.enums import ItemGenerationStatus, LearningItemRole, QuestionType
from app.models.learning import LearningItem, QuestionFormulation
from app.models.marketplace import (
    MarketplaceAcquisition,
    MarketplaceListing,
    MarketplaceReview,
    MarketplaceUpdate,
)
from app.models.review import Answer
from app.models.user import User
from app.schemas.learning import LearningItemCreate, QuestionCreate
from app.schemas.marketplace import (
    SIZE_BOUNDS,
    Category,
    ChapterSize,
    CourseOrigin,
    GiftRead,
    Gifts,
    Level,
    ListingDetail,
    ListingInfo,
    ListingPrice,
    ListingPublish,
    ListingReview,
    ListingReviews,
    ListingSize,
    ListingSort,
    ListingStats,
    ListingSummary,
    MyListing,
    PreviewQuestion,
    PriorityCount,
    ReviewWrite,
    StudyLevel,
    UpdateRead,
)
from app.services import drawings, interests, notifications, payments
from app.services.courses.service import get_owned_course
from app.services.learning import choices
from app.services.learning.service import new_item
from app.services.managed_courses import ensure_editable, syncing
from app.services.review import progress
from app.storage.documents import DocumentStorage

logger = logging.getLogger(__name__)

# The whole course is one snapshot, read and written in memory: a bound for a small server.
MAX_ITEMS = 10_000
# While a course is brought up to date, saved every this many questions (and a pause given to
# whoever else is using the site).
SYNC_BATCH = 200
SYNC_PAUSE_SECONDS = 0.02
DRAFT, PUBLISHED, UNPUBLISHED = "DRAFT", "PUBLISHED", "UNPUBLISHED"


def _listing_drawing_key(listing_id: uuid.UUID, version: int, item_key: str) -> str:
    return f"marketplace/{listing_id}/v{version}/{item_key}"


# --- Publishing (the author) ---


def publish(
    db: Session,
    storage: DocumentStorage,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    payload: ListingPublish,
    gateway: payments.PaymentGateway | None = None,
) -> MyListing:
    """Publishes the course, or republishes it as a new version: everyone with access is told,
    with the author's note about what changed when there is one. The caller then runs
    `bring_up_to_date`, which gives it to them."""
    course = get_owned_course(db, user_id, course_id)
    # A course from the marketplace is someone else's work.
    ensure_editable(course)
    author = db.get(User, user_id)
    if author is not None:
        payments.check_price(author, payload.price_cents, gateway)
    item_count = db.scalar(
        select(func.count()).select_from(LearningItem).where(LearningItem.course_id == course.id)
    )
    if not item_count:
        raise InvalidRequestError("This course has no questions yet: add some before publishing.")
    if item_count > MAX_ITEMS:
        raise InvalidRequestError(
            f"Courses with more than {MAX_ITEMS} questions can't be published."
        )
    listing = _listing_of(db, course)
    old_version = listing.version
    listing.version += 1
    _set_info(listing, payload)
    listing.language = course.language
    listing.status = PUBLISHED
    if listing.published_at is None:
        listing.published_at = utc_now()
    listing.snapshot = _snapshot(db, storage, course, listing)
    listing.chapter_count = len(listing.snapshot["chapters"])
    listing.item_count = item_count
    db.flush()
    if old_version >= 1:
        _tell(db, listing, "course_update", payload.update_note, version=listing.version)
    else:
        # The first publication: whoever follows one of its tags hears about it.
        interests.tell_new_course(db, listing)
    db.commit()
    db.refresh(listing)
    return _mine(db, listing)


def save_info(
    db: Session,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    payload: ListingInfo,
    gateway: payments.PaymentGateway | None = None,
) -> MyListing:
    """Saves the course's sales page. Before publishing it's a draft nobody else sees; once
    published, the new text and price show at once (no new version: the content doesn't
    change, and whoever has the course keeps it)."""
    course = get_owned_course(db, user_id, course_id)
    ensure_editable(course)
    listing = _listing_of(db, course)
    author = db.get(User, user_id)
    if author is not None and (listing.status == PUBLISHED or gateway is None):
        payments.check_price(author, payload.price_cents, gateway)
    _set_info(listing, payload)
    if listing.status == DRAFT:
        listing.language = course.language
    else:
        # The title and description shown on each course with access.
        db.execute(
            update(Course)
            .where(Course.marketplace_listing_id == listing.id)
            .values(title=listing.title, description=listing.description[:2000])
        )
    db.commit()
    db.refresh(listing)
    return _mine(db, listing)


def _listing_of(db: Session, course: Course) -> MarketplaceListing:
    """The course's listing, created as an empty draft the first time."""
    listing = db.scalar(
        select(MarketplaceListing).where(MarketplaceListing.source_course_id == course.id)
    )
    if listing is None:
        listing = MarketplaceListing(
            id=uuid.uuid4(),
            author_id=course.user_id,
            source_course_id=course.id,
            language=course.language,
            status=DRAFT,
            version=0,
            snapshot={},
        )
        db.add(listing)
    return listing


def _set_info(listing: MarketplaceListing, info: ListingInfo) -> None:
    listing.title = info.title
    listing.subtitle = info.subtitle
    listing.description = info.description
    listing.outcomes = [o.strip() for o in info.outcomes if o.strip()]
    listing.audience = info.audience
    listing.level = info.level.value
    listing.study_level = info.study_level.value
    listing.author_about = info.author_about
    listing.category = info.category.value
    listing.tags = list(dict.fromkeys(t.strip() for t in info.tags if t.strip()))
    listing.price_cents = info.price_cents
    listing.preview_count = info.preview_count


# --- Telling the people who have the course ---


def _tell(
    db: Session,
    listing: MarketplaceListing,
    kind: str,
    note: str,
    *,
    version: int | None = None,
) -> int:
    """A notification to everyone with access; a note is also kept as the listing's "What's
    new". Returns how many people were told. The caller commits."""
    note = note.strip()
    user_ids = list(
        db.scalars(
            select(MarketplaceAcquisition.user_id).where(
                MarketplaceAcquisition.listing_id == listing.id
            )
        )
    )
    data: dict[str, Any] = {"listing_id": str(listing.id), "title": listing.title}
    if kind == "course_update":
        data |= {"version": version, "note": note[:300]}
    else:
        data |= {"message": note[:300]}
    for user_id in user_ids:
        notifications.notify(
            db,
            user_id,
            kind,
            actor_id=listing.author_id,
            data=data,
            link=f"/marketplace/{listing.id}",
        )
    if note:
        db.add(
            MarketplaceUpdate(
                listing_id=listing.id, version=version, note=note, recipients=len(user_ids)
            )
        )
    return len(user_ids)


def announce(db: Session, user_id: uuid.UUID, course_id: uuid.UUID, message: str) -> int:
    """The author writes to everyone who has the course, between versions."""
    course = get_owned_course(db, user_id, course_id)
    listing = db.scalar(
        select(MarketplaceListing).where(MarketplaceListing.source_course_id == course.id)
    )
    if listing is None or listing.status == DRAFT:
        raise ConflictError("This course isn't published.", details={"reason": "not_published"})
    told = _tell(db, listing, "course_announcement", message)
    db.commit()
    return told


def update_recipients(db: Session, listing_id: uuid.UUID) -> list[tuple[str, str]]:
    """(email, language) of the people with access who take emails about their courses."""
    rows = db.execute(
        select(User.email, User.language)
        .join(MarketplaceAcquisition, MarketplaceAcquisition.user_id == User.id)
        .where(
            MarketplaceAcquisition.listing_id == listing_id,
            User.email_updates.is_(True),
            User.is_active.is_(True),
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


def update_email(title: str, note: str, link: str, language: str) -> tuple[str, str]:
    """The email about a new version or an announcement, in Italian or English."""
    if language == "it":
        return (
            f"Recallable: novità sul corso «{title}»",
            f"L'autore del corso «{title}» ha scritto a chi ce l'ha:\n\n{note}\n\n"
            f"Apri il corso: {link}\n\n"
            "Non vuoi queste email? Impostazioni → Notifiche.\n",
        )
    return (
        f"Recallable: news about the course “{title}”",
        f"The author of “{title}” wrote to everyone who has it:\n\n{note}\n\n"
        f"Open the course: {link}\n\n"
        "Don't want these emails? Settings → Notifications.\n",
    )


def unpublish(db: Session, user_id: uuid.UUID, listing_id: uuid.UUID) -> MyListing:
    """Hidden from the marketplace; whoever already has access keeps it."""
    listing = _owned_listing(db, user_id, listing_id)
    if listing.status != PUBLISHED:
        raise ConflictError("This course isn't published.", details={"reason": "not_published"})
    listing.status = UNPUBLISHED
    db.commit()
    db.refresh(listing)
    return _mine(db, listing)


def my_listings(db: Session, user_id: uuid.UUID) -> list[MyListing]:
    listings = db.scalars(
        select(MarketplaceListing)
        .where(MarketplaceListing.author_id == user_id)
        .order_by(MarketplaceListing.updated_at.desc())
    ).all()
    return [_mine(db, listing) for listing in listings]


def listing_for_course(db: Session, user_id: uuid.UUID, course_id: uuid.UUID) -> MyListing | None:
    course = get_owned_course(db, user_id, course_id)
    listing = db.scalar(
        select(MarketplaceListing).where(MarketplaceListing.source_course_id == course.id)
    )
    return _mine(db, listing) if listing else None


def _owned_listing(db: Session, user_id: uuid.UUID, listing_id: uuid.UUID) -> MarketplaceListing:
    listing = db.get(MarketplaceListing, listing_id)
    if listing is None or listing.author_id != user_id:
        raise NotFoundError("Listing not found")
    return listing


def _rows(db: Session, model: Any, course_id: uuid.UUID) -> list[Any]:
    return list(db.scalars(select(model).where(model.course_id == course_id)).all())


def _ordered(rows: list[Any], parent: str) -> dict[uuid.UUID, list[Any]]:
    out: dict[uuid.UUID, list[Any]] = {}
    for row in sorted(rows, key=lambda r: (r.order, r.created_at)):
        out.setdefault(getattr(row, parent), []).append(row)
    return out


def _snapshot(
    db: Session, storage: DocumentStorage, course: Course, listing: MarketplaceListing
) -> dict[str, Any]:
    """Keys are the author's row ids: stable across versions, so each acquirer's rows keep
    matching (and keep their study) when the author edits."""
    topics = _ordered(_rows(db, Topic, course.id), "chapter_id")
    concepts = _ordered(_rows(db, Concept, course.id), "topic_id")
    items = _ordered(_rows(db, LearningItem, course.id), "concept_id")
    chapters = sorted(_rows(db, Chapter, course.id), key=lambda r: (r.order, r.created_at))
    return {
        "chapters": [
            {
                "key": chapter.id.hex,
                "title": chapter.title,
                "description": chapter.description,
                "topics": [
                    {
                        "key": topic.id.hex,
                        "title": topic.title,
                        "description": topic.description,
                        "concepts": [
                            {
                                "key": concept.id.hex,
                                "title": concept.title,
                                "description": concept.description,
                                "items": [
                                    _item(storage, listing, item)
                                    for item in items.get(concept.id, [])
                                ],
                            }
                            for concept in concepts.get(topic.id, [])
                        ],
                    }
                    for topic in topics.get(chapter.id, [])
                ],
            }
            for chapter in chapters
        ]
    }


def _item(
    storage: DocumentStorage, listing: MarketplaceListing, item: LearningItem
) -> dict[str, Any]:
    key = item.id.hex
    question_image_type = None
    if item.question_image_type:
        storage.save(
            _listing_drawing_key(listing.id, listing.version, f"q-{key}"),
            storage.load(drawings.question_image_key(item)),
        )
        question_image_type = item.question_image_type
    drawing_type = None
    if item.answer_format == "DRAWING" and item.reference_drawing_type:
        # The listing keeps its own copy: the author can change or delete theirs later.
        storage.save(
            _listing_drawing_key(listing.id, listing.version, key),
            storage.load(drawings.reference_key(item)),
        )
        drawing_type = item.reference_drawing_type
    return {
        "key": key,
        "title": item.title,
        "objective": item.objective,
        "expected_knowledge": item.expected_knowledge,
        "essential_points": list(item.essential_points),
        "hint": item.hint,
        "role": item.role.value,
        "difficulty": item.difficulty,
        "priority": item.priority,
        "drawing_type": drawing_type,
        "question_image_type": question_image_type,
        "choices": item.choices,
        "questions": [
            {"question_type": q.question_type.value, "text": q.text} for q in item.questions
        ],
    }


# The free sample on every sales page: the first chapter's questions and answers, to read only
# (owner decision, 2026-11-29). Capped so a very long first chapter isn't given away whole.
PREVIEW_MAX = 40


def _first_chapter_items(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    chapters = snapshot.get("chapters", [])
    if not chapters:
        return []
    return [
        item
        for topic in chapters[0]["topics"]
        for concept in topic["concepts"]
        for item in concept["items"]
    ]


def _priority_counts(snapshot: dict[str, Any]) -> list[PriorityCount]:
    counts = dict.fromkeys(range(1, 6), 0)
    for item in _snapshot_items(snapshot):
        priority = int(item.get("priority") or 2)
        if priority in counts:
            counts[priority] += 1
    return [PriorityCount(priority=p, questions=n) for p, n in counts.items()]


def _first_chapter_title(snapshot: dict[str, Any]) -> str | None:
    chapters = snapshot.get("chapters", [])
    return str(chapters[0]["title"]) if chapters else None


def _snapshot_items(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for chapter in snapshot.get("chapters", [])
        for topic in chapter["topics"]
        for concept in topic["concepts"]
        for item in concept["items"]
    ]


# --- Browsing (anyone signed in) ---


def browse(
    db: Session,
    user_id: uuid.UUID,
    *,
    query: str | None = None,
    category: Category | None = None,
    language: str | None = None,
    size: ListingSize | None = None,
    level: Level | None = None,
    study_level: StudyLevel | None = None,
    price: ListingPrice | None = None,
    sort: ListingSort = ListingSort.POPULAR,
    limit: int = 50,
) -> list[ListingSummary]:
    stmt = select(MarketplaceListing).where(MarketplaceListing.status == PUBLISHED)
    if query and query.strip():
        needle = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(MarketplaceListing.title).like(needle),
                func.lower(MarketplaceListing.description).like(needle),
            )
        )
    if category is not None:
        stmt = stmt.where(MarketplaceListing.category == category.value)
    if language:
        stmt = stmt.where(MarketplaceListing.language == language)
    if level is not None:
        stmt = stmt.where(MarketplaceListing.level == level.value)
    if study_level is not None:
        stmt = stmt.where(MarketplaceListing.study_level == study_level.value)
    if price == "free":
        stmt = stmt.where(MarketplaceListing.price_cents == 0)
    elif price == "paid":
        stmt = stmt.where(MarketplaceListing.price_cents > 0)
    if size is not None:
        low, high = SIZE_BOUNDS[size]
        stmt = stmt.where(MarketplaceListing.item_count >= low)
        if high is not None:
            stmt = stmt.where(MarketplaceListing.item_count <= high)
    order = {
        ListingSort.POPULAR: (
            MarketplaceListing.acquisition_count.desc(),
            MarketplaceListing.published_at.desc(),
        ),
        ListingSort.NEWEST: (MarketplaceListing.published_at.desc(),),
        # Mean stars, courses without reviews last; more reviews break ties.
        ListingSort.BEST_RATED: (
            (MarketplaceListing.rating_sum * 1.0 / func.nullif(MarketplaceListing.rating_count, 0))
            .desc()
            .nulls_last(),
            MarketplaceListing.rating_count.desc(),
            MarketplaceListing.published_at.desc(),
        ),
        ListingSort.LARGEST: (
            MarketplaceListing.item_count.desc(),
            MarketplaceListing.published_at.desc(),
        ),
    }[sort]
    listings = db.scalars(stmt.order_by(*order).limit(limit)).all()
    courses = _courses_with_access(db, user_id, [listing.id for listing in listings])
    return _summaries(db, listings, courses)


def detail(
    db: Session,
    user_id: uuid.UUID,
    listing_id: uuid.UUID,
    gateway: payments.PaymentGateway | None = None,
) -> ListingDetail:
    """The presentation and size of a listing: chapter titles and question counts, no content."""
    listing = _visible_listing(db, user_id, listing_id)
    acquisition = _acquisition(db, user_id, listing.id)
    seller = db.get(User, listing.author_id)
    updates = db.scalars(
        select(MarketplaceUpdate)
        .where(MarketplaceUpdate.listing_id == listing.id)
        .order_by(MarketplaceUpdate.created_at.desc())
        .limit(10)
    ).all()
    return ListingDetail(
        **_summary(
            listing, _author(db, listing), acquisition.course_id if acquisition else None
        ).model_dump(),
        chapters=[
            ChapterSize(
                title=chapter["title"],
                questions=sum(len(c["items"]) for t in chapter["topics"] for c in t["concepts"]),
            )
            for chapter in listing.snapshot.get("chapters", [])
        ],
        preview=[
            PreviewQuestion(
                question=(item["questions"][0]["text"] if item["questions"] else item["title"]),
                answer=item["expected_knowledge"],
                priority=int(item.get("priority") or 2),
            )
            for item in _first_chapter_items(listing.snapshot)[:PREVIEW_MAX]
        ],
        preview_chapter=_first_chapter_title(listing.snapshot),
        priorities=_priority_counts(listing.snapshot),
        stats=_stats(db, listing),
        related=_related(db, listing),
        is_mine=listing.author_id == user_id,
        has_access=acquisition is not None,
        can_buy=(
            listing.price_cents > 0
            and listing.status == PUBLISHED
            and gateway is not None
            and seller is not None
            and seller.payout_ready
        ),
        updates=[
            UpdateRead(id=u.id, version=u.version, note=u.note, created_at=u.created_at)
            for u in updates
        ],
    )


MIN_STUDENTS_FOR_SHARE = 5
SECONDS_PER_ANSWER = 45
RELATED_MAX = 4


def _stats(db: Session, listing: MarketplaceListing) -> ListingStats:
    items = _snapshot_items(listing.snapshot)
    choice = sum(1 for i in items if i.get("choices"))
    drawing = sum(1 for i in items if i.get("drawing_type"))
    students = listing.acquisition_count
    share = None
    if students >= MIN_STUDENTS_FOR_SHARE:
        started = db.scalar(
            select(func.count(func.distinct(Answer.user_id))).where(
                Answer.course_id.in_(
                    select(MarketplaceAcquisition.course_id).where(
                        MarketplaceAcquisition.listing_id == listing.id,
                        MarketplaceAcquisition.course_id.is_not(None),
                    )
                )
            )
        )
        share = min(100, round(100 * (started or 0) / students))
    seconds = len(items) * progress.GOOD_ANSWERS_NEEDED * SECONDS_PER_ANSWER
    return ListingStats(
        open_questions=len(items) - choice - drawing,
        choice_questions=choice,
        drawing_questions=drawing,
        picture_questions=sum(1 for i in items if i.get("question_image_type")),
        with_hint=sum(1 for i in items if i.get("hint")),
        study_minutes=round(seconds / 60),
        students=students,
        started_percent=share,
    )


def _related(db: Session, listing: MarketplaceListing) -> list[ListingSummary]:
    """Same subject first, then same study level; the most used first."""
    same_subject = MarketplaceListing.category == listing.category
    rows = db.scalars(
        select(MarketplaceListing)
        .where(
            MarketplaceListing.status == PUBLISHED,
            MarketplaceListing.id != listing.id,
            or_(same_subject, MarketplaceListing.study_level == listing.study_level),
        )
        .order_by(same_subject.desc(), MarketplaceListing.acquisition_count.desc())
        .limit(RELATED_MAX)
    ).all()
    return _summaries(db, rows, {})


def _visible_listing(db: Session, user_id: uuid.UUID, listing_id: uuid.UUID) -> MarketplaceListing:
    listing = db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise NotFoundError("Listing not found")
    # Unpublished: still visible to its author and to whoever has access (a draft never had any).
    if (
        listing.status != PUBLISHED
        and listing.author_id != user_id
        and _acquisition(db, user_id, listing.id) is None
    ):
        raise NotFoundError("Listing not found")
    return listing


def _acquisition(
    db: Session, user_id: uuid.UUID, listing_id: uuid.UUID
) -> MarketplaceAcquisition | None:
    return db.scalar(
        select(MarketplaceAcquisition).where(
            MarketplaceAcquisition.listing_id == listing_id,
            MarketplaceAcquisition.user_id == user_id,
        )
    )


def _courses_with_access(
    db: Session, user_id: uuid.UUID, listing_ids: list[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID | None]:
    if not listing_ids:
        return {}
    rows = db.execute(
        select(MarketplaceAcquisition.listing_id, MarketplaceAcquisition.course_id).where(
            MarketplaceAcquisition.user_id == user_id,
            MarketplaceAcquisition.listing_id.in_(listing_ids),
        )
    ).all()
    return {row.listing_id: row.course_id for row in rows}


# --- Getting access (anyone signed in, not the author) ---


def acquire(
    db: Session, storage: DocumentStorage, user_id: uuid.UUID, listing_id: uuid.UUID
) -> uuid.UUID:
    """Adds the course to the user's courses, giving them access for good. A paid listing
    must be bought first (services/payments.py): this only gives free access, or adds back a
    course whose access was already given."""
    listing = _visible_listing(db, user_id, listing_id)
    if listing.author_id == user_id:
        raise ConflictError("This is your own course.", details={"reason": "own_listing"})
    acquisition = _acquisition(db, user_id, listing.id)
    if acquisition is not None and acquisition.course_id is not None:
        raise ConflictError(
            "This course is already in your courses.",
            details={"reason": "already_acquired", "course_id": str(acquisition.course_id)},
        )
    if acquisition is None:
        if listing.status != PUBLISHED:
            raise NotFoundError("Listing not found")
        if listing.price_cents > 0:
            raise ConflictError(
                "This course must be bought first.", details={"reason": "payment_required"}
            )
    course_id = grant(db, storage, user_id, listing, price_cents=0)
    db.commit()
    return course_id


def grant(
    db: Session,
    storage: DocumentStorage,
    user_id: uuid.UUID,
    listing: MarketplaceListing,
    *,
    price_cents: int,
) -> uuid.UUID:
    """Gives access (once) and puts the course in the user's courses. The caller commits."""
    acquisition = _acquisition(db, user_id, listing.id)
    if acquisition is not None and acquisition.course_id is not None:
        return acquisition.course_id
    if acquisition is None:
        acquisition = MarketplaceAcquisition(
            listing_id=listing.id,
            user_id=user_id,
            version=listing.version,
            price_cents=price_cents,
        )
        db.add(acquisition)
        listing.acquisition_count += 1
    course = Course(
        id=uuid.uuid4(),
        user_id=user_id,
        title=listing.title,
        description=listing.description[:2000],
        language=listing.language,
        marketplace_listing_id=listing.id,
    )
    course.settings = CourseSettings()
    db.add(course)
    db.flush()
    _sync(db, storage, course, listing)
    acquisition.course_id = course.id
    db.flush()
    return course.id


# An author may give each of their published courses to this many people (owner decision,
# 2026-11-29): enough for friends or a tutor's students, not a way around selling it.
GIFTS_PER_COURSE = 3


def _gift_listing(
    db: Session, user_id: uuid.UUID, course_id: uuid.UUID
) -> MarketplaceListing | None:
    course = get_owned_course(db, user_id, course_id)
    if course.marketplace_listing_id is not None:
        raise ConflictError(
            "Only the author can give a course.", details={"reason": "not_the_author"}
        )
    return db.scalar(
        select(MarketplaceListing).where(MarketplaceListing.source_course_id == course.id)
    )


def gifts(db: Session, user_id: uuid.UUID, course_id: uuid.UUID) -> Gifts:
    listing = _gift_listing(db, user_id, course_id)
    if listing is None:
        return Gifts(items=[], limit=GIFTS_PER_COURSE, can_give=False)
    rows = db.execute(
        select(MarketplaceAcquisition, User)
        .join(User, User.id == MarketplaceAcquisition.user_id)
        .where(
            MarketplaceAcquisition.listing_id == listing.id,
            MarketplaceAcquisition.gifted_by_id == user_id,
        )
        .order_by(MarketplaceAcquisition.acquired_at)
    ).all()
    return Gifts(
        items=[
            GiftRead(name=friend.display_name or friend.username or "?", given_at=row.acquired_at)
            for row, friend in rows
        ],
        limit=GIFTS_PER_COURSE,
        can_give=listing.status == PUBLISHED,
    )


def give(
    db: Session, storage: DocumentStorage, user_id: uuid.UUID, course_id: uuid.UUID, to: str
) -> Gifts:
    """The author gives one of their published courses to someone (by username or email): it
    lands in that person's courses, kept in sync like any marketplace course, and they're told.
    Never shows whether an address has an account (404 the same either way)."""
    listing = _gift_listing(db, user_id, course_id)
    if listing is None or listing.status != PUBLISHED:
        raise ConflictError(
            "Publish the course on the marketplace first (it can be free).",
            details={"reason": "not_published"},
        )
    handle = to.strip()
    friend = db.scalar(
        select(User).where(
            User.is_active.is_(True),
            or_(
                func.lower(User.email) == handle.lower(),
                func.lower(User.username) == handle.lstrip("@").lower(),
            ),
        )
    )
    if friend is None:
        raise NotFoundError("No one with this username or email.", details={"reason": "no_user"})
    if friend.id == user_id:
        raise ConflictError("This is your own course.", details={"reason": "own_listing"})
    given = db.scalar(
        select(func.count())
        .select_from(MarketplaceAcquisition)
        .where(
            MarketplaceAcquisition.listing_id == listing.id,
            MarketplaceAcquisition.gifted_by_id == user_id,
        )
    )
    if (given or 0) >= GIFTS_PER_COURSE:
        raise ConflictError(
            f"You can give this course to {GIFTS_PER_COURSE} people at most.",
            details={"reason": "gift_limit"},
        )
    if _acquisition(db, friend.id, listing.id) is not None:
        raise ConflictError(
            "They already have this course.", details={"reason": "already_acquired"}
        )
    grant(db, storage, friend.id, listing, price_cents=0)
    acquisition = _acquisition(db, friend.id, listing.id)
    if acquisition is None:  # grant() has just added it
        raise NotFoundError("Listing not found")
    acquisition.gifted_by_id = user_id
    notifications.notify(
        db,
        friend.id,
        "course_gifted",
        actor_id=user_id,
        data={"listing_id": str(listing.id), "title": listing.title},
        link=f"/courses/{acquisition.course_id}",
    )
    db.commit()
    return gifts(db, user_id, course_id)


def revoke(db: Session, user_id: uuid.UUID, listing: MarketplaceListing) -> list[str]:
    """Takes access back after a refund: the course leaves the buyer's courses with their study
    of it, and their review goes. Returns the storage keys to delete. The caller commits."""
    acquisition = _acquisition(db, user_id, listing.id)
    if acquisition is None:
        return []
    keys: list[str] = []
    course = db.get(Course, acquisition.course_id) if acquisition.course_id else None
    if course is not None:
        keys = drawings.course_drawing_keys(db, course.id)
        with syncing(db):
            db.delete(course)
            db.flush()
    review = _review_of(db, user_id, listing.id)
    if review is not None:
        listing.rating_count -= 1
        listing.rating_sum -= review.rating
        db.delete(review)
    db.delete(acquisition)
    listing.acquisition_count = max(0, listing.acquisition_count - 1)
    return keys


def origin(db: Session, course: Course) -> CourseOrigin | None:
    if course.marketplace_listing_id is None:
        return None
    listing = db.get(MarketplaceListing, course.marketplace_listing_id)
    if listing is None:
        return None
    return CourseOrigin(
        listing_id=listing.id, author=_author(db, listing), version=course.marketplace_version or 1
    )


# --- Keeping courses with access in step with the listing ---


# One update at a time: two of them would write the same courses.
_updating = threading.Lock()
# A course that keeps failing at a version is left alone until the server restarts.
MAX_ATTEMPTS = 5
_attempts: Counter[tuple[uuid.UUID, int]] = Counter()

_BEHIND = or_(
    Course.marketplace_version.is_(None), Course.marketplace_version < MarketplaceListing.version
)


def bring_up_to_date(
    session_factory: sessionmaker[Session], storage: DocumentStorage, listing_id: uuid.UUID
) -> None:
    """After a new version is published, gives it to the courses with access one at a time,
    each saved on its own: with many of them the site goes on working meanwhile, and one that
    fails doesn't stop the others. What is left undone (a restart, a failure) is taken up by
    `finish_updates`."""
    with _updating:
        _bring_up_to_date(session_factory, storage, listing_id)


def finish_updates(session_factory: sessionmaker[Session], storage: DocumentStorage) -> None:
    """Gives the current version to the courses an interrupted update left behind. Run at
    startup and from time to time; does nothing while an update is under way."""
    if not _updating.acquire(blocking=False):
        return
    try:
        with session_factory() as db:
            behind = db.scalars(
                select(MarketplaceListing.id)
                .join(Course, Course.marketplace_listing_id == MarketplaceListing.id)
                .where(_BEHIND)
                .distinct()
            ).all()
        for listing_id in behind:
            _bring_up_to_date(session_factory, storage, listing_id)
    finally:
        _updating.release()


def _bring_up_to_date(
    session_factory: sessionmaker[Session], storage: DocumentStorage, listing_id: uuid.UUID
) -> None:
    with session_factory() as db:
        course_ids = db.scalars(
            select(Course.id)
            .join(MarketplaceListing, MarketplaceListing.id == Course.marketplace_listing_id)
            .where(MarketplaceListing.id == listing_id, _BEHIND)
        ).all()
    failed = 0
    for course_id in course_ids:
        try:
            # Kept in memory across the saves in between: read once per course.
            with session_factory(expire_on_commit=False) as db:
                course, listing = db.get(Course, course_id), db.get(MarketplaceListing, listing_id)
                if course is None or listing is None:
                    continue  # removed meanwhile
                attempt = (course_id, listing.version)
                if _attempts[attempt] >= MAX_ATTEMPTS:
                    failed += 1
                    continue
                _attempts[attempt] += 1
                _sync(db, storage, course, listing, pause=_save_and_pause)
                db.commit()
                del _attempts[attempt]
            # Questions the author removed went, with the drawings answered to them.
            drawings.sweep_job(session_factory, storage, course_id)
        except Exception:
            failed += 1
            logger.exception("marketplace update failed course=%s", course_id)
    if failed:
        return  # the drawings of the old version are still needed
    with session_factory() as db:
        version = db.scalar(
            select(MarketplaceListing.version).where(MarketplaceListing.id == listing_id)
        )
    _delete_old_drawings(storage, listing_id, version or 0)


def _save_and_pause(db: Session) -> None:
    db.commit()
    time.sleep(SYNC_PAUSE_SECONDS)


def _delete_old_drawings(storage: DocumentStorage, listing_id: uuid.UUID, version: int) -> None:
    """Those of versions before `version`; a later one may be being published right now."""
    prefix = f"marketplace/{listing_id}/"
    for stored in storage.list(prefix):
        folder = stored.key.removeprefix(prefix).split("/")[0]
        if folder[1:].isdigit() and int(folder[1:]) < version:
            storage.delete(stored.key)


def _sync(
    db: Session,
    storage: DocumentStorage,
    course: Course,
    listing: MarketplaceListing,
    pause: Callable[[Session], None] | None = None,
) -> None:
    """Makes the course's content the listing's current version. Rows are matched by origin_key:
    a matched row is updated in place (the user's study stays), a new one is added, a row the
    author removed goes. Questions are updated in place by position, so answers stay attached.
    `pause` is called every SYNC_BATCH questions; the version is written last, so a course left
    half-way is recognised and done again."""
    done = 0
    contents: list[tuple[Concept, list[dict[str, Any]]]] = []
    with syncing(db):
        course.title = listing.title
        course.description = listing.description[:2000]
        course.language = listing.language
        chapters = {r.origin_key: r for r in _rows(db, Chapter, course.id)}
        topics = {r.origin_key: r for r in _rows(db, Topic, course.id)}
        concepts = {r.origin_key: r for r in _rows(db, Concept, course.id)}
        items = {r.origin_key: r for r in _rows(db, LearningItem, course.id)}

        for c_order, c_data in enumerate(listing.snapshot.get("chapters", [])):
            chapter = chapters.pop(c_data["key"], None)
            if chapter is None:
                chapter = Chapter(id=uuid.uuid4(), course_id=course.id, origin_key=c_data["key"])
                db.add(chapter)
            chapter.title = c_data["title"]
            chapter.description = c_data["description"]
            chapter.order = c_order
            for t_order, t_data in enumerate(c_data["topics"]):
                topic = topics.pop(t_data["key"], None)
                if topic is None:
                    topic = Topic(id=uuid.uuid4(), course_id=course.id, origin_key=t_data["key"])
                    db.add(topic)
                topic.chapter_id = chapter.id
                topic.title = t_data["title"]
                topic.description = t_data["description"]
                topic.order = t_order
                for k_order, k_data in enumerate(t_data["concepts"]):
                    concept = concepts.pop(k_data["key"], None)
                    if concept is None:
                        concept = Concept(
                            id=uuid.uuid4(),
                            course_id=course.id,
                            origin_key=k_data["key"],
                            # Its items come with it: activation must not generate more.
                            item_generation_status=ItemGenerationStatus.READY,
                        )
                        db.add(concept)
                    concept.topic_id = topic.id
                    concept.chapter_id = chapter.id
                    concept.title = k_data["title"]
                    concept.description = k_data["description"]
                    concept.order = k_order
                    contents.append((concept, k_data["items"]))

        db.flush()  # the structure first: questions refer to it
        for concept, wanted in contents:
            for i_order, i_data in enumerate(wanted):
                item = items.pop(i_data["key"], None)
                _sync_item(db, storage, listing, concept, item, i_data, i_order)
                done += 1
                if pause is not None and done % SYNC_BATCH == 0:
                    pause(db)
        db.flush()
        # What the author removed, deepest first (each level's rows may have moved elsewhere).
        for leftovers in (items, concepts, topics, chapters):
            for row in leftovers.values():
                if isinstance(row, LearningItem) and row.reference_drawing_type:
                    storage.delete(drawings.reference_key(row))
                if isinstance(row, LearningItem) and row.question_image_type:
                    storage.delete(drawings.question_image_key(row))
                db.delete(row)
            db.flush()
        course.marketplace_version = listing.version
        db.flush()


def _sync_item(
    db: Session,
    storage: DocumentStorage,
    listing: MarketplaceListing,
    concept: Concept,
    item: LearningItem | None,
    data: dict[str, Any],
    order: int,
) -> None:
    if item is None:
        item = new_item(db, concept, _item_create(data), order=order, flush=False)
        item.origin_key = data["key"]
        item.origin_priority = data["priority"]
    else:
        item.concept_id = concept.id
        item.topic_id = concept.topic_id
        item.chapter_id = concept.chapter_id
        item.title = data["title"]
        item.objective = data["objective"]
        item.expected_knowledge = data["expected_knowledge"]
        item.essential_points = list(data["essential_points"])
        item.hint = data.get("hint")
        item.role = LearningItemRole(data["role"])
        item.difficulty = data["difficulty"]
        item.order = order
        # The user's own priority stays; one they never changed follows the author's.
        if item.priority == item.origin_priority:
            item.priority = data["priority"]
        item.origin_priority = data["priority"]
        _sync_questions(item, data["questions"])
    choices.apply(item, data.get("choices"))
    if data.get("question_image_type"):
        storage.save(
            drawings.question_image_key(item),
            storage.load(_listing_drawing_key(listing.id, listing.version, f"q-{data['key']}")),
        )
        item.question_image_type = data["question_image_type"]
    elif item.question_image_type:
        storage.delete(drawings.question_image_key(item))
        item.question_image_type = None
    if data["drawing_type"]:
        storage.save(
            drawings.reference_key(item),
            storage.load(_listing_drawing_key(listing.id, listing.version, data["key"])),
        )
        item.answer_format = "DRAWING"
        item.reference_drawing_type = data["drawing_type"]
    elif item.reference_drawing_type:
        storage.delete(drawings.reference_key(item))
        item.answer_format = "CHOICE" if item.choices else "TEXT"
        item.reference_drawing_type = None


def _sync_questions(item: LearningItem, questions: list[dict[str, Any]]) -> None:
    existing = list(item.questions)
    for position, q in enumerate(questions):
        if position < len(existing):
            existing[position].question_type = QuestionType(q["question_type"])
            existing[position].text = q["text"]
        else:
            item.questions.append(
                QuestionFormulation(
                    course_id=item.course_id,
                    question_type=QuestionType(q["question_type"]),
                    text=q["text"],
                )
            )
    for extra in existing[len(questions) :]:
        item.questions.remove(extra)


def _item_create(data: dict[str, Any]) -> LearningItemCreate:
    # model_construct: the snapshot was validated when it was taken from the author's course.
    return LearningItemCreate.model_construct(
        title=data["title"],
        objective=data["objective"],
        expected_knowledge=data["expected_knowledge"],
        essential_points=data["essential_points"],
        hint=data.get("hint"),
        role=LearningItemRole(data["role"]),
        difficulty=data["difficulty"],
        priority=data["priority"],
        questions=[
            QuestionCreate.model_construct(
                question_type=QuestionType(q["question_type"]), text=q["text"]
            )
            for q in data["questions"]
        ],
    )


# --- Shapes ---


# Courses published by the platform's administrator carry the platform's name (owner decision,
# 2026-12-03).
PLATFORM_AUTHOR = "Learnable"


def _author(db: Session, listing: MarketplaceListing) -> str:
    return _author_name(db.get(User, listing.author_id))


def _author_name(user: User | None) -> str:
    if user is not None and user.is_admin:
        return PLATFORM_AUTHOR
    return (user.display_name if user and user.display_name else None) or "A Recallable user"


def _summary(
    listing: MarketplaceListing, author: str, course_id: uuid.UUID | None
) -> ListingSummary:
    return ListingSummary(
        id=listing.id,
        title=listing.title,
        subtitle=listing.subtitle,
        description=listing.description,
        outcomes=list(listing.outcomes),
        audience=listing.audience,
        author_about=listing.author_about,
        level=Level(listing.level),
        study_level=StudyLevel(listing.study_level),
        category=Category(listing.category),
        language=listing.language,
        tags=list(listing.tags),
        author=author,
        price_cents=listing.price_cents,
        currency=listing.currency,
        version=listing.version,
        chapter_count=listing.chapter_count,
        item_count=listing.item_count,
        acquisition_count=listing.acquisition_count,
        rating_count=listing.rating_count,
        rating_average=_average(listing),
        published_at=listing.published_at,
        updated_at=listing.updated_at,
        status=listing.status,
        course_id=course_id,
    )


def _summaries(
    db: Session,
    listings: Sequence[MarketplaceListing],
    courses: Mapping[uuid.UUID, uuid.UUID | None],
) -> list[ListingSummary]:
    """Many listings at once, their authors read in one query. `courses`: listing → the user's
    course from it, where there is one."""
    author_ids = {listing.author_id for listing in listings}
    authors = {u.id: u for u in db.scalars(select(User).where(User.id.in_(author_ids)))}
    return [
        _summary(x, _author_name(authors.get(x.author_id)), courses.get(x.id)) for x in listings
    ]


def _mine(db: Session, listing: MarketplaceListing) -> MyListing:
    return MyListing(
        **_summary(listing, _author(db, listing), None).model_dump(),
        source_course_id=listing.source_course_id,
        preview_count=listing.preview_count,
    )


# --- ListingReviews: stars and a comment from people who have the course ---

REVIEW_LIMIT = 100


def _average(listing: MarketplaceListing) -> float | None:
    if listing.rating_count <= 0:
        return None
    return round(listing.rating_sum / listing.rating_count, 1)


def _review_of(db: Session, user_id: uuid.UUID, listing_id: uuid.UUID) -> MarketplaceReview | None:
    return db.scalar(
        select(MarketplaceReview).where(
            MarketplaceReview.listing_id == listing_id, MarketplaceReview.user_id == user_id
        )
    )


def _review_read(
    review: MarketplaceReview, name: str | None, viewer_id: uuid.UUID
) -> ListingReview:
    return ListingReview(
        id=review.id,
        author=name or "A Recallable user",
        rating=review.rating,
        comment=review.comment,
        created_at=review.created_at,
        updated_at=review.updated_at,
        is_mine=review.user_id == viewer_id,
        reply=review.reply,
        replied_at=review.replied_at,
    )


def reviews(db: Session, user_id: uuid.UUID, listing_id: uuid.UUID) -> ListingReviews:
    listing = _visible_listing(db, user_id, listing_id)
    rows = db.execute(
        select(MarketplaceReview, User.display_name)
        .join(User, User.id == MarketplaceReview.user_id)
        .where(MarketplaceReview.listing_id == listing.id)
        .order_by(MarketplaceReview.updated_at.desc())
        .limit(REVIEW_LIMIT)
    ).all()
    counts = dict(
        db.execute(
            select(MarketplaceReview.rating, func.count())
            .where(MarketplaceReview.listing_id == listing.id)
            .group_by(MarketplaceReview.rating)
        )
        .tuples()
        .all()
    )
    items = [_review_read(review, name, user_id) for review, name in rows]
    mine = _review_of(db, user_id, listing.id)
    me = db.get(User, user_id)
    return ListingReviews(
        count=listing.rating_count,
        average=_average(listing),
        distribution=[int(counts.get(stars, 0)) for stars in range(1, 6)],
        mine=_review_read(mine, me.display_name if me else None, user_id) if mine else None,
        can_review=(
            listing.author_id != user_id and _acquisition(db, user_id, listing.id) is not None
        ),
        items=items,
    )


def write_review(
    db: Session, user_id: uuid.UUID, listing_id: uuid.UUID, payload: ReviewWrite
) -> ListingReviews:
    """Writes or edits the viewer's review. Only someone who has the course can review it."""
    listing = _visible_listing(db, user_id, listing_id)
    if listing.author_id == user_id:
        raise ConflictError("You can't review your own course.", details={"reason": "own_listing"})
    if _acquisition(db, user_id, listing.id) is None:
        raise ConflictError(
            "Only people who have this course can review it.", details={"reason": "no_access"}
        )
    review = _review_of(db, user_id, listing.id)
    if review is None:
        review = MarketplaceReview(
            listing_id=listing.id,
            user_id=user_id,
            rating=payload.rating,
            comment=payload.comment,
            version=listing.version,
        )
        db.add(review)
        listing.rating_count += 1
        listing.rating_sum += payload.rating
        notifications.notify(
            db,
            listing.author_id,
            "course_review",
            actor_id=user_id,
            data={"listing_id": str(listing.id), "title": listing.title, "rating": payload.rating},
            link=f"/marketplace/{listing.id}",
        )
    else:
        listing.rating_sum += payload.rating - review.rating
        review.rating = payload.rating
        review.comment = payload.comment
        review.version = listing.version
        review.updated_at = utc_now()
    db.commit()
    return reviews(db, user_id, listing_id)


def delete_review(db: Session, user_id: uuid.UUID, listing_id: uuid.UUID) -> None:
    review = _review_of(db, user_id, listing_id)
    if review is not None:
        _remove_review(db, review)
        db.commit()


def _remove_review(db: Session, review: MarketplaceReview) -> None:
    listing = db.get(MarketplaceListing, review.listing_id)
    if listing is not None:
        listing.rating_count = max(0, listing.rating_count - 1)
        listing.rating_sum = max(0, listing.rating_sum - review.rating)
    db.delete(review)


def reply_to_review(db: Session, user_id: uuid.UUID, review_id: uuid.UUID, reply: str) -> None:
    """The course's author answers a review (an empty text removes the answer)."""
    review = db.get(MarketplaceReview, review_id)
    listing = db.get(MarketplaceListing, review.listing_id) if review else None
    if review is None or listing is None or listing.author_id != user_id:
        raise NotFoundError("Review not found")
    first = not review.reply and bool(reply)
    review.reply = reply
    review.replied_at = utc_now() if reply else None
    if first:
        notifications.notify(
            db,
            review.user_id,
            "review_reply",
            actor_id=user_id,
            data={"listing_id": str(listing.id), "title": listing.title},
            link=f"/marketplace/{listing.id}",
        )
    db.commit()


def moderate_review(db: Session, review_id: uuid.UUID) -> None:
    """An administrator removes a review (abuse, spam)."""
    review = db.get(MarketplaceReview, review_id)
    if review is None:
        raise NotFoundError("Review not found")
    _remove_review(db, review)
    db.commit()


def delete_reviews_of(db: Session, user_id: uuid.UUID) -> None:
    """Before an account is deleted: its reviews leave the listings' averages too."""
    for review in db.scalars(
        select(MarketplaceReview).where(MarketplaceReview.user_id == user_id)
    ).all():
        _remove_review(db, review)
    db.execute(delete(MarketplaceReview).where(MarketplaceReview.user_id == user_id))
