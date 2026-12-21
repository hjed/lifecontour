"""Shared model for the external records a contact absorbed by merging."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from core_shared.models.base import Base


class ContactMergedAlias(Base):
    """An external record a contact merge absorbed, kept so no sync re-imports it.

    A row says "this record is ``contact_id``". It outlives the record's link
    row: a link can be deleted (by hand, or once Google confirms deleting a
    merged-away person) while the alias still routes the record to the
    contact that absorbed it.

    It is **recognition only**: nothing is ever pushed to an aliased record.
    Read and write it through ``core_shared.repositories.
    contact_merged_alias_repository.ContactMergedAliasRepository``.
    """

    __tablename__ = "contact_merged_aliases"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "integration_source",
            "external_id",
            name="uq_contact_merged_aliases_user_source_external",
        ),
        Index("ix_contact_merged_aliases_contact", "contact_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    contact_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    integration_source: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    merged_contact_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
