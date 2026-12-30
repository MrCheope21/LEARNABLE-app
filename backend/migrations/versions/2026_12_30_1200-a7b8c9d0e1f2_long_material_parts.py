"""Long material is analyzed in parts: how far each document has been read.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-30 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "documents",
        sa.Column("analyzed_passages", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("curriculum_proposals", sa.Column("read_up_to", sa.JSON(), nullable=True))
    op.add_column(
        "curriculum_proposals",
        sa.Column("passages_before", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("curriculum_proposals") as batch:
        batch.drop_column("passages_before")
        batch.drop_column("read_up_to")
    with op.batch_alter_table("documents") as batch:
        batch.drop_column("analyzed_passages")
