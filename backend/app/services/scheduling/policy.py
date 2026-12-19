"""SchedulingPolicy: the only code that decides memory state, level, interval and due date
(docs/PROJECT_SPEC.md §42-48, docs/SCHEDULING.md).

Pure: no database, no AI, no clock. Callers pass `now` and a MemorySnapshot and persist the
returned one. That keeps every transition deterministic, testable and auditable, and lets other
policies (FSRS, adaptive) implement the same protocol later.

Chessable-style rules (owner decisions, 2026-09-24):
- encoding (LEARN) that isn't AGAIN puts the item on level 1 (EASY: level 2);
- GOOD and HARD advance one level; HARD also marks the item hard; EASY advances two;
- AGAIN returns to level 1 (a lapse if the item had been learned); from v3, to level 0;
- the next due date counts from the moment of the review, late or not; lateness is recorded;
- an answer given with a hint, or repeated after a near miss, never moves the item up: a success
  keeps its level (owner decisions, 2026-11-29 and 2026-12-19);
- from v4, a HARD answer, or a success after opening the concept, drops the item one level
  (owner decision, 2026-12-19).
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from app.models.enums import MemoryState, ReviewOutcome
from app.services.scheduling.config import (
    CHESSABLE_POLICY_NAME,
    CHESSABLE_POLICY_VERSION,
    CHESSABLE_V1_LADDER,
    CHESSABLE_V1_VERSION,
    CHESSABLE_V2_VERSION,
    CHESSABLE_V3_VERSION,
    GENTLE_LAPSE_DROP,
    MASTERY_LAPSE_DISCOUNT,
)


class SchedulingError(ValueError):
    """A transition the policy doesn't allow, e.g. reviewing an item that was never learned."""


@dataclass(frozen=True)
class MemorySnapshot:
    """A Learning Item's memory state (spec §48). Level 0 means not encoded yet."""

    state: MemoryState = MemoryState.NEW
    level: int = 0
    interval: timedelta | None = None
    due_at: datetime | None = None
    last_reviewed_at: datetime | None = None
    review_count: int = 0
    successful_review_count: int = 0
    failed_review_count: int = 0
    lapse_count: int = 0
    hard_count: int = 0
    # While the most recent answer was HARD (GOOD/EASY clear it; AGAIN doesn't).
    marked_hard: bool = False
    paused_at: datetime | None = None


@dataclass(frozen=True)
class Transition:
    before: MemorySnapshot
    after: MemorySnapshot
    outcome: ReviewOutcome
    reviewed_at: datetime
    # How long after `before.due_at` the review happened; 0 when on time or not due yet.
    lateness: timedelta


class SchedulingPolicy(Protocol):
    name: str
    version: str

    def process_learning(
        self, snapshot: MemorySnapshot, outcome: ReviewOutcome, now: datetime
    ) -> Transition:
        """First retrieval of a NEW item (LEARN). Success initializes its schedule."""
        ...

    def process_review(
        self,
        snapshot: MemorySnapshot,
        outcome: ReviewOutcome,
        now: datetime,
        *,
        assisted: bool = False,
        concept_opened: bool = False,
    ) -> Transition:
        """A review of an encoded item. `assisted`: answered with help, so a success keeps the
        level instead of raising it. `concept_opened`: the concept was studied before answering,
        so a success drops one level."""
        ...

    def pause(self, snapshot: MemorySnapshot, now: datetime) -> MemorySnapshot: ...

    def resume(self, snapshot: MemorySnapshot, now: datetime) -> MemorySnapshot: ...

    def mastery_estimate(self, snapshot: MemorySnapshot) -> float:
        """0-1: how well the item is likely retained, in this policy's own terms (spec §52).
        An estimate for progress displays, never used for scheduling."""
        ...


