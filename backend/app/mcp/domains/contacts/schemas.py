"""
Contact domain MCP schemas.

AI-friendly data formats for contact information that provide
structured, contextual data for AI analysis and decision making.
"""

import re
from datetime import date
from typing import Annotated, Any, Literal, NamedTuple

from core_shared.models.contacts.entities import MAX_TAGS_PER_CONTACT
from core_shared.models.contacts.important_date_types import (
    DatePrecision,
    ImportantDateType,
)
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

from app.mcp.domains.journals.schemas import ExternalLinkSchema
from app.shared.calendar_date import parse_iso_calendar_date

# Constants for field descriptions
_COMPANY_DESC = "Company or organization name"
_JOB_TITLE_DESC = "Job title or position"
_TAG_NAME_RULE = (
    "A name uses only the letters a-z, digits, '-', '_' and '&', with no spaces "
    "or accents (e.g. 'book-club'). 'Family/Cousins' means the tag Cousins under "
    "Family, and shows as 'Cousins' in replies. Missing tags are created"
)
_IMPORTANT_DATE_EXAMPLE = '{"date_type": "birthday", "date": "1990-03-05"}'


type ContactFieldKind = Literal["email", "phone", "address"]


class ContactFieldInfo(BaseModel):
    """One of a contact's emails, phones or addresses, addressable by id."""

    id: int = Field(
        description="Id of the value; pass it as field_id to set_contact_field_archived"
    )
    kind: ContactFieldKind = Field(description="email, phone or address")
    value: str = Field(
        description="The email or phone number, or the address's lines comma separated"
    )
    label: str | None = Field(default=None, description="e.g. 'work', 'home'")
    is_primary: bool = Field(description="Whether this is the primary of its kind")
    is_archived: bool = Field(
        description=(
            "No longer in use, but kept for matching and reference. Archived "
            "values are never primary and never synced to external providers"
        )
    )


class ImportantDateInfo(BaseModel):
    """
    AI-friendly representation of an important date.
    """

    date_type: str = Field(description="Type of date (e.g., birthday, custom)")
    precision: str = Field(description="Precision of the date (full, day_month, year)")
    year: int | None = Field(default=None, description="Year of the date")
    month: int | None = Field(default=None, description="Month (1-12)")
    day: int | None = Field(default=None, description="Day (1-31)")
    custom_type_name: str | None = Field(
        default=None, description="Name for custom date type"
    )

    @model_validator(mode="after")
    def validate_precision_components(self) -> ImportantDateInfo:
        """Validate that the given components match the precision requirements."""
        if self.precision == "full":
            if self.year is None or self.month is None or self.day is None:
                raise ValueError("Full precision requires year, month, and day")
        elif self.precision == "day_month":
            if self.month is None or self.day is None:
                raise ValueError("Day/Month precision requires month and day")
            if self.year is not None:
                raise ValueError("Day/Month precision requires year to be omitted")
        elif self.precision == "year":
            if self.year is None:
                raise ValueError("Year precision requires year")
            if self.month is not None or self.day is not None:
                raise ValueError("Year precision requires month and day to be omitted")
        else:
            raise ValueError(
                "Unsupported precision; expected one of: full, day_month, year"
            )

        # Relax custom_type_name requirement as domain model only requires custom_date_type_id
        # if self.date_type == "custom" and self.custom_type_name is None:
        #     raise ValueError("custom_type_name is required for custom date types")

        if self.month is not None and not (1 <= self.month <= 12):
            raise ValueError("Month must be between 1 and 12")
        if self.day is not None and not (1 <= self.day <= 31):
            raise ValueError("Day must be between 1 and 31")

        return self


class KnownDate(NamedTuple):
    """The parts of a date that are known; a real day, or a year alone."""

    year: int | None
    month: int | None
    day: int | None

    @property
    def precision(self) -> DatePrecision:
        if self.month is None:
            return DatePrecision.YEAR
        return DatePrecision.DAY_MONTH if self.year is None else DatePrecision.FULL


