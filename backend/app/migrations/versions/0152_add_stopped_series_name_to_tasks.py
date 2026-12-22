"""add stopped series name to tasks

Revision ID: 0152
Revises: 0151
Create Date: 2026-12-22 00:00:00.000000

A task that recurs in a journal series makes no copy when the series has no next
journal, and says so: "did not recur — no next *series name* journal" (spec
*Recurring Tasks*). ``stopped_series_name`` holds that series' name, and is NULL
on every other task.

It is the name at completion rather than a link, so renaming, merging or
deleting the series later does not change what the task says. Only a done task
may have one, and the CHECK is row-level, so a write that takes a task out of
*done* must clear it in the same statement.

The downgrade refuses while any task has a name, rather than discarding it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0152"
down_revision: str | None = "0151"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "tasks"
_COLUMN = "stopped_series_name"
_CHECK = "ck_tasks_stopped_series_only_when_done"
_STOPPED_ROWS = "SELECT count(*) FROM tasks WHERE stopped_series_name IS NOT NULL"


def upgrade() -> None:
    """Add the column and the CHECK that keeps it to done tasks."""
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(length=500), nullable=True))
    op.create_check_constraint(
        _CHECK, _TABLE, "stopped_series_name IS NULL OR status = 'done'"
    )


def downgrade() -> None:
    """Remove the column, refusing rather than discarding a stored name."""
    stopped = op.get_bind().execute(sa.text(_STOPPED_ROWS)).scalar()
    if stopped:
        raise RuntimeError(
            f"0152 cannot be downgraded: {stopped} task(s) record the series they "
            "stopped recurring in, which revision 0151 has no column for. Remove "
            "those values first."
        )

    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.drop_column(_TABLE, _COLUMN)
