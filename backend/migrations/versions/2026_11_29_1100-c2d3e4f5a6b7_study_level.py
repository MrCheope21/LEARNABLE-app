"""The school stage a marketplace course is for (marketplace_listings.study_level).

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-11-29 11:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "marketplace_listings",
        sa.Column("study_level", sa.String(length=24), nullable=False, server_default="general"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("marketplace_listings") as batch:
        batch.drop_column("study_level")