def _parse_important_date(value: str) -> KnownDate:
    if re.fullmatch(r"[0-9]{4}", value):
        return _known_date(int(value), None, None)
    if match := re.fullmatch(r"--([0-9]{2})-([0-9]{2})", value):
        return _known_date(None, int(match[1]), int(match[2]))
    try:
        day = parse_iso_calendar_date(value)
    except ValueError as error:
        raise ValueError(
            f"date {error}, or --MM-DD when the year is unknown, or YYYY when only "
            f"the year is known, e.g. {_IMPORTANT_DATE_EXAMPLE}"
        ) from error
    return KnownDate(day.year, day.month, day.day)


def _known_date(year: int | None, month: int | None, day: int | None) -> KnownDate:
    leap_year = 2000
    try:
        match (year, month, day):
            case (int(), None, None):
                date(year, 1, 1)
            case (_, int(), int()):
                date(leap_year if year is None else year, month, day)
            case _:
                raise ValueError(
                    "give a whole date, a month and day, or a year alone, "
                    f"e.g. {_IMPORTANT_DATE_EXAMPLE}"
                )
    except ValueError as error:
        raise ValueError(f"not a usable date: {error}") from error
    return KnownDate(year, month, day)


def _lower_if_text(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


class ImportantDateInput(BaseModel):
    """An important date to store, given as ``date`` or as separate parts."""

    date_type: Annotated[ImportantDateType, BeforeValidator(_lower_if_text)] = Field(
        description="Kind of date. 'custom' is not supported through MCP"
    )
    date: str | None = Field(
        default=None,
        description=(
            "The date as YYYY-MM-DD, --MM-DD when the year is unknown, or YYYY "
            "when only the year is known. Use this or year/month/day, not both"
        ),
    )
    year: int | None = Field(
        default=None, ge=1, le=9999, description="Year of the date"
    )
    month: int | None = Field(default=None, ge=1, le=12, description="Month")
    day: int | None = Field(default=None, ge=1, le=31, description="Day")
    precision: DatePrecision | None = Field(
        default=None,
        description="Optional: worked out from the date. If given, it must match",
    )
    custom_type_name: str | None = Field(
        default=None, description="Name for custom date type"
    )

    @model_validator(mode="before")
    @classmethod
    def _require_object(cls, value: Any) -> Any:
        if isinstance(value, dict | cls):
            return value
        raise ValueError(
            "an important date is an object that says what the date is, "
            f"e.g. {_IMPORTANT_DATE_EXAMPLE}"
        )

    @model_validator(mode="after")
    def _require_consistent_date(self) -> ImportantDateInput:
        known = self.known_date
        if self.precision not in (None, known.precision):
            raise ValueError(
                f"precision '{self.precision}' does not match the date given, "
                f"which is '{known.precision}'; leave precision out"
            )
        return self

    @property
    def known_date(self) -> KnownDate:
        """The date to store, whichever way it was given."""
        if self.date is None:
            return _known_date(self.year, self.month, self.day)
        if (self.year, self.month, self.day) != (None, None, None):
            raise ValueError("give either date or year/month/day, not both")
        return _parse_important_date(self.date)


class ContactResponse(BaseModel):
    """
    AI-friendly contact data format.

    Provides structured contact information optimized for AI consumption,
    including contextual summary information to help AI understand
    the relationship and importance of the contact.
    """

    id: str = Field(description="Unique identifier for the contact")

    name: str = Field(description="Full name of the contact")

    email: str | None = Field(
        default=None, description="Primary email address of the contact"
    )

    phone: str | None = Field(
        default=None, description="Primary phone number of the contact"
    )

    company: str | None = Field(default=None, description=_COMPANY_DESC)

    job_title: str | None = Field(default=None, description=_JOB_TITLE_DESC)

    photo_url: str | None = Field(
        default=None,
        description="URL to the contact's avatar photo proxy endpoint, if available",
    )

    tags: list[str] = Field(
        default_factory=list,
        description="List of tags associated with the contact (e.g., 'friend', 'work', 'family')",
    )

    relationships: list[str] = Field(
        default_factory=list,
        description=(
            "Relationships of the contact as '<role>: <other party>', where the role is "
            "what the other party is to this contact (e.g., 'Parent: Jane Doe' means "
            "Jane Doe is this contact's parent; 'Friend: the User')"
        ),
    )

    is_favourite: bool = Field(
        default=False,
        description="Whether the contact is marked as a favourite for quick access",
    )

    important_dates: list[ImportantDateInfo] = Field(
        default_factory=list,
        description="List of important dates like birthdays and anniversaries associated with the contact",
    )

    contact_fields: list[ContactFieldInfo] = Field(
        default_factory=list,
        description=(
            "Every email, phone and address of the contact with its id. Archived "
            "values are listed only when requested with include_archived"
        ),
    )

    summary: str = Field(
        description="AI-friendly summary of the contact including relationship context and key details"
    )

    interaction_summary: str | None = Field(
        default=None,
        description="AI-generated interaction summary text for this contact. "
        "Present when a summary has been generated or user has provided an override.",
    )

    follow_up_suggestions: list[str] = Field(
        default_factory=list,
        description="AI-generated follow-up action suggestions for this contact",
    )

    external_links: list[ExternalLinkSchema] = Field(
        default_factory=list,
        description="Links to records in external systems (e.g., Google Contacts)",
    )

    version: str | None = Field(
        default=None,
        description=(
            "Opaque version token for this contact. Pass it back as "
            "expected_version on update_contact to have the write refused if "
            "somebody else changed the contact in the meantime."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "contact-123",
                "name": "John Doe",
                "email": "john@example.com",
                "phone": "+1234567890",
                "company": "TechCorp",
                "job_title": "Software Engineer",
                "tags": ["friend", "work"],
                "is_favourite": True,
                "important_dates": [
                    {
                        "date_type": "birthday",
                        "precision": "full",
                        "year": 1990,
                        "month": 5,
                        "day": 15,
                        "custom_type_name": None,
                    }
                ],
                "summary": "John is a software engineer and close friend who works at TechCorp. We collaborate on side projects and meet regularly for coffee.",
                "interaction_summary": "John is a close friend who works at TechCorp. We meet regularly for coffee and collaborate on side projects.",
                "follow_up_suggestions": [
                    "Schedule next coffee catch-up",
                    "Follow up on side project progress",
                ],
                "external_links": [
                    {
                        "source": "google_contacts",
                        "url": "https://contacts.google.com/person/c1234567890",
                        "external_id": "people/c1234567890",
                    }
                ],
            }
        }
    )


