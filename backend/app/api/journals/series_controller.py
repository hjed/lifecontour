"""Journal series API endpoints.

A series groups related journal entries — auto-created from recurring Google
Calendar events during sync, or created manually (e.g. a series of medical
appointments). Registered before the main journals router so the literal
``/journals/series`` paths win over ``/journals/{journal_id}``.
"""

from core_shared.models.history import Provenance
from core_shared.models.journals import (
    JournalValidationError,
)
from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.common.schemas import JsonApiLinks, get_request_base_url
from app.api.journals.schemas import (
    JournalSeriesCreateRequest,
    JournalSeriesListItemAttributes,
    JournalSeriesListItemResource,
    JournalSeriesListResponse,
    JournalSeriesMergePlanAttributes,
    JournalSeriesMergePlanResource,
    JournalSeriesMergePlanResponse,
    JournalSeriesMergePreviewRequest,
    JournalSeriesMergeRequest,
    JournalSeriesRelationshipRequest,
    JournalSeriesResource,
    JournalSeriesResponse,
    JournalSeriesUpdateRequest,
    SeriesMergeDay,
    SeriesMergeJournalSummary,
)
from app.core.journal.models.journal_series import JournalSeries, ListedSeries
from app.core.journal.models.repositories import JournalRepository
from app.core.journal.models.series_merge import SeriesMergePair, SeriesMergePolicies
from app.core.journal.services.journal_series_merge_service import (
    JournalSeriesMergeService,
    SeriesMergeReport,
)
from app.core.journal.services.journal_series_service import (
    JournalSeriesService,
    parse_series_id,
)
from app.infrastructure.auth.models import SessionUser

series_router = APIRouter(tags=["journals"])


def _to_resource(
    series: JournalSeries,
    base_url: str,
    member_journals: list[dict[str, object]] | None = None,
) -> JournalSeriesResource:
    attributes: dict[str, object] = {
        "name": series.name,
        "description": series.description,
        "calendar_id": str(series.calendar_id) if series.calendar_id else None,
        "recurring_event_id": series.recurring_event_id,
        "auto_created": series.auto_created,
    }
    if member_journals is not None:
        attributes["member_journals"] = member_journals
    return JournalSeriesResource(
        type="journal-series",
        id=str(series.id) if series.id else "",
        attributes=attributes,
        links=JsonApiLinks(self=f"{base_url}/api/journals/series/{series.id}")
        if series.id
        else None,
    )


def _to_list_item(listed: ListedSeries, base_url: str) -> JournalSeriesListItemResource:
    resource = _to_resource(listed.series, base_url)
    return JournalSeriesListItemResource(
        id=resource.id,
        attributes=JournalSeriesListItemAttributes(
            **resource.attributes, is_active=listed.is_active
        ),
        links=resource.links,
    )


def _merge_plan_response(report: SeriesMergeReport) -> JournalSeriesMergePlanResponse:
    destination_id = str(report.destination_series.id)
    return JournalSeriesMergePlanResponse(
        data=JournalSeriesMergePlanResource(
            id=destination_id,
            attributes=JournalSeriesMergePlanAttributes(
                source_series_id=str(report.source_series.id),
                destination_series_id=destination_id,
                days=[
                    SeriesMergeDay(
                        date=day.date,
                        kind=day.kind,
                        source_journal_ids=list(day.source_journal_ids),
                        destination_journal_ids=list(day.destination_journal_ids),
                        differing_fields=list(day.differing_fields),
                        skip_reason=day.skip_reason,
                    )
                    for day in report.days
                ],
                journals={
                    str(journal_id): SeriesMergeJournalSummary(
                        id=journal_id,
                        title=member.journal.title,
                        event_date_range_start=member.journal.event_date_range.start,
                        location=(
                            member.calendar_info.location
                            if member.calendar_info
                            else None
                        ),
                    )
                    for journal_id, member in report.members.items()
                },
            ),
        )
    )


@series_router.get("/journals/series")
@inject
async def list_journal_series(
    request: Request,
    series_service: FromDishka[JournalSeriesService],
    user: FromDishka[SessionUser],
) -> JournalSeriesListResponse:
    """List all journal series for the current user, ordered by name.

    Each says whether it is active: it has a journal today or later, in the
    user's timezone, that is not a cancelled event.
    """
    base_url = get_request_base_url(request)
    all_series = await series_service.list_series(user.id)
    return JournalSeriesListResponse(
        data=[_to_list_item(listed, base_url) for listed in all_series]
    )


