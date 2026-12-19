"""The passages a Learning Item was made from: cited beside its reference answer, and sent to
the evaluator as its authority."""

from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.ai.schemas import (
    SourcePassage,
)
from app.models.document import Document, DocumentChunk
from app.models.learning import LearningItem, LearningItemSource
from app.schemas.curriculum import ProposalSource

# Source text sent with one evaluation.
EVALUATION_CONTEXT_CHARS = 12_000


def _cited(item: LearningItem, *columns: Any) -> Select[Any]:
    """These columns of the item's own passages, in order; only of its own Course."""
    return (
        select(*columns)
        .select_from(DocumentChunk)
        .join(LearningItemSource, LearningItemSource.chunk_id == DocumentChunk.id)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            LearningItemSource.learning_item_id == item.id,
            LearningItemSource.course_id == item.course_id,
            DocumentChunk.course_id == item.course_id,
        )
        .order_by(LearningItemSource.created_at, DocumentChunk.position)
    )


def item_sources(db: Session, item: LearningItem) -> list[ProposalSource]:
    """Where the item comes from, without reading the passages' text."""
    rows = db.execute(
        _cited(
            item,
            DocumentChunk.id,
            DocumentChunk.document_id,
            Document.filename,
            DocumentChunk.page_number,
            DocumentChunk.page_end,
            DocumentChunk.section,
        )
    )
    return [
        ProposalSource(
            chunk_id=chunk_id,
            document_id=document_id,
            document_name=filename,
            page_number=page_number,
            page_end=page_end,
            section=section,
        )
        for chunk_id, document_id, filename, page_number, page_end, section in rows
    ]


def item_passages(db: Session, item: LearningItem) -> list[SourcePassage]:
    """The item's own passages, Course-scoped, within a budget: the evaluation's authority."""
    passages: list[SourcePassage] = []
    used = 0
    for chunk, filename in db.execute(_cited(item, DocumentChunk, Document.filename)):
        if passages and used + len(chunk.text) > EVALUATION_CONTEXT_CHARS:
            break
        passages.append(
            SourcePassage(
                ref=f"S{len(passages) + 1}",
                document_name=filename,
                page_number=chunk.page_number,
                page_end=chunk.page_end,
                section=chunk.section,
                text=chunk.text,
            )
        )
        used += len(chunk.text)
    return passages