class ContactSearchResult(BaseModel):
    """
    AI-friendly contact search result format.

    Provides search results optimized for AI consumption with highlighting
    and relevance information.
    """

    id: str = Field(description="Unique identifier for the contact")

    name: str = Field(description="Full name of the contact")

    email: str | None = Field(
        default=None, description="Primary email address of the contact"
    )

    phone: str | None = Field(
        default=None, description="Primary phone number of the contact"
    )

    company: str | None = Field(default=None, description=_COMPANY_DESC)

    job_title: str | None = Field(default=None, description=_JOB_TITLE_DESC)

    tags: list[str] = Field(
        default_factory=list,
        description="List of tags associated with the contact",
    )

    relationships: list[str] = Field(
        default_factory=list,
        description="List of relationships associated with the contact",
    )

    highlighted: dict[str, Any] | None = Field(
        default=None, description="Highlighted fields from search with <mark> tags"
    )

    summary: str = Field(
        description="AI-friendly summary of the contact with search context"
    )


class ContactSearchResponse(BaseModel):
    """
    AI-friendly contact search response format.

    Provides search results with metadata optimized for AI analysis.
    """

    results: list[ContactSearchResult] = Field(
        description="List of contact search results"
    )

    query: str = Field(description="Original search query")

    total_hits: int = Field(description="Total number of matching contacts")

    processing_time_ms: int = Field(
        description="Search processing time in milliseconds"
    )

    available_tags: list[str] = Field(
        default_factory=list, description="Available tags for filtering"
    )

    summary: str = Field(
        description="AI-friendly summary of search results and context"
    )


class ContactCreateRequest(BaseModel):
    """
    AI-friendly contact creation request format.

    Simplified format for creating contacts through MCP tools.
    """

    first_name: str = Field(description="Contact first name")

    last_name: str | None = Field(default=None, description="Contact last name")

    middle_name: str | None = Field(default=None, description="Contact middle name")

    nick_name: str | None = Field(default=None, description="Contact nickname")

    company: str | None = Field(default=None, description=_COMPANY_DESC)

    job_title: str | None = Field(default=None, description=_JOB_TITLE_DESC)

    email: str | None = Field(default=None, description="Primary email address")

    phone: str | None = Field(default=None, description="Primary phone number")

    tags: list[str] = Field(
        default_factory=list,
        max_length=MAX_TAGS_PER_CONTACT,
        description=f"Tags to assign to the contact. {_TAG_NAME_RULE}",
    )

    notes: str | None = Field(
        default=None, description="Initial notes about the contact"
    )

    important_dates: list[ImportantDateInput] | None = Field(
        default=None,
        description="List of important dates to associate with the contact",
    )


