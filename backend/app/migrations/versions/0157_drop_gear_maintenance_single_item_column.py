"""drop gear maintenance single item column

Revision ID: 0157
Revises: 0156
Create Date: 2027-01-02 12:00:00.000000

A GEAR_MAINTENANCE entry's gear items live in ``journal_gear_maintenance_items``
(0156). Every reader has moved there, so the entry's own ``gear_item_id``, kept as
a mirror of its first item while they moved, is dropped.

Downgrading re-adds it and refills it from each entry's first item.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0157"
down_revision: str | None = "0156"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "journal_gear_maintenance_data"


def upgrade() -> None:
    """Upgrade database schema."""
    op.drop_column(_TABLE, "gear_item_id")


def downgrade() -> None:
    """Downgrade database schema."""
    op.add_column(_TABLE, sa.Column("gear_item_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "journal_gear_maintenance_data_gear_item_id_fkey",
        _TABLE,
        "gear_items",
        ["gear_item_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE journal_gear_maintenance_data d
        SET gear_item_id = i.gear_item_id
        FROM (
            SELECT DISTINCT ON (journal_id) journal_id, gear_item_id
            FROM journal_gear_maintenance_items
            ORDER BY journal_id, position, gear_item_id
        ) i
        WHERE i.journal_id = d.journal_id
        """
    )
