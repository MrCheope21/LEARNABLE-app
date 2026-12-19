"""The study dashboard in one read (docs/XP_AND_ACTIVITY.md §6-7).

A fixed number of queries whatever the number of Courses (no per-Course round trips), all
scoped to the signed-in user, all computed against one `as_of` timestamp so the planner, due
counts and the next step agree. Due counts use the same eligibility as a SCHEDULED_REVIEW
session (app/services/review/pool.py), so "12 due" is 12 items a review would ask.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.types import utc_now
from app.models.course import Chapter, Concept, Course, Topic
from app.models.enums import EvaluationStatus, MemoryState, SessionIntent, StudyState
from app.models.learning import LearningItem, ReviewState
from app.models.marketplace import MarketplaceListing
from app.models.review import Answer, Evaluation, ReviewSession
from app.models.rewards import DailyActivity
from app.models.user import User
from app.schemas.dashboard import (
    Activity,
    ActivityDay,
    CourseCard,
    DailyGoal,
    Dashboard,
    LearnAction,
    NextConcept,
    NextStep,
    Streak,
    StreakDay,
    WeakConcept,
    WeakMisconception,
    WeakSpots,
    XpSummary,
)
from app.services.courses.service import get_owned_course
from app.services.planner import planner
from app.services.review import progress
from app.services.review.pool import eligible_items_for_user
from app.services.rewards.service import local_day, zone

DEFAULT_ACTIVITY_WEEKS = 12
MAX_ACTIVITY_WEEKS = 53
# A streak longer than this is reported as this; bounds the scan.
MAX_STREAK_DAYS = 400


def dashboard(db: Session, user: User, weeks: int = DEFAULT_ACTIVITY_WEEKS) -> Dashboard:
    as_of = utc_now()
    today = local_day(user.timezone, as_of)
    # Read once, shared by the course cards, the next step and the planner.
    unfinished = _unfinished_consolidations(db, user.id)
    reviewable = _reviewable_items(db, user.id)
    cards = _course_cards(db, user, as_of, unfinished, reviewable)
    xp_total = int(
        db.scalar(
            select(func.coalesce(func.sum(DailyActivity.xp), 0)).where(
                DailyActivity.user_id == user.id
            )
        )
        or 0
    )
    today_row = db.scalar(
        select(DailyActivity).where(DailyActivity.user_id == user.id, DailyActivity.day == today)
    )
    return Dashboard(
        as_of=as_of,
        timezone=zone(user.timezone).key,
        today=today,
        next_step=_next_step(cards, _active(db, unfinished, as_of), _good_rounds(db, unfinished)),
        courses=cards,
        xp=XpSummary(total=xp_total, today=today_row.xp if today_row else 0),
        streak=_streak(db, user.id, today),
        goal=DailyGoal(target=user.daily_goal, done=today_row.attempts if today_row else 0),
        planner=planner([i.due_at for i in reviewable if i.due_at is not None], as_of),
        activity=activity(db, user, weeks, today=today),
    )


def course_card(db: Session, user: User, course_id: uuid.UUID) -> CourseCard:
    get_owned_course(db, user.id, course_id)
    [card] = _course_cards(
        db,
        user,
        utc_now(),
        _unfinished_consolidations(db, user.id),
        _reviewable_items(db, user.id, course_id),
        course_id=course_id,
    )
    return card


WEAK_SPOT_LOOKBACK = timedelta(days=90)
WEAK_SPOT_EVALUATIONS_PER_ITEM = 3
WEAK_SPOT_CONCEPTS = 20
WEAK_SPOT_MISCONCEPTIONS = 5


@dataclass
class _Seen:
    text: str
    last_seen: datetime
    count: int = 0


def weak_spots(db: Session, user: User, course_id: uuid.UUID) -> WeakSpots:
    get_owned_course(db, user.id, course_id)
    # The latest few evaluations of each item, newest first (the cap is applied in SQL).
    recent = (
        select(
            Answer.learning_item_id.label("item_id"),
            Evaluation.misconceptions.label("misconceptions"),
            Evaluation.created_at.label("created_at"),
            func.row_number()
            .over(partition_by=Answer.learning_item_id, order_by=Evaluation.created_at.desc())
            .label("rank"),
        )
        .join(Answer, Answer.id == Evaluation.answer_id)
        .where(
            Evaluation.course_id == course_id,
            Evaluation.status == EvaluationStatus.COMPLETED,
            Evaluation.user_argument.is_(None),
            Evaluation.created_at >= utc_now() - WEAK_SPOT_LOOKBACK,
        )
        .subquery()
    )
    rows = db.execute(
        select(
            Concept.id,
            Concept.title,
            Topic.title,
            Chapter.title,
            recent.c.misconceptions,
            recent.c.created_at,
        )
        .join(LearningItem, LearningItem.id == recent.c.item_id)
        .join(Concept, Concept.id == LearningItem.concept_id)
        .join(Topic, Topic.id == Concept.topic_id)
        .join(Chapter, Chapter.id == Concept.chapter_id)
        .where(recent.c.rank <= WEAK_SPOT_EVALUATIONS_PER_ITEM)
        .order_by(recent.c.created_at.desc())
    ).all()

    titles: dict[uuid.UUID, tuple[str, str, str]] = {}
    found: dict[uuid.UUID, dict[str, _Seen]] = defaultdict(dict)
    for concept_id, concept, topic, chapter, misconceptions, created_at in rows:
        for text in misconceptions:
            titles[concept_id] = (concept, topic, chapter)
            # Rows come newest first, so the first sighting is the latest.
            seen = found[concept_id].setdefault(
                " ".join(text.casefold().split()), _Seen(text, created_at)
            )
            seen.count += 1

    concepts = []
    for concept_id, entries in found.items():
        top = sorted(entries.values(), key=lambda e: (-e.count, -e.last_seen.timestamp()))
        concept, topic, chapter = titles[concept_id]
        concepts.append(
            WeakConcept(
                concept_id=concept_id,
                concept_title=concept,
                topic_title=topic,
                chapter_title=chapter,
                total=sum(e.count for e in entries.values()),
                misconceptions=[
                    WeakMisconception(text=e.text, count=e.count, last_seen=e.last_seen)
                    for e in top[:WEAK_SPOT_MISCONCEPTIONS]
                ],
            )
        )
    concepts.sort(key=lambda c: (-c.total, c.concept_title))
    return WeakSpots(concepts=concepts[:WEAK_SPOT_CONCEPTS])


def activity(
    db: Session, user: User, weeks: int = DEFAULT_ACTIVITY_WEEKS, *, today: date | None = None
) -> Activity:
    weeks = max(1, min(weeks, MAX_ACTIVITY_WEEKS))
    today = today or local_day(user.timezone, utc_now())
    end = today + timedelta(days=6 - today.weekday())  # Sunday of this week
    start = end - timedelta(days=7 * weeks - 1)  # a Monday
    rows = db.scalars(
        select(DailyActivity)
        .where(
            DailyActivity.user_id == user.id,
            DailyActivity.day >= start,
            DailyActivity.day <= end,
        )
        .order_by(DailyActivity.day)
    ).all()
    return Activity(
        start=start,
        end=end,
        today=today,
        days=[ActivityDay(date=r.day, attempts=r.attempts, xp=r.xp) for r in rows],
    )


# --- Courses ---


@dataclass
class _ConceptRow:
    id: uuid.UUID
    course_id: uuid.UUID
    title: str
    state: StudyState
    # Its items in training (any eligibility), and how many of them are still NEW.
    trained: int
    trained_new: int


@dataclass
class _ReviewableItem:
    concept_id: uuid.UUID
    new: bool
    # When a review will ask it; None for a NEW item or one whose schedule is stopped.
    due_at: datetime | None


def _course_cards(
    db: Session,
    user: User,
    as_of: datetime,
    unfinished_sessions: list[ReviewSession],
    reviewable: list[_ReviewableItem],
    course_id: uuid.UUID | None = None,
) -> list[CourseCard]:
    """The card of every Course, or of `course_id` alone; `reviewable` covers the same Courses."""
    course_filter = [Course.user_id == user.id]
    if course_id is not None:
        course_filter.append(Course.id == course_id)
    courses = db.scalars(select(Course).where(*course_filter).order_by(Course.created_at)).all()
    if not courses:
        return []
    ids = [c.id for c in courses]

    items = (
        select(
            LearningItem.concept_id,
            func.count().label("trained"),
            func.sum(case((ReviewState.state == MemoryState.NEW, 1), else_=0)).label("new"),
        )
        .join(ReviewState, ReviewState.learning_item_id == LearningItem.id)
        .where(LearningItem.course_id.in_(ids), LearningItem.in_training.is_(True))
        .group_by(LearningItem.concept_id)
        .subquery()
    )
    # Concepts in course order (Chapter → Topic → Concept) with their items' counts, one query.
    concepts = [
        _ConceptRow(cid, course, title, state, int(trained or 0), int(new or 0))
        for cid, course, title, state, trained, new in db.execute(
            select(
                Concept.id,
                Concept.course_id,
                Concept.title,
                Concept.study_state,
                items.c.trained,
                items.c.new,
            )
            .join(Topic, Topic.id == Concept.topic_id)
            .join(Chapter, Chapter.id == Concept.chapter_id)
            .outerjoin(items, items.c.concept_id == Concept.id)
            .where(Concept.course_id.in_(ids))
            .order_by(
                Chapter.order,
                Chapter.created_at,
                Topic.order,
                Topic.created_at,
                Concept.order,
                Concept.created_at,
            )
        ).tuples()
    ]
    by_course: dict[uuid.UUID, list[_ConceptRow]] = defaultdict(list)
    for concept in concepts:
        by_course[concept.course_id].append(concept)

    # Reviewable items per Concept: due now, and NEW ones ready.
    due_now: dict[uuid.UUID, int] = defaultdict(int)
    new_ready: dict[uuid.UUID, int] = defaultdict(int)
    for item in reviewable:
        if item.new:
            new_ready[item.concept_id] += 1
        elif item.due_at is not None and item.due_at <= as_of:
            due_now[item.concept_id] += 1

    last_studied = dict(
        db.execute(
            select(Answer.course_id, func.max(Answer.finalized_at))
            .where(Answer.user_id == user.id, Answer.course_id.in_(ids))
            .group_by(Answer.course_id)
        )
        .tuples()
        .all()
    )
    unfinished = {s.course_id: s for s in unfinished_sessions}

    authors = _marketplace_authors(db, courses)

    cards = []
    for course in courses:
        course_concepts = by_course[course.id]
        studied = sum(1 for c in course_concepts if c.trained > 0 and c.trained_new == 0)
        items_total = sum(c.trained for c in course_concepts)
        items_new = sum(c.trained_new for c in course_concepts)
        cards.append(
            CourseCard(
                id=course.id,
                title=course.title,
                description=course.description,
                language=course.language,
                paused=course.paused,
                marketplace_author=authors.get(course.id),
                archived_at=course.archived_at,
                created_at=course.created_at,
                last_studied_at=last_studied.get(course.id),
                concepts_total=len(course_concepts),
                concepts_studied=studied,
                items_trained=items_total,
                items_introduced=items_total - items_new,
                due_now=sum(due_now[c.id] for c in course_concepts),
                new_ready=sum(new_ready[c.id] for c in course_concepts),
                learn=_learn_action(course_concepts, new_ready, unfinished.get(course.id)),
            )
        )
    return cards


def _reviewable_items(
    db: Session, user_id: uuid.UUID, course_id: uuid.UUID | None = None
) -> list[_ReviewableItem]:
    """Every item a session may ask, in all the user's Courses or in one."""
    stmt = eligible_items_for_user(user_id).order_by(None)
    if course_id is not None:
        stmt = stmt.where(LearningItem.course_id == course_id)
    rows = db.execute(
        stmt.with_only_columns(
            LearningItem.concept_id, ReviewState.state, ReviewState.due_at, ReviewState.paused_at
        )
    ).tuples()
    return [
        _ReviewableItem(
            concept_id,
            new=state is MemoryState.NEW,
            due_at=None
            if state is MemoryState.NEW or due_at is None or paused_at is not None
            else _aware(due_at),
        )
        for concept_id, state, due_at, paused_at in rows
    ]


