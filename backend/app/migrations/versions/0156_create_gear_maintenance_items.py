"""create gear maintenance items

Revision ID: 0156
Revises: 0155
Create Date: 2027-01-02 09:00:00.000000

One GEAR_MAINTENANCE entry can now list many gear items, the way a GEAR_USAGE
entry does (0119). The entry row in ``journal_gear_maintenance_data`` stays: it
is what makes a journal a GEAR_MAINTENANCE journal. Every existing entry's gear
item becomes its one listed item. No event is written, so nothing is pushed to
Snipe-IT for the journals this touches.

The entry's own ``gear_item_id`` is kept for now as a mirror of its first item,
so a worker not yet upgraded keeps working. It becomes nullable, and deleting a
gear item clears it rather than deleting the entry and its other items. A later
migration drops it.

An item's ``journal_id`` cascades on update as well as delete: merging journals
moves an entry by rewriting its ``journal_id``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0156"
down_revision: str | None = "0155"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIRROR_FK = "journal_gear_maintenance_data_gear_item_id_fkey"


def upgrade() -> None:
    """Upgrade database schema."""
    op.create_table(
        "journal_gear_maintenance_items",
        sa.Column(
            "journal_id",
            sa.Integer(),
            sa.ForeignKey(
                "journal_gear_maintenance_data.journal_id",
                ondelete="CASCADE",
                onupdate="CASCADE",
            ),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "gear_item_id",
            sa.UUID(),
            sa.ForeignKey("gear_items.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "position", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_journal_gear_maintenance_items_gear_item_id",
        "journal_gear_maintenance_items",
        ["gear_item_id"],
    )
    op.execute(
        """
        INSERT INTO journal_gear_maintenance_items (journal_id, gear_item_id)
        SELECT journal_id, gear_item_id
        FROM journal_gear_maintenance_data
        """
    )
    op.alter_column("journal_gear_maintenance_data", "gear_item_id", nullable=True)
    _replace_mirror_fk(ondelete="SET NULL")


def _replace_mirror_fk(*, ondelete: str) -> None:
    op.drop_constraint(_MIRROR_FK, "journal_gear_maintenance_data", type_="foreignkey")
    op.create_foreign_key(
        _MIRROR_FK,
        "journal_gear_maintenance_data",
        "gear_items",
        ["gear_item_id"],
        ["id"],
        ondelete=ondelete,
    )


def downgrade() -> None:
    """Downgrade database schema.

    The mirror is refreshed from each entry's first item, then an entry with no
    items, which the old schema cannot hold, is removed. Items beyond the first
    are dropped with their table.
    """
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
    op.execute("DELETE FROM journal_gear_maintenance_data WHERE gear_item_id IS NULL")
    _replace_mirror_fk(ondelete="CASCADE")
    op.alter_column("journal_gear_maintenance_data", "gear_item_id", nullable=False)
    op.drop_index(
        "ix_journal_gear_maintenance_items_gear_item_id",
        table_name="journal_gear_maintenance_items",
    )
    op.drop_table("journal_gear_maintenance_items")
