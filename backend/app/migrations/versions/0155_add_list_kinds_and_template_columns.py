"""add list kinds and template columns to task_lists

Revision ID: 0155
Revises: 0154
Create Date: 2026-12-31 00:00:00.000000

A list is one of three kinds (spec *Task Lists*, *Series Template Lists*):
``ordinary``, ``template`` — a pattern, not work — or ``instance``, the copy of
a template made for one journal of a series. With the kind come:

- ``copied_from_template_id`` — the template a list was made from: an instance
  list, or an ordinary one made by *Use template*.
- ``attached_series_id`` / ``regeneration_mode`` — the one series a template is
  attached to and when its copies are made (``each_journal``: when each journal
  is created; ``after_previous``: once the previous one has passed). A mode
  exists exactly while the template is attached.
- ``auto_archived`` — whether an instance list has archived itself, which it
  does at most once.

The series foreign key is ``ON DELETE RESTRICT``, as for
``tasks.recurrence_series_id``: detaching a template is a list change with
history, made by the series services before the series row goes. The template
foreign key is ``ON DELETE SET NULL``: a copy outlives its template, so an
instance list without one is valid.

Nothing here makes a journal's copy of a template unique: two merged journals
each keep theirs, and an instance list can be associated with another journal.
That a list's source is a template, and that both belong to its owner, need
other rows and so stay in the services.

Every existing list is ordinary. The two defaults are kept, so a writer that
does not know the columns still inserts an ordinary list.

The downgrade refuses while any list is not ordinary or records a template,
rather than turning a template into a working list.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0155"
down_revision: str | None = "0154"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "task_lists"
_TEMPLATE_FK = "fk_task_lists_copied_from_template_id"
_SERIES_FK = "fk_task_lists_attached_series_id"
_INDEXES = {
    "ix_task_lists_copied_from_template_id": "copied_from_template_id",
    "ix_task_lists_attached_series_id": "attached_series_id",
}
_CHECKS = {
    "ck_task_lists_kind": "kind IN ('ordinary', 'template', 'instance')",
    "ck_task_lists_template_not_a_copy": (
        "kind <> 'template' OR copied_from_template_id IS NULL"
    ),
    "ck_task_lists_template_not_associated": (
        "kind <> 'template' OR associated_journal_id IS NULL"
    ),
    "ck_task_lists_not_copied_from_self": "copied_from_template_id <> id",
    "ck_task_lists_series_only_on_template": (
        "attached_series_id IS NULL OR kind = 'template'"
    ),
    "ck_task_lists_regeneration_mode": (
        "regeneration_mode IN ('each_journal', 'after_previous')"
    ),
    "ck_task_lists_regeneration_matches_series": (
        "(attached_series_id IS NULL) = (regeneration_mode IS NULL)"
    ),
    "ck_task_lists_auto_archived_only_on_instance": (
        "NOT auto_archived OR kind = 'instance'"
    ),
}
_COLUMN_NAMES = (
    "kind",
    "copied_from_template_id",
    "attached_series_id",
    "regeneration_mode",
    "auto_archived",
)
# An attachment implies a template and the marker implies an instance, so the
# kind and the link cover every value revision 0154 cannot hold.
_UNREPRESENTABLE_ROWS = """
    SELECT count(*) FROM task_lists
    WHERE kind <> 'ordinary' OR copied_from_template_id IS NOT NULL
"""


def upgrade() -> None:
    """Add the columns, their foreign keys, indexes and CHECKs."""
    op.add_column(
        _TABLE,
        sa.Column(
            "kind",
            sa.String(length=20),
            server_default=sa.text("'ordinary'"),
            nullable=False,
        ),
    )
    op.add_column(
        _TABLE, sa.Column("copied_from_template_id", sa.Integer(), nullable=True)
    )
    op.add_column(
        _TABLE, sa.Column("attached_series_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        _TABLE, sa.Column("regeneration_mode", sa.String(length=20), nullable=True)
    )
    op.add_column(
        _TABLE,
        sa.Column(
            "auto_archived",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    op.create_foreign_key(
        _TEMPLATE_FK,
        _TABLE,
        _TABLE,
        ["copied_from_template_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        _SERIES_FK,
        _TABLE,
        "journal_series",
        ["attached_series_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    for name, column in _INDEXES.items():
        op.create_index(
            name,
            _TABLE,
            [column],
            postgresql_where=sa.text(f"{column} IS NOT NULL"),
        )
    for name, condition in _CHECKS.items():
        op.create_check_constraint(name, _TABLE, condition)


def downgrade() -> None:
    """Remove list kinds, refusing rather than discarding one."""
    unrepresentable = op.get_bind().execute(sa.text(_UNREPRESENTABLE_ROWS)).scalar()
    if unrepresentable:
        raise RuntimeError(
            f"0155 cannot be downgraded: {unrepresentable} task list(s) are a "
            "template, an instance or a copy of a template, which revision 0154 "
            "has no column for. Remove those lists or values first."
        )

    for name in _CHECKS:
        op.drop_constraint(name, _TABLE, type_="check")
    for name in _INDEXES:
        op.drop_index(name, table_name=_TABLE)
    op.drop_constraint(_SERIES_FK, _TABLE, type_="foreignkey")
    op.drop_constraint(_TEMPLATE_FK, _TABLE, type_="foreignkey")
    for name in reversed(_COLUMN_NAMES):
        op.drop_column(_TABLE, name)
