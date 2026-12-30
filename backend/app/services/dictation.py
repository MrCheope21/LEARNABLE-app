"""Dictated answers: checks the recording, its length and the daily allowance, then has it
transcribed. Nothing is kept but the seconds used."""

import io
import wave
from math import ceil

from sqlalchemy.orm import Session

from app.ai.speech import SpeechTranscriber
from app.core.config import get_settings
from app.core.errors import (
    AINotConfiguredError,
    AppError,
    PayloadTooLargeError,
    QuotaExceededError,
    UnsupportedMediaTypeError,
)
from app.models.user import User
from app.services import quota

SAMPLE_RATE = 16_000
_BYTES_PER_SECOND = SAMPLE_RATE * 2
# The WAV header, and a recording that stops a moment late.
_SLACK_SECONDS = 2
MAX_CONTEXT_CHARS = 400


def max_bytes() -> int:
    return (get_settings().dictation_max_seconds + _SLACK_SECONDS) * _BYTES_PER_SECOND + 1024


def duration_seconds(audio: bytes) -> float:
    """The length of the audio actually sent, not the one its header claims."""
    try:
        with wave.open(io.BytesIO(audio)) as recording:
            shape = (
                recording.getnchannels(),
                recording.getsampwidth(),
                recording.getframerate(),
            )
            frames = recording.readframes(recording.getnframes())
    except (wave.Error, EOFError) as exc:
        raise UnsupportedMediaTypeError("The recording must be a WAV file.") from exc
    if shape != (1, 2, SAMPLE_RATE):
        raise UnsupportedMediaTypeError("The recording must be 16 kHz, mono, 16-bit.")
    return len(frames) / _BYTES_PER_SECOND


def seconds_available(db: Session, transcriber: SpeechTranscriber | None, user: User) -> int:
    """The longest recording the account can make now; 0 when it can't dictate here."""
    if transcriber is None:
        return 0
    return min(get_settings().dictation_max_seconds, quota.dictation_seconds_left(db, user))


def transcribe(
    db: Session,
    transcriber: SpeechTranscriber | None,
    user: User,
    audio: bytes,
    language: str | None,
    context: str,
) -> str:
    if transcriber is None:
        raise AINotConfiguredError("Dictation isn't set up on this server.")
    if len(audio) > max_bytes():
        raise PayloadTooLargeError("The recording is too long.")
    seconds = ceil(duration_seconds(audio))
    if seconds == 0:
        return ""
    if seconds > quota.dictation_seconds_left(db, user) + _SLACK_SECONDS:
        raise QuotaExceededError(
            "Today's dictation allowance is used up. It renews at midnight UTC.",
            details={"reason": "daily_limit", "kind": quota.DICTATION},
        )
    # Reserved before the call, so recordings sent at the same time can't pass the limit together.
    quota.add_dictation(db, user, seconds)
    try:
        return transcriber.transcribe(
            audio, language=language, context=" ".join(context.split())[:MAX_CONTEXT_CHARS]
        )
    except AppError:
        quota.add_dictation(db, user, -seconds)
        raise
