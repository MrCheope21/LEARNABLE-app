"""A due question counts once: asked again in a session only while it is still failed, and never
in a second session once it has been reviewed. The help shown for a question stays with it."""

from test_review import FULL, WRONG, answer, card, concept, item, learn, make_due, memory, start
from test_review import course as course

API = "/api/v1"


def _due_items(client, course, db_session, *titles, **extra):
    headers, course_id, _, topic_id = course
    made = concept(client, headers, topic_id)
    items = [
        item(client, headers, made["id"], title, hint=f"Aiuto {title}", **extra) for title in titles
    ]
    learn(client, headers, course_id)
    for one in items:
        make_due(db_session, one["id"])
    return headers, course_id, items


def test_a_failed_answer_regraded_good_is_not_asked_again(client, course, db_session):
    headers, course_id, [only] = _due_items(client, course, db_session, "Uno")
    session = start(client, headers, course_id, "SCHEDULED_REVIEW").json()
    failed = answer(client, headers, session["id"], WRONG).json()
    assert card(client, headers, session["id"])["done"] is False  # failed: it comes back
    client.post(
        f"{API}/answers/{failed['answer_id']}/override", json={"outcome": "GOOD"}, headers=headers
    )
    level = memory(db_session, only["id"]).level
    assert level > 1
    assert card(client, headers, session["id"])["done"] is True
    assert memory(db_session, only["id"]).level == level


def test_a_question_open_on_two_devices_goes_up_one_level_only(client, course, db_session):
    headers, course_id, [one, two] = _due_items(client, course, db_session, "Uno", "Due")
    first, second = (start(client, headers, course_id, "SCHEDULED_REVIEW").json() for _ in range(2))
    answered = card(client, headers, first["id"])["card"]["learning_item_id"]
    assert card(client, headers, second["id"])["card"]["learning_item_id"] == answered
    answer(client, headers, first["id"], FULL)
    level = memory(db_session, answered).level
    # The other device goes on with what is still due.
    other = two["id"] if answered == one["id"] else one["id"]
    assert card(client, headers, second["id"])["card"]["learning_item_id"] == other
    assert memory(db_session, answered).level == level


def test_a_late_answer_from_another_device_does_not_move_the_schedule(client, course, db_session):
    """The question was on both screens when it was answered on one of them."""
    headers, course_id, [only] = _due_items(client, course, db_session, "Uno")
    first, second = (start(client, headers, course_id, "SCHEDULED_REVIEW").json() for _ in range(2))
    question = card(client, headers, second["id"])["card"]["question"]["id"]
    answer(client, headers, first["id"], FULL)
    level = memory(db_session, only["id"]).level
    late = client.post(
        f"{API}/review-sessions/{second['id']}/answers",
        json={"question_formulation_id": question, "text": FULL},
        headers=headers,
    )
    assert late.status_code == 409
    assert late.json()["details"]["reason"] == "session_finished"
    assert memory(db_session, only["id"]).level == level


def test_a_hint_stays_with_its_question_when_another_is_picked(client, course, db_session):
    headers, course_id, [one, two] = _due_items(client, course, db_session, "Uno", "Due")
    session = start(client, headers, course_id, "SCHEDULED_REVIEW").json()
    titles = {one["id"]: "Uno", two["id"]: "Due"}
    helped = card(client, headers, session["id"])["card"]["learning_item_id"]
    other = two["id"] if helped == one["id"] else one["id"]
    url = f"{API}/review-sessions/{session['id']}"
    assert client.post(f"{url}/hint", headers=headers).json()["text"] == f"Aiuto {titles[helped]}"

    def pick(item_id):
        client.post(f"{url}/pick", json={"learning_item_id": item_id}, headers=headers)
        return card(client, headers, session["id"])["card"]["hint"]

    hint = pick(other)
    assert (hint["revealed"], hint["helped"], hint["text"]) == (False, False, None)
    client.post(f"{url}/hint", headers=headers)
    # Back and forth: each keeps its own.
    assert pick(helped)["text"] == f"Aiuto {titles[helped]}"
    assert pick(other)["text"] == f"Aiuto {titles[other]}"
    assert answer(client, headers, session["id"], FULL).json()["hint_used"] is True
    assert card(client, headers, session["id"])["card"]["hint"]["text"] == f"Aiuto {titles[helped]}"


def test_help_on_one_question_does_not_mark_the_one_picked_instead(client, course, db_session):
    headers, course_id, [one, two] = _due_items(client, course, db_session, "Uno", "Due")
    session = start(client, headers, course_id, "SCHEDULED_REVIEW").json()
    url = f"{API}/review-sessions/{session['id']}"
    helped = card(client, headers, session["id"])["card"]["learning_item_id"]
    client.post(f"{url}/hint", headers=headers)
    other = two["id"] if helped == one["id"] else one["id"]
    client.post(f"{url}/pick", json={"learning_item_id": other}, headers=headers)
    assert answer(client, headers, session["id"], FULL).json()["hint_used"] is False
    assert answer(client, headers, session["id"], FULL).json()["hint_used"] is True
