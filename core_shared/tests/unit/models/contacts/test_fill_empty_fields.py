"""``fill_empty_fields``: a merged-in record adds to a contact, never changes it."""

from typing import Any

import pytest

from core_shared.models.contacts.entities import (
    Contact,
    ContactMethod,
    ImportantDate,
    MethodType,
)
from core_shared.models.contacts.important_date_types import (
    DatePrecision,
    ImportantDateType,
)
from core_shared.models.contacts.sync_scope import (
    ContactSyncField,
    ContactSyncScope,
    fill_empty_fields,
)

SCOPE = ContactSyncScope(
    fields=frozenset(ContactSyncField),
    important_date_types=frozenset({ImportantDateType.BIRTHDAY}),
)


def _contact(first_name: str = "Kept", **fields: Any) -> Contact:
    return Contact(id=1, user_id="u", first_name=first_name, **fields)


def _email(value: str) -> ContactMethod:
    return ContactMethod(contact_id=1, method_type=MethodType.EMAIL, value=value)


def _date(date_type: ImportantDateType, day: int) -> ImportantDate:
    return ImportantDate(
        contact_id=1,
        date_type=date_type,
        precision=DatePrecision.DAY_MONTH,
        month=4,
        day=day,
    )


def test_an_empty_scalar_is_filled_and_a_held_one_kept() -> None:
    stored = _contact(company="Acme")
    incoming = _contact(company="Initech", job_title="Engineer")

    assert fill_empty_fields(incoming, stored, SCOPE) is True

    assert (incoming.company, incoming.job_title) == ("Acme", "Engineer")


def test_the_name_is_never_completed_from_another_record() -> None:
    """A name is one value: a surname for "Natalie S" would garble it."""
    stored = _contact("Natalie S")
    incoming = _contact("Natalie", last_name="S", middle_name="Q")

    assert fill_empty_fields(incoming, stored, SCOPE) is False

    assert (incoming.first_name, incoming.middle_name, incoming.last_name) == (
        "Natalie S",
        None,
        None,
    )


@pytest.mark.parametrize("starred", [True, False])
def test_the_favourite_flag_is_the_contacts_own(starred: bool) -> None:
    incoming = _contact(is_favourite=not starred)

    assert fill_empty_fields(incoming, _contact(is_favourite=starred), SCOPE) is False
    assert incoming.is_favourite is starred


def test_a_list_is_filled_only_when_the_contact_holds_none() -> None:
    added = _contact(methods=[_email("new@example.com")])
    assert fill_empty_fields(added, _contact(methods=[]), SCOPE) is True
    assert added.methods is not None

    left_alone = _contact(methods=[_email("new@example.com")])
    held = _contact(methods=[_email("own@example.com")])
    assert fill_empty_fields(left_alone, held, SCOPE) is False
    assert left_alone.methods is None


def test_an_empty_incoming_list_clears_nothing() -> None:
    incoming = _contact(methods=[], important_dates=[])
    stored = _contact(
        methods=[_email("own@example.com")],
        important_dates=[_date(ImportantDateType.BIRTHDAY, 1)],
    )

    assert fill_empty_fields(incoming, stored, SCOPE) is False
    assert (incoming.methods, incoming.important_dates) == (None, None)


def test_a_date_is_added_only_for_a_type_the_contact_lacks() -> None:
    first_met = _date(ImportantDateType.FIRST_MET, 3)
    birthday = _date(ImportantDateType.BIRTHDAY, 9)

    incoming = _contact(important_dates=[birthday])
    assert (
        fill_empty_fields(incoming, _contact(important_dates=[first_met]), SCOPE)
        is True
    )
    assert incoming.important_dates == [first_met, birthday]

    incoming = _contact(important_dates=[birthday])
    own_birthday = _contact(important_dates=[_date(ImportantDateType.BIRTHDAY, 1)])
    assert fill_empty_fields(incoming, own_birthday, SCOPE) is False
    assert incoming.important_dates is None


def test_a_field_outside_the_scope_is_not_filled() -> None:
    photo_only = ContactSyncScope(fields=frozenset({ContactSyncField.PHOTO_URL}))
    incoming = _contact(company="Initech", methods=[_email("new@example.com")])

    assert fill_empty_fields(incoming, _contact(), photo_only) is False
    assert (incoming.company, incoming.methods) == (None, None)
