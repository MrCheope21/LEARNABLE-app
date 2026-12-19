"""Speech to text on Cloudflare Workers AI (docs/AI.md "Dictation").

Privacy: the recording and its transcript are never logged, stored or put into errors.
"""

import base64
from typing import Any, Protocol

import httpx

from app.ai.catalog import PROVIDERS
from app.ai.failures import FailureKind
from app.ai.transport import post_json
from app.core.config import Settings, get_settings
from app.core.errors import AIUnavailableError

_TIMEOUT_SECONDS = 45


class SpeechTranscriber(Protocol):
    def transcribe(self, audio: bytes, *, language: str | None, context: str) -> str: ...


class CloudflareWhisper:
    def __init__(
        self,
        base_url: str,
        account_id: str,
        api_token: str,
        model: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/accounts/{account_id}/ai/run/{model}"
        self._headers = {"Authorization": f"Bearer {api_token}"}
        self._client = client or httpx.Client(timeout=_TIMEOUT_SECONDS)

    def transcribe(self, audio: bytes, *, language: str | None, context: str) -> str:
        body: dict[str, Any] = {
            "audio": base64.b64encode(audio).decode(),
            "task": "transcribe",
            # Silence is cut first: Whisper tends to invent words for it.
            "vad_filter": True,
            "condition_on_previous_text": False,
        }
        if language:
            body["language"] = language
        if context:
            body["initial_prompt"] = context
        response = post_json(self._client, self._url, body, self._headers)
        try:
            payload = response.json()
            if payload.get("success") is False:
                raise ValueError("unsuccessful")
            text = payload["result"]["text"]
            if not isinstance(text, str):
                raise TypeError("text is not a string")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise AIUnavailableError(
                "The transcription service's response wasn't in the expected format.",
                details={"reason": "bad_response", "failure": FailureKind.PROVIDER_UNAVAILABLE},
            ) from exc
        return " ".join(text.split())


def build_transcriber(settings: Settings) -> SpeechTranscriber | None:
    if settings.dictation_provider != "cloudflare":
        return None
    return CloudflareWhisper(
        base_url=settings.ai_cloudflare_base_url.strip()
        or PROVIDERS["cloudflare"].default_base_url
        or "",
        account_id=settings.ai_cloudflare_account_id.strip(),
        api_token=settings.ai_cloudflare_api_token.get_secret_value().strip(),
        model=settings.dictation_model,
    )


def get_transcriber() -> SpeechTranscriber | None:
    """A dependency: None when dictation is left to the browser."""
    return build_transcriber(get_settings())
