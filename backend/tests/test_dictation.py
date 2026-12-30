"""Dictation through Workers AI: what is sent, what is refused, and the daily allowance."""

import base64
import io
import json
import wave

import httpx
import pytest
from pydantic import ValidationError

from app.ai.speech import CloudflareWhisper, get_transcriber
from app.core.config import Settings, get_settings
from app.core.errors import AIUnavailableError
from app.main import app
from app.services import quota

URL = "/api/v1/dictation"


def recording(seconds=3.0, rate=16_000, channels=1):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\0\0" * int(seconds * rate) * channels)
    return buffer.getvalue()


class FakeWhisper:
    def __init__(self, text="La banca acquista la proprietà.", error=None):
        self.text, self.error, self.calls = text, error, []

    def transcribe(self, audio, *, language, context):
        self.calls.append((len(audio), language, context))
        if self.error:
            raise self.error
        return self.text


@pytest.fixture
def limits(monkeypatch):
    settings = get_settings()

    def _set(**values):
        for name, value in values.items():
            monkeypatch.setattr(settings, name, value)

    return _set


def use(fake):
    app.dependency_overrides[get_transcriber] = lambda: fake
    return fake


def send(client, headers, audio=None, **data):
    return client.post(
        URL,
        files={"file": ("answer.wav", recording() if audio is None else audio, "audio/wav")},
        data=data,
        headers=headers,
    )


def test_off_by_default_the_browser_does_it(client, auth_headers):
    use(None)
    headers = auth_headers("a@example.com")
    assert client.get(URL, headers=headers).json() == {"available": False, "max_seconds": 0}
    refused = send(client, headers)
    assert (refused.status_code, refused.json()["error_type"]) == (503, "ai_not_configured")


def test_needs_an_account(client):
    use(FakeWhisper())
    assert client.get(URL).status_code == 401
    assert send(client, {}).status_code == 401


def test_transcribes_with_the_language_and_what_the_student_sees(client, auth_headers):
    fake = use(FakeWhisper())
    headers = auth_headers("a@example.com")
    assert client.get(URL, headers=headers).json() == {"available": True, "max_seconds": 120}
    done = send(client, headers, language="it", context="Mutuo.\n Cos'è il mutuo?")
    assert done.json() == {"text": "La banca acquista la proprietà."}
    assert fake.calls == [(len(recording()), "it", "Mutuo. Cos'è il mutuo?")]
    assert send(client, headers, language="italiano").status_code == 422


@pytest.mark.parametrize(
    ("audio", "status"),
    [
        (b"not a recording", 415),
        (recording(rate=44_100), 415),
        (recording(channels=2), 415),
        (recording(seconds=130), 413),
    ],
)
def test_refuses_other_formats_and_long_recordings(client, auth_headers, audio, status):
    fake = use(FakeWhisper())
    assert send(client, auth_headers("a@example.com"), audio).status_code == status
    assert fake.calls == []


def test_the_length_is_measured_not_declared(client, auth_headers, limits):
    use(FakeWhisper())
    limits(dictation_daily_minutes=1)
    audio = bytearray(recording(seconds=100))
    audio[40:44] = (2**31).to_bytes(4, "little")  # a header that lies about its size
    assert send(client, auth_headers("a@example.com"), bytes(audio)).status_code == 429


def test_each_account_has_its_own_minutes(client, auth_headers, limits):
    use(FakeWhisper())
    limits(dictation_daily_minutes=1)
    ada, bob = auth_headers("ada@example.com"), auth_headers("bob@example.com")
    assert send(client, ada, recording(seconds=55)).status_code == 200
    assert client.get(URL, headers=ada).json() == {"available": False, "max_seconds": 5}
    refused = send(client, ada, recording(seconds=20))
    assert (refused.status_code, refused.json()["error_type"]) == (429, "quota_exceeded")
    assert client.get(URL, headers=bob).json()["available"] is True


def test_everyone_together_stays_within_the_free_allowance(client, auth_headers, limits):
    use(FakeWhisper())
    limits(dictation_shared_daily_minutes=1)
    assert send(client, auth_headers("ada@example.com"), recording(seconds=60)).status_code == 200
    bob = auth_headers("bob@example.com")
    assert client.get(URL, headers=bob).json()["available"] is False
    assert send(client, bob).status_code == 429


def test_a_failed_call_uses_nothing_and_other_limits_ignore_dictation(
    client, auth_headers, db_session, limits
):
    use(FakeWhisper(error=AIUnavailableError("down")))
    limits(dictation_daily_minutes=1)
    headers = auth_headers("a@example.com")
    assert send(client, headers, recording(seconds=50)).status_code == 503
    assert client.get(URL, headers=headers).json()["max_seconds"] == 60
    use(FakeWhisper())
    assert send(client, headers, recording(seconds=50)).status_code == 200
    assert quota.total_today(db_session) == 0


def whisper(handler):
    return CloudflareWhisper(
        "https://api.example/v4",
        "acc",
        "secret-token",
        "@cf/openai/whisper-large-v3-turbo",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_the_request_cloudflare_gets():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"])
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"success": True, "result": {"text": " Ciao \n mondo "}})

    assert whisper(handler).transcribe(b"wav", language="it", context="Mutuo") == "Ciao mondo"
    assert seen["url"].endswith("/accounts/acc/ai/run/@cf/openai/whisper-large-v3-turbo")
    assert seen["auth"] == "Bearer secret-token"
    body = seen["body"]
    assert base64.b64decode(body["audio"]) == b"wav"
    assert (body["language"], body["initial_prompt"], body["vad_filter"]) == ("it", "Mutuo", True)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429, json={"errors": [{"message": "daily free allocation"}]}),
        httpx.Response(200, json={"success": False}),
        httpx.Response(200, json={"result": {}}),
        httpx.Response(200, text="<html>"),
    ],
)
def test_cloudflare_failures_become_one_error(response):
    with pytest.raises(AIUnavailableError):
        whisper(lambda _request: response).transcribe(b"wav", language=None, context="")


def test_cloudflare_needs_its_credentials():
    base = {"_env_file": None, "auth_secret": "x" * 40, "dictation_provider": "cloudflare"}
    with pytest.raises(ValidationError, match="AI_CLOUDFLARE_API_TOKEN and AI_CLOUDFLARE_ACCOUNT"):
        Settings(**base, ai_cloudflare_api_token="", ai_cloudflare_account_id="")
    ok = Settings(**base, ai_cloudflare_api_token="t", ai_cloudflare_account_id="a")
    assert ok.dictation_provider == "cloudflare"
