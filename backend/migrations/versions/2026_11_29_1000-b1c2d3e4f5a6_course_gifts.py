"""Courses given as a gift by their author (marketplace_acquisitions.gifted_by_id).

Revision ID: b1c2d3e4f5a6
Revises: ae5f7b2c4d98
Create Date: 2026-11-29 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "ae5f7b2c4d98"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("marketplace_acquisitions", sa.Column("gifted_by_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("marketplace_acquisitions") as batch:
        batch.drop_column("gifted_by_id")