class ChessableStyleSchedulingPolicy:
    name = CHESSABLE_POLICY_NAME

    def __init__(
        self,
        ladder: tuple[timedelta, ...] = CHESSABLE_V1_LADDER,
        *,
        version: str = CHESSABLE_POLICY_VERSION,
        hard_holds_level: bool = True,
        gentle_first_lapse: bool = True,
        lapse_to_zero: bool = True,
        hard_drops_level: bool = True,
    ) -> None:
        if not ladder:
            raise ValueError("the ladder needs at least one level")
        self._ladder = ladder
        self.version = version
        # v2: HARD repeats the same interval instead of advancing (v1 advanced like GOOD).
        self._hard_holds_level = hard_holds_level
        # v2: a learned item's first slip drops GENTLE_LAPSE_DROP levels; v1 always went to 1.
        self._gentle_first_lapse = gentle_first_lapse
        # v3: a failed review goes back to level 0, due at once, until it is answered well.
        self._lapse_to_zero = lapse_to_zero
        # v4: HARD, or a success after opening the concept, drops one level (not a lapse).
        self._hard_drops_level = hard_drops_level

    @property
    def max_level(self) -> int:
        return len(self._ladder)

    def interval_for(self, level: int) -> timedelta:
        return self._ladder[level - 1]

    def process_learning(
        self, snapshot: MemorySnapshot, outcome: ReviewOutcome, now: datetime
    ) -> Transition:
        if snapshot.state is not MemoryState.NEW:
            raise SchedulingError("only a NEW item can be learned; review it instead")
        counted = _count(snapshot, outcome, now)
        if outcome is ReviewOutcome.AGAIN:
            # Not encoded yet: it stays NEW and comes back in the next LEARN session.
            return Transition(snapshot, counted, outcome, now, timedelta(0))
        level = min(2 if outcome is ReviewOutcome.EASY else 1, self.max_level)
        return Transition(snapshot, self._place(counted, level, now), outcome, now, timedelta(0))

    def process_review(
        self,
        snapshot: MemorySnapshot,
        outcome: ReviewOutcome,
        now: datetime,
        *,
        assisted: bool = False,
        concept_opened: bool = False,
    ) -> Transition:
        if snapshot.state is MemoryState.NEW:
            raise SchedulingError("a NEW item must be learned before it can be reviewed")
        lateness = max(now - snapshot.due_at, timedelta(0)) if snapshot.due_at else timedelta(0)
        counted = _count(snapshot, outcome, now)
        if outcome is ReviewOutcome.AGAIN:
            # A lapse is forgetting something already learned; failing again while relearning,
            # or at level 1, isn't a new one.
            lapse = snapshot.state in (MemoryState.REVIEW, MemoryState.MASTERED)
            if self._lapse_to_zero:
                return Transition(
                    snapshot,
                    self._restart(
                        replace(counted, lapse_count=counted.lapse_count + (1 if lapse else 0)),
                        now,
                    ),
                    outcome,
                    now,
                    lateness,
                )
            learned_before = lapse or snapshot.state is MemoryState.RELEARNING
            # Failing again while relearning (a second slip in a row) always restarts at 1.
            level = (
                max(1, snapshot.level - GENTLE_LAPSE_DROP)
                if lapse and self._gentle_first_lapse
                else 1
            )
            after = self._place(
                replace(counted, lapse_count=counted.lapse_count + (1 if lapse else 0)), level, now
            )
            if learned_before:
                after = replace(after, state=MemoryState.RELEARNING)
            return Transition(snapshot, after, outcome, now, lateness)
        hard = outcome is ReviewOutcome.HARD
        if self._hard_drops_level and (hard or concept_opened):
            if not hard:
                # Says nothing about how hard the item is: the mark stays as it was.
                counted = replace(counted, marked_hard=snapshot.marked_hard)
            level = snapshot.level - 1
            after = self._place(counted, level, now) if level >= 1 else self._restart(counted, now)
            return Transition(snapshot, after, outcome, now, lateness)
        if assisted or concept_opened:
            # Answered with help: not proof of recall, so no step up (and not "hard" either).
            counted = replace(
                counted, marked_hard=snapshot.marked_hard, hard_count=snapshot.hard_count
            )
            if snapshot.level == 0:
                return Transition(snapshot, self._restart(counted, now), outcome, now, lateness)
            return Transition(
                snapshot, self._place(counted, snapshot.level, now), outcome, now, lateness
            )
        if outcome is ReviewOutcome.EASY:
            step = 2
        elif hard and self._hard_holds_level:
            step = 0
        else:
            step = 1
        level = min(snapshot.level + step, self.max_level)
        if level == 0:
            # HARD while relearning: still not answered well, so still at level 0.
            return Transition(snapshot, self._restart(counted, now), outcome, now, lateness)
        return Transition(snapshot, self._place(counted, level, now), outcome, now, lateness)

    def pause(self, snapshot: MemorySnapshot, now: datetime) -> MemorySnapshot:
        return snapshot if snapshot.paused_at else replace(snapshot, paused_at=now)

    def resume(self, snapshot: MemorySnapshot, now: datetime) -> MemorySnapshot:
        """Restores the previous state (spec §56): the time spent paused is added to the due
        date, so a paused item doesn't come back overdue."""
        if snapshot.paused_at is None:
            return snapshot
        due = snapshot.due_at + (now - snapshot.paused_at) if snapshot.due_at else None
        return replace(snapshot, paused_at=None, due_at=due)

    def mastery_estimate(self, snapshot: MemorySnapshot) -> float:
        """Level over top level, discounted per lapse (1 lapse: 0.8x, 2: 0.67x, ...)."""
        if snapshot.state is MemoryState.NEW:
            return 0.0
        return (snapshot.level / self.max_level) / (
            1 + MASTERY_LAPSE_DISCOUNT * snapshot.lapse_count
        )

    def _restart(self, snapshot: MemorySnapshot, now: datetime) -> MemorySnapshot:
        """Level 0: relearning, no interval, due now (the session asks it again, and so does the
        next one until it has been answered well)."""
        return replace(snapshot, state=MemoryState.RELEARNING, level=0, interval=None, due_at=now)

    def _place(self, snapshot: MemorySnapshot, level: int, now: datetime) -> MemorySnapshot:
        interval = self.interval_for(level)
        if level == self.max_level:
            state = MemoryState.MASTERED
        elif level == 1:
            state = MemoryState.LEARNING
        else:
            state = MemoryState.REVIEW
        return replace(snapshot, state=state, level=level, interval=interval, due_at=now + interval)