class ContactUpdateRequest(BaseModel):
    """
    AI-friendly contact update request format.

    Simplified format for updating contacts through MCP tools.
    """

    contact_id: int = Field(description="ID of the contact to update")

    first_name: str | None = Field(default=None, description="Updated first name")

    last_name: str | None = Field(default=None, description="Updated last name")

    middle_name: str | None = Field(default=None, description="Updated middle name")

    nick_name: str | None = Field(default=None, description="Updated nickname")

    company: str | None = Field(
        default=None, description=f"Updated {_COMPANY_DESC.lower()}"
    )

    job_title: str | None = Field(
        default=None, description=f"Updated {_JOB_TITLE_DESC.lower()}"
    )

    email: str | None = Field(
        default=None,
        description=(
            "The contact's primary email. Edits the stored primary email in "
            "place (or adds one); the contact's phone and other emails are "
            "left as they are."
        ),
    )

    phone: str | None = Field(
        default=None,
        description=(
            "The contact's primary phone. Edits the stored primary phone in "
            "place (or adds one); the contact's email and other phones are "
            "left as they are."
        ),
    )

    tags: list[str] | None = Field(
        default=None,
        max_length=MAX_TAGS_PER_CONTACT,
        description=(
            "The contact's complete list of tags: a tag left out is removed from "
            "the contact, so to add one, send the current tags with it. "
            f"{_TAG_NAME_RULE}. Omit to leave the tags untouched."
        ),
    )

    notes: str | None = Field(
        default=None,
        description=(
            "A note to add beside the contact's existing notes. Existing notes "
            "are never removed or changed."
        ),
    )

    important_dates: list[ImportantDateInput] | None = Field(
        default=None,
        description=(
            "The contact's complete list of important dates. A date of the same "
            "type as a stored one edits that date in place, so its history "
            "shows what changed; a stored date left out of the list is removed. "
            "Omit to leave the dates untouched."
        ),
    )

    expected_version: str | None = Field(
        default=None,
        description=(
            "Optional: the version string returned by get_contact. When given, "
            "the update is refused if the contact has changed since then, and "
            "nothing is written — re-read the contact, re-apply the change and "
            "retry with the version from the refusal. Omit to overwrite "
            "whatever is there."
        ),
    )


class ContactListResponse(BaseModel):
    """
    AI-friendly contact list response format.

    Provides paginated contact lists optimized for AI consumption.
    """

    contacts: list[ContactResponse] = Field(description="List of contacts")

    total_count: int = Field(description="Total number of contacts")

    page: int = Field(description="Current page number")

    limit: int = Field(description="Number of contacts per page")

    summary: str = Field(
        description="AI-friendly summary of the contact list and context"
    )


class GlobalSearchResponse(BaseModel):
    """
    AI-friendly global search response format.

    Provides unified search results across all entity types optimized for AI analysis.
    """

    results: list[ContactSearchResult] = Field(
        description="List of search results across all entity types"
    )

    query: str = Field(description="Original search query")

    total_hits: int = Field(description="Total number of matching results")

    processing_time_ms: int = Field(
        description="Search processing time in milliseconds"
    )

    searched_entity_types: list[str] = Field(
        description="Entity types that were searched"
    )

    available_entity_types: list[str] = Field(
        description="All available entity types in the system"
    )

    summary: str = Field(
        description="AI-friendly summary of global search results and context"
    )


class ContactRelationshipSchema(BaseModel):
    """
    AI-friendly representation of a contact relationship.

    Reflects the relationship from the perspective of the main contact being queried.
    The relationship can target either another contact or the user.
    """

    id: int = Field(description="Unique identifier for the relationship")
    other_contact_id: int | None = Field(
        default=None,
        description="ID of the other contact (None when the target is the user)",
    )
    other_contact_name: str = Field(
        description="Full name of the other contact or 'You' for user-targeted relationships"
    )
    relationship_type: str = Field(
        description=(
            "What the other party is to this contact (e.g., 'parent' means the "
            "other contact is this contact's parent)"
        )
    )
    to_user: bool = Field(
        default=False,
        description="Whether this relationship targets the user",
    )
    summary: str = Field(description="AI-friendly summary of this relationship")


