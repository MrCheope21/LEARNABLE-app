"""Scheduling policy v4: HARD, or a right answer after opening the concept, drops one level.

Adds what records that the concept was opened, and moves every item to the new policy. Levels and
due dates don't change until the next answer.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-19 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    for table in ("hint_reveals", "answers"):
        op.add_column(
            table,
            sa.Column("concept_opened", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    # A reveal without words was the concept being opened.
    op.execute(sa.text("UPDATE hint_reveals SET concept_opened = true WHERE text = ''"))
    op.execute(
        "UPDATE review_states SET scheduling_policy_version = '4' "
        "WHERE scheduling_policy = 'chessable' AND scheduling_policy_version = '3'"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "UPDATE review_states SET scheduling_policy_version = '3' "
        "WHERE scheduling_policy = 'chessable' AND scheduling_policy_version = '4'"
    )
    for table in ("answers", "hint_reveals"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("concept_opened")