def _count(snapshot: MemorySnapshot, outcome: ReviewOutcome, now: datetime) -> MemorySnapshot:
    failed = outcome is ReviewOutcome.AGAIN
    hard = outcome is ReviewOutcome.HARD
    return replace(
        snapshot,
        last_reviewed_at=now,
        review_count=snapshot.review_count + 1,
        successful_review_count=snapshot.successful_review_count + (0 if failed else 1),
        failed_review_count=snapshot.failed_review_count + (1 if failed else 0),
        hard_count=snapshot.hard_count + (1 if hard else 0),
        marked_hard=hard or (snapshot.marked_hard if failed else False),
    )


_POLICIES: dict[tuple[str, str], SchedulingPolicy] = {
    (CHESSABLE_POLICY_NAME, CHESSABLE_POLICY_VERSION): ChessableStyleSchedulingPolicy(),
    (CHESSABLE_POLICY_NAME, CHESSABLE_V3_VERSION): ChessableStyleSchedulingPolicy(
        version=CHESSABLE_V3_VERSION, hard_drops_level=False
    ),
    (CHESSABLE_POLICY_NAME, CHESSABLE_V2_VERSION): ChessableStyleSchedulingPolicy(
        version=CHESSABLE_V2_VERSION, lapse_to_zero=False, hard_drops_level=False
    ),
    (CHESSABLE_POLICY_NAME, CHESSABLE_V1_VERSION): ChessableStyleSchedulingPolicy(
        version=CHESSABLE_V1_VERSION,
        hard_holds_level=False,
        gentle_first_lapse=False,
        lapse_to_zero=False,
        hard_drops_level=False,
    ),
}


def get_policy(name: str = CHESSABLE_POLICY_NAME, version: str | None = None) -> SchedulingPolicy:
    """The policy a Learning Item is scheduled with. Items keep the version they started on."""
    if version is None:
        version = CHESSABLE_POLICY_VERSION if name == CHESSABLE_POLICY_NAME else ""
    try:
        return _POLICIES[(name, version)]
    except KeyError:
        raise SchedulingError(f"unknown scheduling policy {name} v{version}") from None
