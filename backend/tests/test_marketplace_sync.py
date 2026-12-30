"""A new version reaches the people who have the course after the author's request, one course
at a time: it can't hold up the site, and one that is interrupted goes on later."""

import pytest
from sqlalchemy.orm import sessionmaker
from test_drawings import REFERENCE, upload
from test_marketplace import API, INFO, acquire, items_of, publish
from test_marketplace import author as author

from app.main import sweep_interrupted_jobs
from app.services import marketplace


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def buyers(client, auth_headers, author):
    listing_id = publish(client, author).json()["id"]
    out = []
    for name in ("ada", "bob", "eva"):
        headers = auth_headers(f"{name}@example.com")
        out.append((headers, acquire(client, headers, listing_id).json()["course_id"]))
    return out


def _reword(client, author, text):
    question = author["items"][0]["questions"][0]["id"]
    client.patch(f"{API}/questions/{question}", json={"text": text}, headers=author["headers"])


def _wording(client, buyer):
    headers, course_id = buyer
    return items_of(client, headers, course_id)[0]["questions"][0]["text"]


def _version(client, buyer):
    headers, course_id = buyer
    return client.get(f"{API}/courses/{course_id}", headers=headers).json()["marketplace_version"]


def test_one_course_that_cannot_be_updated_holds_up_neither_the_author_nor_the_others(
    client, author, buyers, monkeypatch, factory, storage
):
    broken = buyers[1][1]
    real = marketplace._sync

    def sync(db, storage, course, listing, **options):
        real(db, storage, course, listing, **options)
        if str(course.id) == broken:
            raise RuntimeError("disk full")

    monkeypatch.setattr(marketplace, "_sync", sync)
    _reword(client, author, "Nuova domanda?")
    republished = publish(client, author)
    assert republished.status_code == 200
    assert republished.json()["version"] == 2
    assert [_version(client, b) for b in buyers] == [2, 1, 2]

    # The next recovery pass tries it again.
    monkeypatch.setattr(marketplace, "_sync", real)
    sweep_interrupted_jobs(factory, storage)
    assert [_version(client, b) for b in buyers] == [2, 2, 2]
    assert {_wording(client, b) for b in buyers} == {"Nuova domanda?"}


def test_an_update_cut_short_by_a_restart_goes_on_afterwards(
    client, author, buyers, monkeypatch, factory, storage
):
    with monkeypatch.context() as stopped:
        stopped.setattr(marketplace, "bring_up_to_date", lambda *_: None)
        _reword(client, author, "Dopo il riavvio?")
        assert publish(client, author).json()["version"] == 2
    assert [_version(client, b) for b in buyers] == [1, 1, 1]
    sweep_interrupted_jobs(factory, storage)
    assert [_version(client, b) for b in buyers] == [2, 2, 2]
    assert _wording(client, buyers[0]) == "Dopo il riavvio?"


def test_drawings_of_the_old_version_go_once_every_course_has_the_new_one(
    client, author, buyers, storage
):
    assert upload(client, author["headers"], author["items"][0]["id"]).status_code == 200
    listing_id = publish(client, author).json()["id"]
    publish(client, author)
    assert {f.key.split("/")[2] for f in storage.list(f"marketplace/{listing_id}/")} == {"v3"}
    headers, course_id = buyers[2]
    mine = items_of(client, headers, course_id)[0]
    image = client.get(f"{API}/learning-items/{mine['id']}/reference-drawing", headers=headers)
    assert image.content == REFERENCE


def test_a_new_title_reaches_every_course_at_once(client, author, buyers):
    response = client.put(
        f"{API}/courses/{author['course']['id']}/marketplace/info",
        json={**INFO, "title": "Titolo nuovo"},
        headers=author["headers"],
    )
    assert response.status_code == 200
    for headers, course_id in buyers:
        course = client.get(f"{API}/courses/{course_id}", headers=headers).json()
        assert (course["title"], course["marketplace_version"]) == ("Titolo nuovo", 1)
