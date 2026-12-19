"""Progress, mastery estimates and review load (docs/PROJECT_SPEC.md §52-54, §68).

Curriculum progress (study states) and memory progress (Learning Item memory states) are kept
separate at every level, never merged into one score (spec §54). Mastery is an explicit
estimate from memory state; it is not a measurement of memory.

Everything is computed on read from the items' ReviewStates, so it can't drift from the
schedule. A Course has at most a few thousand items: a handful of queries, aggregated here.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from app.db.types import utc_now
from app.models.course import Chapter, Concept, Course, Topic
from app.models.enums import MemoryState, StudyState, XpReason
from app.models.learning import LearningItem, ReviewState
from app.models.review import Answer, Evaluation
from app.models.rewards import XpAward
from app.schemas.dashboard import PlannerHorizon
from app.schemas.progress import (
    ChapterProgress,
    ConceptProgress,
    CourseProgress,
    CourseSummary,
    CurriculumProgress,
    ExamPlan,
    HomeSummary,
    MemoryProgress,
    ReviewLoad,
    TopicProgress,
    WeakConcept,
)
from app.services.courses.service import get_owned_course
from app.services.planner import planner
from app.services.review.pool import eligible_items
from app.services.scheduling.store import policy_for, snapshot_of

MISCONCEPTIONS_PER_CONCEPT = 5


def course_progress(
    db: Session, user_id: uuid.UUID, course_id: uuid.UUID, utc_offset_minutes: int = 0
) -> CourseProgress:
    course = get_owned_course(db, user_id, course_id)
    chapters = db.scalars(
        select(Chapter)
        .where(Chapter.course_id == course_id)
        .order_by(Chapter.order, Chapter.created_at)
    ).all()
    topics = db.scalars(
        select(Topic).where(Topic.course_id == course_id).order_by(Topic.order, Topic.created_at)
    ).all()
    concepts = db.scalars(
        select(Concept)
        .where(Concept.course_id == course_id)
        .order_by(Concept.order, Concept.created_at)
        .options(load_only(Concept.topic_id, Concept.title, Concept.study_state))
    ).all()
    memory: dict[uuid.UUID, _Memory] = defaultdict(_Memory)
    for concept_id, state in _trained_states(db, course_id):
        memory[concept_id].add(state)
    misconceptions = _misconceptions(db, course_id)

    concepts_by_topic: dict[uuid.UUID, list[Concept]] = defaultdict(list)
    for concept in concepts:
        concepts_by_topic[concept.topic_id].append(concept)
    topics_by_chapter: dict[uuid.UUID, list[Topic]] = defaultdict(list)
    for topic in topics:
        topics_by_chapter[topic.chapter_id].append(topic)

    chapter_nodes = []
    course_memory = _Memory()
    for chapter in chapters:
        topic_nodes = []
        chapter_concepts: list[Concept] = []
        chapter_memory = _Memory()
        for topic in topics_by_chapter[chapter.id]:
            topic_concepts = concepts_by_topic[topic.id]
            chapter_concepts.extend(topic_concepts)
            topic_memory = _Memory()
            for c in topic_concepts:
                topic_memory.merge(memory[c.id])
            chapter_memory.merge(topic_memory)
            topic_nodes.append(
                TopicProgress(
                    id=topic.id,
                    title=topic.title,
                    curriculum=_curriculum(topic_concepts),
                    memory=topic_memory.read(),
                    concepts=[
                        ConceptProgress(
                            id=c.id,
                            title=c.title,
                            study_state=c.study_state,
                            memory=memory[c.id].read(),
                            misconceptions=misconceptions.get(c.id, []),
                        )
                        for c in topic_concepts
                    ],
                )
            )
        course_memory.merge(chapter_memory)
        chapter_nodes.append(
            ChapterProgress(
                id=chapter.id,
                title=chapter.title,
                curriculum=_curriculum(chapter_concepts),
                memory=chapter_memory.read(),
                topics=topic_nodes,
            )
        )
    load = _review_load(db, course_id, utc_offset_minutes)
    return CourseProgress(
        course_id=course_id,
        exam=exam_plan(db, course, load.new_to_learn, utc_offset_minutes),
        curriculum=_curriculum(concepts),
        memory=course_memory.read(),
        review_load=load,
        chapters=chapter_nodes,
    )


# The last part of the time before an exam is for reviewing, not for new material: a fifth of
# the days left, at most a week.
REVIEW_ONLY_SHARE = 5
REVIEW_ONLY_MAX_DAYS = 7
PACE_DAYS = 7


def exam_plan(
    db: Session, course: Course, new_left: int, utc_offset_minutes: int = 0
) -> ExamPlan | None:
    """How many new questions a day reach the exam date, against the pace of the last week
    (questions first learned per day, from the XP ledger)."""
    if course.exam_date is None:
        return None
    now = utc_now()
    today = now.astimezone(timezone(timedelta(minutes=utc_offset_minutes))).date()
    days_left = (course.exam_date - today).days
    learned = db.scalar(
        select(func.count(func.distinct(XpAward.learning_item_id))).where(
            XpAward.course_id == course.id,
            XpAward.reason == XpReason.INITIAL,
            XpAward.awarded_at >= now - timedelta(days=PACE_DAYS),
        )
    )
    pace = round((learned or 0) / PACE_DAYS, 1)
    learning_days = max(1, days_left - min(REVIEW_ONLY_MAX_DAYS, days_left // REVIEW_ONLY_SHARE))
    per_day = -(-new_left // learning_days) if new_left else 0
    if new_left == 0:
        status = "done"
    elif days_left < 0:
        status = "past"
    else:
        status = "on_track" if pace >= per_day else "behind"
    return ExamPlan(
        date=course.exam_date,
        days_left=days_left,
        new_left=new_left,
        new_per_day=per_day,
        pace=pace,
        status=status,  # type: ignore[arg-type]
    )


def review_load(
    db: Session, user_id: uuid.UUID, course_id: uuid.UUID, utc_offset_minutes: int = 0
) -> ReviewLoad:
    get_owned_course(db, user_id, course_id)
    return _review_load(db, course_id, utc_offset_minutes)


WEAK_CONCEPTS_SHOWN = 3


def home_summary(db: Session, user_id: uuid.UUID, utc_offset_minutes: int = 0) -> HomeSummary:
    courses = db.scalars(
        select(Course).where(Course.user_id == user_id).order_by(Course.created_at)
    ).all()
    summaries = [_course_summary(db, course, utc_offset_minutes) for course in courses]
    fields = [f for f in ReviewLoad.model_fields if f != "horizons"]
    totals = ReviewLoad(
        **{f: sum(getattr(s.review_load, f) for s in summaries) for f in fields},
        horizons=_summed_horizons([s.review_load.horizons for s in summaries]),
    )
    return HomeSummary(totals=totals, courses=summaries)


def _summed_horizons(per_course: list[list[PlannerHorizon]]) -> list[PlannerHorizon]:
    """All courses together, row by row (each course was counted at almost the same moment)."""
    if not per_course or not per_course[0]:
        return []
    return [
        PlannerHorizon(
            key=first.key,
            due_by=first.due_by,
            items=sum(rows[i].items for rows in per_course if len(rows) > i),
        )
        for i, first in enumerate(per_course[0])
    ]


def _course_summary(db: Session, course: Course, utc_offset_minutes: int) -> CourseSummary:
    titles: dict[uuid.UUID, str] = {}
    active = 0
    for concept_id, title, study_state in db.execute(
        select(Concept.id, Concept.title, Concept.study_state).where(Concept.course_id == course.id)
    ).tuples():
        titles[concept_id] = title
        active += study_state is StudyState.ACTIVE
    memory = _Memory()
    weakness: dict[uuid.UUID, tuple[int, int]] = {}
    for concept_id, state in _trained_states(db, course.id):
        memory.add(state)
        lapses, hard = weakness.get(concept_id, (0, 0))
        weakness[concept_id] = (lapses + state.lapse_count, hard + (1 if state.marked_hard else 0))
    weak = sorted(
        ((cid, lapses, hard) for cid, (lapses, hard) in weakness.items() if lapses or hard),
        key=lambda w: (-(w[1] + w[2]), titles.get(w[0], "")),
    )[:WEAK_CONCEPTS_SHOWN]
    return CourseSummary(
        course_id=course.id,
        title=course.title,
        review_load=_review_load(db, course.id, utc_offset_minutes),
        active_concepts=active,
        mastery=memory.read().mastery,
        weak_concepts=[
            WeakConcept(id=cid, title=titles.get(cid, ""), lapses=lapses, marked_hard=hard)
            for cid, lapses, hard in weak
        ],
    )


def _curriculum(concepts: Iterable[Concept]) -> CurriculumProgress:
    counts = dict.fromkeys(StudyState, 0)
    total = 0
    for concept in concepts:
        counts[concept.study_state] += 1
        total += 1
    return CurriculumProgress(
        concepts=total,
        not_studied=counts[StudyState.NOT_STUDIED],
        studied=counts[StudyState.STUDIED],
        active=counts[StudyState.ACTIVE],
        paused=counts[StudyState.PAUSED],
        completed=counts[StudyState.COMPLETED],
    )


def item_mastery(state: ReviewState) -> float:
    """The item's own policy interprets its own state (a level ladder here, stability in FSRS)."""
    return policy_for(state).mastery_estimate(snapshot_of(state))