@series_router.post("/journals/series", status_code=status.HTTP_201_CREATED)
@inject
async def create_journal_series(
    request: Request,
    series_request: JournalSeriesCreateRequest,
    series_service: FromDishka[JournalSeriesService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> JournalSeriesResponse:
    """Create a manual journal series."""
    base_url = get_request_base_url(request)
    attributes = series_request.data.attributes
    try:
        series = JournalSeries(
            name=attributes.name,
            user_id=user.id,
            description=attributes.description,
        )
    except ValueError as e:
        raise JournalValidationError("name", str(e)) from e

    created = await series_service.create_series(series, connection)
    return JournalSeriesResponse(data=_to_resource(created, base_url))


@series_router.get("/journals/series/{series_id}")
@inject
async def get_journal_series(
    series_id: str,
    request: Request,
    series_service: FromDishka[JournalSeriesService],
    journal_repo: FromDishka[JournalRepository],
    user: FromDishka[SessionUser],
) -> JournalSeriesResponse:
    """Get a series with its member journal summaries."""
    base_url = get_request_base_url(request)
    parsed_id = parse_series_id(series_id)
    series = await series_service.get_series(parsed_id, user.id)

    member_ids = await series_service.get_member_journal_ids(parsed_id, user.id)
    members = await journal_repo.find_by_ids_for_user(user.id, member_ids)
    members_by_id = {j.id: j for j in members if j.id is not None}
    member_journals: list[dict[str, object]] = [
        {
            "id": journal_id,
            "title": members_by_id[journal_id].title,
            "event_date_range_start": (
                members_by_id[journal_id].event_date_range.start.isoformat()
                if members_by_id[journal_id].event_date_range
                else None
            ),
        }
        for journal_id in member_ids
        if journal_id in members_by_id
    ]

    return JournalSeriesResponse(
        data=_to_resource(series, base_url, member_journals=member_journals)
    )


@series_router.patch("/journals/series/{series_id}")
@inject
async def update_journal_series(
    series_id: str,
    request: Request,
    series_request: JournalSeriesUpdateRequest,
    series_service: FromDishka[JournalSeriesService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> JournalSeriesResponse:
    """Rename or re-describe a series."""
    if series_request.data.id != series_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="URL ID does not match request body ID",
        )

    base_url = get_request_base_url(request)
    attributes = series_request.data.attributes
    updated = await series_service.update_series(
        series_id=parse_series_id(series_id),
        user_id=user.id,
        name=attributes.name,
        description=attributes.description,
        transaction=connection,
    )
    return JournalSeriesResponse(data=_to_resource(updated, base_url))


@series_router.delete(
    "/journals/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT
)
@inject
async def delete_journal_series(
    series_id: str,
    series_service: FromDishka[JournalSeriesService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """Delete a series. Member journals are untouched.

    Tasks that recur in the series stay on their journals and stop recurring.
    """
    await series_service.delete_series(
        parse_series_id(series_id),
        user.id,
        connection,
        source=Provenance.UI,
        changed_by="ui",
    )


@series_router.post(
    "/journals/{journal_id}/relationships/series",
    status_code=status.HTTP_204_NO_CONTENT,
)
@inject
async def add_journal_to_series(
    journal_id: int,
    relationship_request: JournalSeriesRelationshipRequest,
    series_service: FromDishka[JournalSeriesService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """Add a journal to a series (idempotent).

    A recurring task whose event was cancelled with no later one to move to may
    get its next copy in this journal.
    """
    await series_service.add_journal_to_series(
        series_id=parse_series_id(relationship_request.data.id),
        journal_id=journal_id,
        user_id=user.id,
        transaction=connection,
        source=Provenance.UI,
        changed_by="ui",
    )


@series_router.delete(
    "/journals/{journal_id}/relationships/series/{series_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
@inject
async def remove_journal_from_series(
    journal_id: int,
    series_id: str,
    series_service: FromDishka[JournalSeriesService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> None:
    """Remove a journal from a series (idempotent)."""
    await series_service.remove_journal_from_series(
        series_id=parse_series_id(series_id),
        journal_id=journal_id,
        user_id=user.id,
        transaction=connection,
    )


@series_router.post("/journals/series/{series_id}/merge/preview")
@inject
async def preview_journal_series_merge(
    series_id: str,
    merge_request: JournalSeriesMergePreviewRequest,
    merge_service: FromDishka[JournalSeriesMergeService],
    user: FromDishka[SessionUser],
) -> JournalSeriesMergePlanResponse:
    """Preview merging another series into this one. Writes nothing.

    Every day either series has a member on is reported: a day with exactly one
    journal per side is a merge candidate unless a skip-if-different policy
    stops it.
    """
    attributes = merge_request.data.attributes
    report = await merge_service.preview_merge(
        destination_series_id=parse_series_id(series_id),
        source_series_id=parse_series_id(attributes.source_series_id),
        user_id=user.id,
        policies=SeriesMergePolicies(**dict(attributes.policies)),
    )
    return _merge_plan_response(report)


@series_router.post("/journals/series/{series_id}/merge")
@inject
async def merge_journal_series(
    series_id: str,
    merge_request: JournalSeriesMergeRequest,
    merge_service: FromDishka[JournalSeriesMergeService],
    connection: FromDishka[AsyncConnection],
    user: FromDishka[SessionUser],
) -> JournalSeriesMergePlanResponse:
    """Merge another series into this one, deleting it.

    Every member of the source series joins this series, and each confirmed
    same-day pair is merged into this series' journal. Tasks that recur in the
    source series recur in this one instead, except open ones it already has an
    identical copy of, which are deleted. Returns each day's
    outcome; 409 if a confirmed pair is no longer a merge candidate.
    """
    attributes = merge_request.data.attributes
    report = await merge_service.merge_series(
        destination_series_id=parse_series_id(series_id),
        source_series_id=parse_series_id(attributes.source_series_id),
        user_id=user.id,
        policies=SeriesMergePolicies(**dict(attributes.policies)),
        pairs=[
            SeriesMergePair(p.source_journal_id, p.destination_journal_id)
            for p in attributes.pairs
        ],
        transaction=connection,
        # A person merged these series in the browser; the journal and task
        # events the pair merges publish record it as theirs.
        source=Provenance.UI,
        changed_by="ui",
    )
    return _merge_plan_response(report)
