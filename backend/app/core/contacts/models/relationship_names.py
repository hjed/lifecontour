"""The names a relationship gives the contacts at its two ends."""

from dataclasses import replace

from core_shared.models.contacts.entities import Contact, ContactRelationship


def relationship_end_name(first_name: str | None, last_name: str | None) -> str | None:
    return f"{first_name} {last_name or ''}".strip() if first_name else None


def with_contact_renamed(
    relationship: ContactRelationship, contact: Contact
) -> ContactRelationship:
    """The relationship, with whichever end is ``contact`` given its present name."""
    name = relationship_end_name(contact.first_name, contact.last_name)
    if relationship.from_contact_id == contact.id:
        return replace(relationship, from_contact_name=name)
    if relationship.to_contact_id == contact.id:
        return replace(relationship, to_contact_name=name)
    return relationship
