"""contact push intents remember every create

Revision ID: 0154
Revises: 0153
Create Date: 2026-12-22 00:00:00.000000

A finished create keeps its ``contact_push_intents`` row, marked ``closed_at``,
so a second record that create left behind is still recognised after the
contact's link is gone. Only one open intent per contact and source is allowed.

Each intent also stores what its create sent: the contact's version and the
entries as the service keys them. A create whose answer was lost is recorded
from those, not from the record as it is when it is found.

Deploy note: the Google worker reads these columns, so this migration must run
before the worker restarts.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0154"
down_revision: str | None = "0153"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Keep closed intents, one open per contact, with what each create sent."""
    op.add_column(
        "contact_push_intents",
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "contact_push_intents",
        sa.Column("pushed_version", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "contact_push_intents",
        sa.Column(
            "pushed_entries",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.drop_constraint("uq_contact_push_intents_contact_source", "contact_push_intents")
    op.create_index(
        "uq_contact_push_intents_open_contact_source",
        "contact_push_intents",
        ["contact_id", "integration_source"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )


def downgrade() -> None:
    """Forget closed intents and what each create sent."""
    op.execute("DELETE FROM contact_push_intents WHERE closed_at IS NOT NULL")
    op.drop_index(
        "uq_contact_push_intents_open_contact_source",
        table_name="contact_push_intents",
    )
    op.create_unique_constraint(
        "uq_contact_push_intents_contact_source",
        "contact_push_intents",
        ["contact_id", "integration_source"],
    )
    op.drop_column("contact_push_intents", "pushed_entries")
    op.drop_column("contact_push_intents", "pushed_version")
    op.drop_column("contact_push_intents", "closed_at")
