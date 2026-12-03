"""The author's "about me" on a marketplace page (marketplace_listings.author_about).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-03 11:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "marketplace_listings",
        sa.Column("author_about", sa.String(length=2000), nullable=False, server_default=""),
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("marketplace_listings") as batch:
        batch.drop_column("author_about")