def _trained_states(db: Session, course_id: uuid.UUID) -> Iterable[tuple[uuid.UUID, ReviewState]]:
    """(concept id, memory state) of every item in training, without the items' own texts."""
    return db.execute(
        select(LearningItem.concept_id, ReviewState)
        .join(ReviewState, ReviewState.learning_item_id == LearningItem.id)
        .where(LearningItem.course_id == course_id, LearningItem.in_training.is_(True))
    ).tuples()


@dataclass
class _Memory:
    """Running totals of a group of items. Each item is read once, into its Concept; Topics,
    Chapters and the Course add up the groups below them."""

    items: int = 0
    marked_hard: int = 0
    mastery_sum: float = 0.0
    counts: dict[MemoryState, int] = field(default_factory=lambda: dict.fromkeys(MemoryState, 0))

    def add(self, state: ReviewState) -> None:
        self.items += 1
        self.marked_hard += state.marked_hard
        self.mastery_sum += item_mastery(state)
        self.counts[state.state] += 1

    def merge(self, other: "_Memory") -> None:
        self.items += other.items
        self.marked_hard += other.marked_hard
        self.mastery_sum += other.mastery_sum
        for state, count in other.counts.items():
            self.counts[state] += count

    def read(self) -> MemoryProgress:
        return MemoryProgress(
            items_trained=self.items,
            new=self.counts[MemoryState.NEW],
            learning=self.counts[MemoryState.LEARNING],
            review=self.counts[MemoryState.REVIEW],
            relearning=self.counts[MemoryState.RELEARNING],
            mastered=self.counts[MemoryState.MASTERED],
            marked_hard=self.marked_hard,
            mastery=round(self.mastery_sum / self.items, 3) if self.items else None,
        )


