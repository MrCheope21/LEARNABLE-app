"""How much a request may send: little without a sign-in, enough for the app's own requests with
one, a whole file only when uploading material. Counted as it arrives, whatever it declares."""

import os
import zipfile
from io import BytesIO

import pytest
from sqlalchemy import select

from app.models.user import User
from app.services.documents import extraction
from app.services.documents.extraction import ExtractionError
from app.services.question_banks import converting

API = "/api/v1"
MB = 1024 * 1024


def _chunks(total: int):
    """A body sent piece by piece, with no Content-Length."""
    for _ in range(total // 65536):
        yield b"x" * 65536


@pytest.mark.parametrize("declared", [True, False])
def test_without_a_sign_in_a_large_body_is_refused(client, declared):
    body = b"x" * (2 * MB) if declared else _chunks(2 * MB)
    response = client.post(f"{API}/auth/login", content=body)
    assert response.status_code == 413
    assert response.json()["error_type"] == "payload_too_large"


def test_a_made_up_sign_in_changes_nothing(client):
    headers = {"Authorization": "Bearer not.a.token"}
    course = "00000000-0000-0000-0000-000000000000"
    response = client.post(
        f"{API}/courses/{course}/documents", content=b"x" * (2 * MB), headers=headers
    )
    assert response.status_code == 413


@pytest.mark.parametrize("declared", [True, False])
def test_with_a_sign_in_only_an_upload_may_be_large(client, auth_headers, declared):
    headers = auth_headers("ada@example.com")
    body = b"x" * (12 * MB) if declared else _chunks(12 * MB)
    response = client.post(f"{API}/courses", content=body, headers=headers)
    assert response.status_code == 413
    # A drawn answer (3 MB, sent as text) passes: refused here only for not being a course.
    small = client.post(f"{API}/courses", content=b"x" * (5 * MB), headers=headers)
    assert small.status_code == 422


def _upload(client, headers, course_id, size):
    return client.post(
        f"{API}/courses/{course_id}/documents",
        files={"file": ("grande.txt", b"parola " * (size // 7), "text/plain")},
        headers=headers,
    )


def test_an_upload_may_be_as_large_as_the_account_allows(
    client, auth_headers, db_session, monkeypatch
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 9)
    monkeypatch.setattr(get_settings(), "admin_max_upload_mb", 11)
    headers = auth_headers("ada@example.com")
    course_id = client.post(f"{API}/courses", json={"title": "C"}, headers=headers).json()["id"]
    monkeypatch.setattr("app.api.documents.service.process_document", lambda *_: None)
    assert _upload(client, headers, course_id, 10 * MB).status_code == 413
    # The administrator's own limit counts from the start.
    db_session.scalar(select(User).where(User.email == "ada@example.com")).is_admin = True
    db_session.commit()
    assert _upload(client, headers, course_id, 10 * MB).status_code == 202
    assert _upload(client, headers, course_id, 12 * MB).status_code == 413


# --- Compressed files ---


def _zip(**entries: int) -> bytes:
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, size in entries.items():
            archive.writestr(name.replace("__", "/").replace("_dot_", "."), b"\0" * size)
    return out.getvalue()


def test_text_that_unpacks_into_a_huge_amount_is_refused():
    """A few kilobytes that become a hundred megabytes of XML would fill the server's memory."""
    bomb = _zip(word__document_dot_xml=extraction.MAX_TEXT_BYTES + 1)
    assert len(bomb) < MB
    with pytest.raises(ExtractionError, match="too large"):
        extraction.check_archive(bomb)
    extraction.check_archive(_zip(word__document_dot_xml=MB))


def test_pictures_may_take_more_room_than_text(monkeypatch):
    monkeypatch.setattr(extraction, "MAX_TEXT_BYTES", 1000)
    monkeypatch.setattr(extraction, "MAX_UNCOMPRESSED_BYTES", 5000)

    def with_picture(picture: bytes) -> bytes:
        out = BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/media/a.png", picture)
            archive.writestr("word/document.xml", b"\0" * 900)
        return out.getvalue()

    extraction.check_archive(with_picture(os.urandom(4000)))
    with pytest.raises(ExtractionError):
        extraction.check_archive(with_picture(os.urandom(6000)))
    # Text calling itself a picture is still text.
    with pytest.raises(ExtractionError):
        extraction.check_archive(with_picture(b"\0" * 4000))


def test_an_anki_package_loads_a_bounded_amount_of_pictures(monkeypatch):
    monkeypatch.setattr(converting, "MAX_MEDIA_BYTES", 1000)
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("media", '{"0": "a.png", "1": "b.png", "2": "c.png"}')
        for name, size in (("0", 600), ("1", 600), ("2", 300)):
            archive.writestr(name, b"\0" * size)
    with zipfile.ZipFile(out) as archive:
        media = converting.read_media(archive)
    assert {name: len(data) for name, data in media.items()} == {"a.png": 600, "c.png": 300}
