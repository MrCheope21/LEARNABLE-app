"""Help never moves an item up a level (owner decisions, 2026-11-29 and 2026-12-19): a right
answer still earns XP, but after a hint the item stays at its level, and after opening the concept
it drops one. Help used in the first study doesn't count among the
three good answers."""

from datetime import UTC, datetime

from test_review import FULL, answer, card, concept, item, make_due, memory, start
from test_xp_consolidation import course, hint, studied, xp_of  # noqa: F401

from app.models.enums import MemoryState, ReviewOutcome
from app.services.scheduling.policy import ChessableStyleSchedulingPolicy, MemorySnapshot

NOW = datetime(2026, 11, 29, 9, tzinfo=UTC)
policy = ChessableStyleSchedulingPolicy()


def at(level, state=MemoryState.REVIEW):
    return MemorySnapshot(state=state, level=level, due_at=NOW)


def test_policy_help_keeps_the_level_and_its_interval():
    for outcome in (ReviewOutcome.GOOD, ReviewOutcome.EASY):
        after = policy.process_review(at(3), outcome, NOW, assisted=True).after
        assert (after.level, after.due_at) == (3, NOW + policy.interval_for(3))
        assert after.hard_count == 0
        assert after.marked_hard is False
    # Without help the same answer moves it up.
    assert policy.process_review(at(3), ReviewOutcome.GOOD, NOW).after.level == 4


def test_policy_help_at_level_zero_stays_at_zero():
    after = policy.process_review(
        at(0, MemoryState.RELEARNING), ReviewOutcome.GOOD, NOW, assisted=True
    ).after
    assert (after.state, after.level, after.due_at) == (MemoryState.RELEARNING, 0, NOW)


def test_policy_a_wrong_answer_with_help_is_still_wrong():
    after = policy.process_review(at(3), ReviewOutcome.AGAIN, NOW, assisted=True).after
    assert after.level == 0


def concept_help(client, headers, session_id):
    return client.post(f"/api/v1/review-sessions/{session_id}/concept-help", headers=headers)


def learned(client, headers, topic_id, db_session):
    """An item through its first study (three good answers): level 1, then made due."""
    c = concept(client, headers, topic_id)
    it = item(client, headers, c["id"])
    session = studied(client, headers, c["id"]).json()
    for _ in range(3):
        answer(client, headers, session["id"], FULL)
    assert memory(db_session, it["id"]).level == 1
    make_due(db_session, it["id"])
    return it


def test_concept_help_in_a_review_drops_a_level_but_earns_xp(client, course, db_session):  # noqa: F811
    headers, course_id, topic_id = course
    it = learned(client, headers, topic_id, db_session)
    session = start(client, headers, course_id, intent="SCHEDULED_REVIEW").json()

    helped = concept_help(client, headers, session["id"]).json()
    assert (helped["helped"], helped["revealed"], helped["concept_opened"]) == (True, False, True)
    # Reloading keeps it, and asking again doesn't record it twice.
    assert card(client, headers, session["id"])["card"]["hint"]["helped"] is True
    assert concept_help(client, headers, session["id"]).json() == helped

    result = answer(client, headers, session["id"], FULL).json()
    assert (result["hint_used"], result["concept_opened"]) == (True, True)
    assert xp_of(result) > 0
    assert (result["schedule"]["previous_level"], result["schedule"]["next_level"]) == (1, 0)
    assert memory(db_session, it["id"]).level == 0
    # Level zero: it must be answered well again, in this same session.
    assert card(client, headers, session["id"])["done"] is False


def test_a_hint_in_a_review_keeps_the_level(client, course, db_session):  # noqa: F811
    headers, course_id, topic_id = course
    it = learned(client, headers, topic_id, db_session)
    session = start(client, headers, course_id, intent="SCHEDULED_REVIEW").json()
    hint(client, headers, session["id"])
    result = answer(client, headers, session["id"], FULL).json()
    assert (result["hint_used"], result["concept_opened"]) == (True, False)
    assert result["schedule"]["next_level"] == 1
    assert memory(db_session, it["id"]).level == 1


def test_the_concept_after_the_hint_drops_the_level(client, course, db_session):  # noqa: F811
    headers, course_id, topic_id = course
    learned(client, headers, topic_id, db_session)
    session = start(client, headers, course_id, intent="SCHEDULED_REVIEW").json()
    hint(client, headers, session["id"])
    both = concept_help(client, headers, session["id"]).json()
    assert (both["revealed"], both["concept_opened"]) == (True, True)
    result = answer(client, headers, session["id"], FULL).json()
    assert result["schedule"]["next_level"] == 0


def test_a_review_without_help_moves_up(client, course, db_session):  # noqa: F811
    headers, course_id, topic_id = course
    it = learned(client, headers, topic_id, db_session)
    session = start(client, headers, course_id, intent="SCHEDULED_REVIEW").json()
    result = answer(client, headers, session["id"], FULL).json()
    assert (result["hint_used"], result["schedule"]["next_level"]) == (False, 2)
    assert memory(db_session, it["id"]).level == 2


def test_help_in_the_first_study_does_not_count(client, course, db_session):  # noqa: F811
    headers, _, topic_id = course
    c = concept(client, headers, topic_id)
    it = item(client, headers, c["id"])
    session = studied(client, headers, c["id"]).json()

    concept_help(client, headers, session["id"])
    helped = answer(client, headers, session["id"], FULL).json()
    assert helped["hint_used"] is True
    for _ in range(2):
        answer(client, headers, session["id"], FULL)
    # Two good answers without help so far: not learned yet, and the question comes back.
    assert memory(db_session, it["id"]).state is MemoryState.NEW
    last = answer(client, headers, session["id"], FULL).json()
    assert last["schedule"]["next_level"] == 1


def test_the_hint_after_the_concept_is_the_same_help(client, course, db_session):  # noqa: F811
    headers, course_id, topic_id = course
    learned(client, headers, topic_id, db_session)
    session = start(client, headers, course_id, intent="SCHEDULED_REVIEW").json()
    concept_help(client, headers, session["id"])
    shown = hint(client, headers, session["id"]).json()
    assert (shown["helped"], shown["revealed"]) == (True, True)
    assert shown["terms"]


def test_concept_help_records_nothing_when_learning(client, course):  # noqa: F811
    headers, course_id, topic_id = course
    c = concept(client, headers, topic_id)
    item(client, headers, c["id"])
    session = start(client, headers, course_id, intent="LEARN").json()
    assert concept_help(client, headers, session["id"]).json()["helped"] is False
