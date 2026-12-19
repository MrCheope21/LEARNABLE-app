"""Dictating answers (docs/AI.md "Dictation")."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.speech import SpeechTranscriber, get_transcriber
from app.auth.dependencies import get_current_user
from app.core.rate_limit import per_user
from app.db.session import get_db
from app.models.user import User
from app.services import dictation

router = APIRouter(tags=["dictation"])


class DictationStatus(BaseModel):
    # False: use the browser's own speech recognition (not set up, or nothing left today).
    available: bool
    # The longest recording accepted now, in seconds.
    max_seconds: int


class Transcript(BaseModel):
    text: str


# Shorter than this isn't worth starting: the browser's recognition takes over.
MIN_SECONDS = 10


@router.get("/dictation", response_model=DictationStatus)
def dictation_status(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    transcriber: SpeechTranscriber | None = Depends(get_transcriber),
) -> DictationStatus:
    seconds = dictation.seconds_available(db, transcriber, user)
    return DictationStatus(available=seconds >= MIN_SECONDS, max_seconds=seconds)


@router.post(
    "/dictation",
    response_model=Transcript,
    dependencies=[Depends(per_user("dictation", 60, 3600))],
)
def transcribe(
    file: Annotated[UploadFile, File()],
    language: Annotated[str | None, Form(pattern="^[a-z]{2}$")] = None,
    context: Annotated[str, Form(max_length=4000)] = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    transcriber: SpeechTranscriber | None = Depends(get_transcriber),
) -> Transcript:
    """The words of a recording (16 kHz mono 16-bit WAV). The recording isn't kept."""
    audio = file.file.read(dictation.max_bytes() + 1)
    return Transcript(text=dictation.transcribe(db, transcriber, user, audio, language, context))