def _marketplace_authors(db: Session, courses: Sequence[Course]) -> dict[uuid.UUID, str]:
    """Courses from the marketplace → their author's display name."""
    listing_ids = {c.marketplace_listing_id for c in courses if c.marketplace_listing_id}
    if not listing_ids:
        return {}
    names = dict(
        db.execute(
            select(MarketplaceListing.id, User.display_name)
            .join(User, User.id == MarketplaceListing.author_id)
            .where(MarketplaceListing.id.in_(listing_ids))
        )
        .tuples()
        .all()
    )
    return {
        c.id: names.get(c.marketplace_listing_id) or "A Recallable user"
        for c in courses
        if c.marketplace_listing_id
    }


def _learn_action(
    concepts: list[_ConceptRow],
    new_ready: dict[uuid.UUID, int],
    unfinished: ReviewSession | None,
) -> LearnAction:
    """Resume first (an unfinished batch holds rewarded rounds); then the first concept, in
    course order, with material ready; then the first concept still to activate. A course
    without concepts needs setting up; "none" means everything there has been learned."""
    if unfinished is not None:
        concept_id = uuid.UUID(unfinished.concept_ids[0]) if unfinished.concept_ids else None
        concept = next((c for c in concepts if c.id == concept_id), None)
        return LearnAction(kind="resume", concept=_next_concept(concept), session_id=unfinished.id)
    ready = next((c for c in concepts if new_ready.get(c.id, 0) > 0), None)
    if ready is not None:
        return LearnAction(kind="study", concept=_next_concept(ready), session_id=None)
    to_activate = next(
        (c for c in concepts if c.state in (StudyState.NOT_STUDIED, StudyState.STUDIED)), None
    )
    if to_activate is not None:
        return LearnAction(kind="activate", concept=_next_concept(to_activate), session_id=None)
    if not concepts:
        return LearnAction(kind="setup", concept=None, session_id=None)
    return LearnAction(kind="none", concept=None, session_id=None)