def _review_load(db: Session, course_id: uuid.UUID, utc_offset_minutes: int) -> ReviewLoad:
    rows = db.execute(
        eligible_items(course_id)
        .order_by(None)
        .with_only_columns(ReviewState.state, ReviewState.due_at, ReviewState.paused_at)
    ).all()
    now = utc_now()
    local = timezone(timedelta(minutes=utc_offset_minutes))
    start_of_today = now.astimezone(local).replace(hour=0, minute=0, second=0, microsecond=0)
    end_today = start_of_today + timedelta(days=1)
    end_tomorrow = end_today + timedelta(days=1)
    end_week = end_today + timedelta(days=7)
    load = {
        "due_now": 0,
        "overdue": 0,
        "later_today": 0,
        "tomorrow": 0,
        "next_7_days": 0,
        "later": 0,
    }
    new = 0
    reviewable: list[datetime] = []
    for state, due_at, paused_at in rows:
        if state is MemoryState.NEW:
            new += 1
            continue
        if due_at is None or paused_at is not None:
            continue
        due = _aware(due_at)
        reviewable.append(due)
        if due <= now:
            load["due_now"] += 1
            if due < start_of_today:
                load["overdue"] += 1
        elif due < end_today:
            load["later_today"] += 1
        elif due < end_tomorrow:
            load["tomorrow"] += 1
        elif due < end_week:
            load["next_7_days"] += 1
        else:
            load["later"] += 1
    return ReviewLoad(**load, new_to_learn=new, horizons=planner(reviewable, now).horizons)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _misconceptions(db: Session, course_id: uuid.UUID) -> dict[uuid.UUID, list[str]]:
    rows = db.execute(
        select(LearningItem.concept_id, Evaluation.misconceptions)
        .join(Answer, Answer.id == Evaluation.answer_id)
        .join(LearningItem, LearningItem.id == Answer.learning_item_id)
        .where(
            Evaluation.course_id == course_id,
            LearningItem.course_id == course_id,
            Evaluation.user_argument.is_(None),
        )
        .order_by(Evaluation.created_at.desc())
        .limit(500)
    ).tuples()
    found: dict[uuid.UUID, list[str]] = defaultdict(list)
    for concept_id, items in rows:
        for text in items or []:
            bucket = found[concept_id]
            if text not in bucket and len(bucket) < MISCONCEPTIONS_PER_CONCEPT:
                bucket.append(text)
    return dict(found)
