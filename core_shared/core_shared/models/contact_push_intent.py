"""Shared model for a contact's creation in an external service, while it runs."""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from core_shared.models.base import Base


class ContactPushIntent(Base):
    """A create sent, or about to be sent, whose outcome is not recorded yet.

    Committed before the external service is called and removed with the commit
    that saves the new record's link. A row left behind therefore means "this
    contact may already exist there", and stops a second create. A row whose
    contact has since been deleted keeps no ``contact_id``: nobody wants the
    record that create made.

    Read and write it through ``core_shared.repositories.
    contact_push_intent_repository.ContactPushIntentRepository``.
    """

    __tablename__ = "contact_push_intents"
    __table_args__ = (
        UniqueConstraint(
            "contact_id",
            "integration_source",
            name="uq_contact_push_intents_contact_source",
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
