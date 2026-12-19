"""An author gives a published course to at most three people, by username or email."""

from sqlalchemy import select
from test_marketplace import API, author, publish  # noqa: F401

from app.models.community import Notification
from app.models.user import User


def gifts(client, headers, course_id):
    return client.get(f"{API}/courses/{course_id}/gifts", headers=headers)


def give(client, headers, course_id, to):
    return client.post(f"{API}/courses/{course_id}/gifts", json={"to": to}, headers=headers)


def test_a_course_is_given_only_once_published(client, author):  # noqa: F811
    course_id = author["course"]["id"]
    assert gifts(client, author["headers"], course_id).json() == {
        "items": [],
        "limit": 3,
        "can_give": False,
    }
    refused = give(client, author["headers"], course_id, "friend@example.com")
    assert refused.status_code == 409
    assert refused.json()["details"]["reason"] == "not_published"


def test_giving_by_email_or_username_up_to_three(client, auth_headers, author, db_session):  # noqa: F811
    publish(client, author)
    course_id = author["course"]["id"]
    friends = [auth_headers(f"amico{n}@example.com") for n in range(4)]
    db_session.scalar(select(User).where(User.email == "amico1@example.com")).username = "giulia"
    db_session.commit()

    assert give(client, author["headers"], course_id, "Amico0@Example.com").status_code == 201
    assert give(client, author["headers"], course_id, "@giulia").status_code == 201
    # It's in their courses, read-only like any marketplace course, and they're told.
    courses = client.get(f"{API}/courses", headers=friends[1]).json()
    assert len(courses) == 1
    assert courses[0]["title"].startswith("Diritto commerciale")
    friend = db_session.scalar(select(User).where(User.email == "amico1@example.com"))
    note = db_session.scalar(select(Notification).where(Notification.user_id == friend.id))
    assert note.kind == "course_gifted"

    again = give(client, author["headers"], course_id, "giulia")
    assert again.json()["details"]["reason"] == "already_acquired"
    missing = give(client, author["headers"], course_id, "nessuno@example.com")
    assert missing.status_code == 404
    mine = give(client, author["headers"], course_id, "author@example.com")
    assert mine.json()["details"]["reason"] == "own_listing"

    assert give(client, author["headers"], course_id, "amico2@example.com").status_code == 201
    limit = give(client, author["headers"], course_id, "amico3@example.com")
    assert limit.json()["details"]["reason"] == "gift_limit"
    listed = gifts(client, author["headers"], course_id).json()
    assert (len(listed["items"]), listed["can_give"]) == (3, True)
    assert "giulia" in [g["name"] for g in listed["items"]]


def test_only_the_author_can_give(client, auth_headers, author):  # noqa: F811
    listing = publish(client, author).json()
    buyer = auth_headers("buyer@example.com")
    copy = client.post(f"{API}/marketplace/listings/{listing['id']}/acquire", headers=buyer).json()
    refused = give(client, buyer, copy["course_id"], "author@example.com")
    assert refused.json()["details"]["reason"] == "not_the_author"
