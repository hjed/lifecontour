"""Shared model for a contact's creation in an external service, while it runs."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core_shared.models.base import Base


class ContactPushIntent(Base):
    """A create sent, or about to be sent, to an external service.

    Committed before the service is called and closed with the commit that
    saves the new record's link. An open row therefore means "this contact may
    already exist there", and stops a second create. A closed row stays, so a
    second record the create left behind is still known as ours. A row whose
    contact has since been deleted keeps no ``contact_id``: nobody wants the
    records that create made. ``pushed_version`` and ``pushed_entries`` are
    what the create sent, for a create whose answer was lost.

    Read and write it through ``core_shared.repositories.
    contact_push_intent_repository.ContactPushIntentRepository``.
    """

    __tablename__ = "contact_push_intents"
    __table_args__ = (
        Index(
            "uq_contact_push_intents_open_contact_source",
            "contact_id",
            "integration_source",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    integration_source: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pushed_version: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pushed_entries: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
