"""contact merged aliases and secondary contact links

Revision ID: 0151
Revises: 0150
Create Date: 2026-12-21 00:00:00.000000

A contact merge keeps every external record the absorbed contact was linked
to, so no sync can bring it back as a new contact:

- ``sync_metadata.merged_from_contact_id`` marks a link a merge moved onto a
  contact that already had a link from the same source. NULL is the
  contact's **primary** link, the one every push and per-contact read uses;
  a value is a **secondary** link, kept only so the record is still
  recognised. It names the merged-away contact, which no longer exists, so
  it is a plain value rather than a foreign key.
- ``contact_merged_aliases`` remembers every record a merge absorbed, even
  after its link row is gone, so an importer can still route it to the
  contact that absorbed it.

Deploy note: the Google and Immich workers read the new column, so this
migration must run before they restart.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0151"
down_revision: str | None = "0150"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add secondary contact links and the contact merged-alias table."""
    op.add_column(
        "sync_metadata",
        sa.Column("merged_from_contact_id", sa.Integer(), nullable=True),
    )
    op.create_table(
        "contact_merged_aliases",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("integration_source", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("merged_contact_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "user_id",
            "integration_source",
            "external_id",
            name="uq_contact_merged_aliases_user_source_external",
        ),
    )
    op.create_index(
        "ix_contact_merged_aliases_contact",
        "contact_merged_aliases",
        ["contact_id"],
    )


def downgrade() -> None:
    """Drop the contact merged-alias table and the secondary-link marker."""
    op.drop_index(
        "ix_contact_merged_aliases_contact", table_name="contact_merged_aliases"
    )
    op.drop_table("contact_merged_aliases")
    op.drop_column("sync_metadata", "merged_from_contact_id")
