"""add redated by hand to tasks

Revision ID: 0157
Revises: 0156
Create Date: 2027-01-01 00:00:00.000000

A recurring task's copy moves along its series when events are cancelled or
restored, unless the user has re-dated it (spec *Recurring Tasks*).
``redated_by_hand`` records that they have.

Stored tasks start as false: nothing can set a series recurrence yet, so none of
them is a copy that an event could move.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0157"
down_revision: str | None = "0156"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "tasks"
_COLUMN = "redated_by_hand"


def upgrade() -> None:
    """Add the column, false on every stored task."""
    op.add_column(
        _TABLE,
        sa.Column(_COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Remove the column."""
    op.drop_column(_TABLE, _COLUMN)