def _next_concept(concept: _ConceptRow | None) -> NextConcept | None:
    if concept is None:
        return None
    return NextConcept(id=concept.id, title=concept.title, study_state=concept.state)


def _unfinished_consolidations(db: Session, user_id: uuid.UUID) -> list[ReviewSession]:
    """Open consolidation batches with slots left, most recent first. Read-only: a batch whose
    remaining items were deleted meanwhile is closed when it's next opened."""
    sessions = db.scalars(
        select(ReviewSession)
        .where(
            ReviewSession.user_id == user_id,
            ReviewSession.intent == SessionIntent.CONSOLIDATION,
            ReviewSession.ended_at.is_(None),
        )
        .order_by(ReviewSession.started_at.desc())
    ).all()
    return [s for s in sessions if s.position < len(s.item_ids)]


# --- Next step ---

# An unfinished consolidation is suggested as the next step only while it is being worked on:
# answered (or started) this recently. Left longer, it stays on its course card, not on top.
ACTIVE_CONSOLIDATION_WINDOW = timedelta(hours=2)


def _active(db: Session, sessions: list[ReviewSession], as_of: datetime) -> list[ReviewSession]:
    """The open batches with activity within ACTIVE_CONSOLIDATION_WINDOW."""
    if not sessions:
        return []
    rows = db.execute(
        select(Answer.session_id, func.max(Answer.created_at))
        .where(Answer.session_id.in_([s.id for s in sessions]))
        .group_by(Answer.session_id)
    ).all()
    last_answer: dict[uuid.UUID, datetime] = {row[0]: row[1] for row in rows}
    since = as_of - ACTIVE_CONSOLIDATION_WINDOW
    return [s for s in sessions if _aware(last_answer.get(s.id) or s.started_at) >= since]