class ContactRelationshipListResponse(BaseModel):
    """
    Response containing a list of relationships a contact has.
    """

    relationships: list[ContactRelationshipSchema] = Field(
        description="List of relationships for the contact"
    )
    total_count: int = Field(description="Total number of relationships")
    summary: str = Field(
        description="AI-friendly summary of the contact's relationships"
    )


class AddContactRelationshipRequest(BaseModel):
    """Request format for adding a contact relationship via MCP."""

    contact_id: int = Field(description="ID of the main contact")
    target_contact_id: int = Field(description="ID of the other contact")
    relationship_type: str = Field(
        description=(
            "What the target contact is to the main contact (e.g., 'parent' "
            "means the target contact is the main contact's parent)"
        )
    )


class UpdateContactRelationshipRequest(BaseModel):
    """Request format for updating an existing contact relationship via MCP."""

    contact_id: int = Field(description="ID of the main contact")
    relationship_id: int = Field(description="ID of the relationship to update")
    relationship_type: str = Field(
        description=(
            "New type: what the other party is to the main contact (e.g., "
            "'parent' means the other party is the main contact's parent)"
        )
    )


class ContactActionResponse(BaseModel):
    """Generic response format for successful non-query actions."""

    status: str = Field(description="Action resolution status (e.g., 'success').")
    message: str = Field(description="Description of the completed action.")


class UpcomingImportantDateResponse(BaseModel):
    """One important date coming up, in the form an agent reports it."""

    contact_id: int = Field(description="The contact whose date this is")
    contact_name: str = Field(
        description="The name to call them by — their nickname where they have one"
    )
    date_type: str = Field(
        description=(
            "What kind of date it is: birthday, marriage_anniversary, "
            "work_anniversary, first_met, or custom."
        )
    )
    custom_date_type_name: str | None = Field(
        default=None,
        description=(
            "What the user named this kind of date. Present only when date_type "
            "is custom, and the thing to say out loud in that case — 'custom' "
            "means nothing to the person who named it."
        ),
    )
    occurs_on: date = Field(
        description=(
            "The day it falls on this time round, in the user's timezone. "
            "Already resolved into the window: this is a real day in it, not "
            "the year the date was first recorded."
        )
    )
    days_away: int = Field(
        description=(
            "How many days from today, where 0 means today and 1 tomorrow. Use "
            "this rather than subtracting dates yourself, which needs the "
            "user's timezone to be right."
        )
    )
    years: int | None = Field(
        default=None,
        description=(
            "How many years this makes — an age for a birthday, a count for an "
            "anniversary. **Null when there is no answer**, because the date was "
            "recorded without a year or with one after the occurrence. Say the "
            "bare type in that case; do not work a number out from anything else."
        ),
    )
    observed_for_leap_day: bool = Field(
        description=(
            "True only for a 29 February date in a year that has no 29th, which "
            "is observed on the 28th. When it is true, occurs_on is a stand-in "
            "rather than the day the user wrote down."
        )
    )


class UpcomingImportantDatesWindow(BaseModel):
    """The span the answer covers, in the user's timezone."""

    start_date: date = Field(description="Today for the user — the window includes it")
    end_date: date = Field(description="The last day, which is also included")
    days_ahead: int = Field(description="How far ahead this answer looked")


class UpcomingImportantDatesResponse(BaseModel):
    """The important contact dates coming up, ready to be read out."""

    window: UpcomingImportantDatesWindow = Field(
        description="The span these dates fall in, present even when there are none"
    )
    total_count: int = Field(
        description="How many dates fall in the window — the whole of it is here"
    )
    dates: list[UpcomingImportantDateResponse] = Field(
        default_factory=list,
        description=(
            "The dates, soonest first and, within a day, the contact who matters "
            "most to the user first. An empty list is an ordinary answer."
        ),
    )
    summary: str = Field(
        description="A one-line summary of the window and what is in it"
    )
