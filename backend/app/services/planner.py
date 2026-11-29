"""The planner's horizons, shared by the dashboard (all courses) and a course's progress page,
so both show the same rows: due now, within 1 hour, 4 hours, 1 day, 3 days, 7 days."""

from datetime import datetime, timedelta

from app.schemas.dashboard import Planner, PlannerHorizon

PLANNER_HORIZONS: tuple[tuple[str, timedelta], ...] = (
    ("now", timedelta(0)),
    ("1h", timedelta(hours=1)),
    ("4h", timedelta(hours=4)),
    # Rolling windows from now, not calendar days: "in 1 day" = the next 24 hours.
    ("1d", timedelta(days=1)),
    ("3d", timedelta(days=3)),
    ("7d", timedelta(days=7)),
)


def planner(due_dates: list[datetime], as_of: datetime) -> Planner:
    """Cumulative: each horizon counts every item due by then, overdue ones included."""
    horizons = []
    for key, delta in PLANNER_HORIZONS:
        due_by = as_of + delta
        horizons.append(
            PlannerHorizon(
                key=key,  # type: ignore[arg-type]
                due_by=due_by,
                items=sum(1 for due in due_dates if due <= due_by),
            )
        )
    return Planner(as_of=as_of, horizons=horizons)
