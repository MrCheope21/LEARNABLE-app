"""Help before answering: the hint, and the concept opened from the question. Recorded before
it is shown, so the answer to that slot counts as helped whatever the client does next."""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.models.enums import (
    SessionIntent,
)
from app.models.learning import LearningItem, QuestionFormulation
from app.models.review import ReviewSession
from app.models.rewards import HintReveal
from app.schemas.review import (
    HintState,
)
from app.services.learning import choices
from app.services.review.session_state import (
    commit_keeping_loaded,
    current_item,
    get_owned_session,
    pending_answer,
    pick_question,
)
from app.services.rewards import service as rewards
from app.services.rewards.hints import Cues, build_cues


def _automatic_cues(item: LearningItem, question: QuestionFormulation) -> Cues | None:
    """Cues cut from the reference when the author wrote no hint. None for multiple choice: its
    reference is the right option itself, so any cue would give it away."""
    if item.answer_format == choices.CHOICE:
        return None
    return build_cues(list(item.essential_points), item.expected_knowledge, question.text)


def hint_state(
    db: Session, session: ReviewSession, item: LearningItem, question: QuestionFormulation
) -> HintState:
    written = (item.hint or "").strip()
    cues = None if written else _automatic_cues(item, question)
    revealed = rewards.hint_for_slot(db, session.id, session.position)
    if revealed is not None and revealed.text == "":
        # Only the concept was looked at: help is used, the hint itself can still be shown.
        return HintState(
            available=bool(written) or cues is not None,
            revealed=False,
            text=None,
            helped=True,
            concept_opened=revealed.concept_opened,
        )
    if revealed is not None and written:
        return HintState(
            available=True,
            revealed=True,
            text=revealed.text,
            helped=True,
            concept_opened=revealed.concept_opened,
        )
    if revealed is not None:
        return HintState(
            available=True,
            revealed=True,
            text=revealed.text,
            point_count=cues.point_count if cues else None,
            terms=cues.terms
            if cues
            else [t.strip() for t in revealed.text.split(",") if t.strip()],
            helped=True,
            concept_opened=revealed.concept_opened,
        )
    available = session.intent is not SessionIntent.LEARN and (bool(written) or cues is not None)
    return HintState(available=available, revealed=False, text=None)


def reveal_hint(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> HintState:
    """Shows the hint for the current question slot. Stored before it's returned, so the answer
    to this slot is hint-assisted whatever the client does next; asking again returns the same
    hint. Nothing is recorded when there's no hint to show."""
    session = get_owned_session(db, user_id, session_id)
    item = current_item(db, session)
    if item is None:
        db.commit()
        raise ConflictError("This session is finished.", details={"reason": "session_finished"})
    existing = rewards.hint_for_slot(db, session.id, session.position)
    if existing is not None and existing.text:
        return hint_state(db, session, item, pick_question(item))
    if pending_answer(db, session, item) is not None:
        raise ConflictError(
            "This question has already been answered.", details={"reason": "answer_pending"}
        )
    if session.intent is SessionIntent.LEARN:
        # The reference answer is on screen before recall in LEARN: a hint means nothing there.
        raise ConflictError(
            "Hints aren't used when learning with the answer shown.",
            details={"reason": "hint_unavailable"},
        )
    question = pick_question(item)
    text = (item.hint or "").strip()[:300]
    if not text:
        cues = _automatic_cues(item, question)
        if cues is None:
            raise ConflictError(
                "There's no hint for this question.", details={"reason": "hint_unavailable"}
            )
        text = cues.text
    if existing is not None:
        # The concept was looked at first: the same help, now with the hint's words.
        existing.text = text
        commit_keeping_loaded(db)
        return hint_state(db, session, item, question)
    db.add(
        HintReveal(
            user_id=user_id,
            course_id=session.course_id,
            session_id=session.id,
            slot=session.position,
            learning_item_id=item.id,
            question_formulation_id=question.id,
            text=text,
        )
    )
    try:
        commit_keeping_loaded(db)
    except IntegrityError:
        # A concurrent reveal of the same slot won: show that one.
        db.rollback()
        if rewards.hint_for_slot(db, session.id, session.position) is None:
            raise
    return hint_state(db, session, item, question)


def look_at_concept(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> HintState:
    """The student opens the question's concept before answering: that is more help
    than a hint. Stored for the current slot, so the answer earns half XP and, if right, drops
    the item one level. Nothing is recorded in LEARN, where the answer is on screen anyway."""
    session = get_owned_session(db, user_id, session_id)
    item = current_item(db, session)
    if item is None:
        db.commit()
        raise ConflictError("This session is finished.", details={"reason": "session_finished"})
    question = pick_question(item)
    existing = rewards.hint_for_slot(db, session.id, session.position)
    if session.intent is SessionIntent.LEARN or (existing is not None and existing.concept_opened):
        return hint_state(db, session, item, question)
    if pending_answer(db, session, item) is not None:
        raise ConflictError(
            "This question has already been answered.", details={"reason": "answer_pending"}
        )
    if existing is not None:
        # The hint was shown first: now the concept too, which counts for more.
        existing.concept_opened = True
        commit_keeping_loaded(db)
        return hint_state(db, session, item, question)
    db.add(
        HintReveal(
            user_id=user_id,
            course_id=session.course_id,
            session_id=session.id,
            slot=session.position,
            learning_item_id=item.id,
            question_formulation_id=question.id,
            text="",
            concept_opened=True,
        )
    )
    try:
        commit_keeping_loaded(db)
    except IntegrityError:
        db.rollback()
    return hint_state(db, session, item, question)