def _good_rounds(db: Session, sessions: list[ReviewSession]) -> dict[uuid.UUID, int]:
    """Per open consolidation batch: the good answers its current item already has."""
    return {
        s.id: progress.good_answers(db, s.id, uuid.UUID(s.item_ids[s.position])) for s in sessions
    }


def _next_step(
    cards: list[CourseCard], unfinished: list[ReviewSession], good_rounds: dict[uuid.UUID, int]
) -> NextStep:
    """One recommendation, by a fixed priority (docs/XP_AND_ACTIVITY.md §6):
    1. resume a consolidation batch being worked on right now (answered in the last 2 hours);
    2. review due items (the course with most due);
    3. continue new learning (the most recently studied course with something to learn);
    4. a course with no material yet: set it up (the most recently created);
    5. no course yet: create one; otherwise all caught up."""
    # Courses put away (paused or archived) are out of the recommendation.
    cards = [c for c in cards if c.archived_at is None and not c.paused]
    titles = {c.id: c.title for c in cards}
    unfinished = [s for s in unfinished if s.course_id in titles]
    if unfinished:
        session = unfinished[0]
        card = next((c for c in cards if c.id == session.course_id), None)
        concept = card.learn.concept if card and card.learn.session_id == session.id else None
        return NextStep(
            kind="resume_consolidation",
            course_id=session.course_id,
            course_title=titles.get(session.course_id),
            concept_id=concept.id if concept else None,
            concept_title=concept.title if concept else None,
            session_id=session.id,
            count=len(session.item_ids) - session.position,
            round=min(good_rounds.get(session.id, 0) + 1, progress.GOOD_ANSWERS_NEEDED),
            rounds_total=progress.GOOD_ANSWERS_NEEDED,
        )
    due = max(cards, key=lambda c: c.due_now, default=None)
    if due is not None and due.due_now > 0:
        return NextStep(kind="review", course_id=due.id, course_title=due.title, count=due.due_now)
    learnable = [c for c in cards if c.learn.kind in ("study", "activate")]
    if learnable:
        oldest = datetime.min.replace(tzinfo=UTC)
        card = max(
            learnable,
            key=lambda c: (c.learn.kind == "study", _aware(c.last_studied_at or oldest)),
        )
        concept = card.learn.concept
        return NextStep(
            kind="learn" if card.learn.kind == "study" else "activate",
            course_id=card.id,
            course_title=card.title,
            concept_id=concept.id if concept else None,
            concept_title=concept.title if concept else None,
        )
    empty = [c for c in cards if c.learn.kind == "setup"]
    if empty:
        newest = max(empty, key=lambda c: _aware(c.created_at))
        return NextStep(kind="setup_course", course_id=newest.id, course_title=newest.title)
    if not cards:
        return NextStep(kind="create_course")
    return NextStep(kind="all_caught_up")


# --- Streak, planner ---


def current_streak(db: Session, user_id: uuid.UUID, today: date) -> int:
    """Consecutive days with a completed answer (see `Streak.current`)."""
    return _streak(db, user_id, today).current


def _streak(db: Session, user_id: uuid.UUID, today: date) -> Streak:
    days = set(
        db.scalars(
            select(DailyActivity.day)
            .where(
                DailyActivity.user_id == user_id,
                DailyActivity.attempts > 0,
                DailyActivity.day <= today,
                DailyActivity.day > today - timedelta(days=MAX_STREAK_DAYS),
            )
            .order_by(DailyActivity.day.desc())
        )
    )
    today_complete = today in days
    # Yesterday's streak is still alive before today's first answer.
    cursor = today if today_complete else today - timedelta(days=1)
    current = 0
    while cursor in days:
        current += 1
        cursor -= timedelta(days=1)
    week = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    return Streak(
        current=current,
        today_complete=today_complete,
        last_7_days=[StreakDay(date=d, active=d in days) for d in week],
    )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)
