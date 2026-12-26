"""contact push intents

Revision ID: 0153
Revises: 0152
Create Date: 2026-12-21 00:00:00.000000

``contact_push_intents`` records that a contact is being created in an
external service, before the service is called. A create interrupted before its
link was saved leaves the row behind, and the row stops a second create. The row
outlives its contact, so the record of a contact deleted meanwhile is still known.

Deploy note: the Google worker writes this table before it creates a person,
so this migration must run before the worker restarts.
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0153"
down_revision: str | None = "0152"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add the contact push-intent table."""
    op.create_table(
        "contact_push_intents",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=True),
        sa.Column("integration_source", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "contact_id",
            "integration_source",
            name="uq_contact_push_intents_contact_source",
        ),
    )


def downgrade() -> None:
    """Drop the contact push-intent table."""
    op.drop_table("contact_push_intents")
