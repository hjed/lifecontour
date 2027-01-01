"""Unit tests for the daily summary's event-driven invalidation.

The service under test answers one question — *which days does this event make
stale* — and answers it by marking rows ``PENDING``. It never generates: the
laziness ITER18-005 Phase 7 asks for is a property of this class having no
generator to call, and the tests that matter most here are the ones asserting
nothing happened.

The four defects ITER18-004 Phase 4f recorded against the handler this replaces
each have a test below, named for what they are:

1. a journal moved off a day never invalidated the day it left;
2. deleting a journal invalidated nothing at all;
3. adding or removing a contact on a journal invalidated nothing;
4. journal **tags** were expected to matter and, checked here, do not — the
   summary's agenda entries carry no tags and the prompt renders none, so the
   negative is asserted rather than left as an assumption.
"""

import datetime
import inspect
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from core_shared.models.journals import EventDateRange, Journal
from core_shared.models.tasks import Task, TaskList, TaskStatus

from app.core.journal.services import daily_summary_invalidation_service
from app.core.journal.services.daily_summary_invalidation_service import (
    HANDLED_EVENT_TYPES,
    DailySummaryInvalidationService,
)
from tests.unit.journal.upcoming_date_doubles import stored_date

USER_ID = "user-123"
JOURNAL_ID = 42

SYDNEY = ZoneInfo("Australia/Sydney")
UTC_ZONE = ZoneInfo("UTC")

#: 22:00 UTC on the 27th is 08:00 on the **28th** in Sydney, so the two zones
#: disagree about what day it is — which is the only instant at which "the day
#: is the user's" can be asserted rather than asserted-by-coincidence.
NOW = datetime.datetime(2026, 4, 27, 22, 0, tzinfo=datetime.UTC)
TODAY = datetime.date(2026, 4, 27)
SYDNEY_TODAY = datetime.date(2026, 4, 28)


def _instant(day: int, hour: int = 9) -> datetime.datetime:
    return datetime.datetime(2026, 4, day, hour, 0, tzinfo=datetime.UTC)


def _journal(
    *,
    start: datetime.datetime | None = None,
    end: datetime.datetime | None = None,
    user_id: str = USER_ID,
) -> Journal:
    return Journal(
        id=JOURNAL_ID,
        user_id=user_id,
        title="A day out",
        content="",
        event_date_range=EventDateRange(
            start=start or _instant(27, 9),
            end=end or _instant(27, 10),
        ),
    )


def _range_string(first: datetime.datetime, last: datetime.datetime) -> str:
    """The wire form ``JournalUpdated`` and ``JournalDeleted`` carry."""
    return f"{first.isoformat()}/{last.isoformat()}"


@pytest.fixture
def journal_repo() -> AsyncMock:
    repo = AsyncMock()
    repo.find_by_id.return_value = _journal()
    return repo


@pytest.fixture
def date_resolver() -> AsyncMock:
    resolver = AsyncMock()
    resolver.timezone_for.return_value = UTC_ZONE
    return resolver


@pytest.fixture
def task_repo() -> AsyncMock:
    repo = AsyncMock()
    repo.find_by_id.return_value = Task(
        id=5,
        user_id=USER_ID,
        text="book the venue",
        creating_journal_id=JOURNAL_ID,
        due_journal_id=JOURNAL_ID,
    )
    repo.count_not_done_tasks_by_due_journal.return_value = {}
    repo.find_tasks_for_journal.return_value = []
    return repo


def _task_list(list_id: int = 9, **fields: Any) -> TaskList:
    return TaskList(id=list_id, user_id=USER_ID, name="Packing", position=0, **fields)


@pytest.fixture
def task_list_repo() -> AsyncMock:
    """Every list exists and belongs to no journal, unless a test says otherwise."""
    repo = AsyncMock()
    repo.find_by_ids.side_effect = lambda list_ids, _user_id: {
        list_id: _task_list(list_id) for list_id in list_ids
    }
    repo.find_associated_with_journal.return_value = []
    return repo


@pytest.fixture
def contact_repo() -> AsyncMock:
    repo = AsyncMock()
    # Two days ahead of ``TODAY``, so it is inside the week for both zones.
    repo.get_important_dates.return_value = [stored_date(1, month=4, day=29)]
    return repo


@pytest.fixture
def summary_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """One instant for the whole suite, so "today" is a fact rather than a race."""
    monkeypatch.setattr(daily_summary_invalidation_service, "_utc_now", lambda: NOW)


@pytest.fixture
def service(
    journal_repo: AsyncMock,
    date_resolver: AsyncMock,
    summary_repo: AsyncMock,
    task_repo: AsyncMock,
    task_list_repo: AsyncMock,
    contact_repo: AsyncMock,
) -> DailySummaryInvalidationService:
    return DailySummaryInvalidationService(
        journal_repo=journal_repo,
        date_resolver=date_resolver,
        summary_repo=summary_repo,
        task_repo=task_repo,
        task_list_repo=task_list_repo,
        contact_repo=contact_repo,
    )


def _invalidated(
    summary_repo: AsyncMock,
) -> set[tuple[str, datetime.date, datetime.date]]:
    """Every span this event asked to be marked stale."""
    return {
        (call.args[0], call.args[1], call.args[2])
        for call in summary_repo.invalidate_for_range.call_args_list
    }


class TestAJournalChangeReachesTodaysBriefing:
    """Today's briefing names the journal each task is due in.

    So renaming, cancelling or moving a journal that holds a task on it makes
    today stale as well as the journal's own days.
    """

    @pytest.mark.asyncio
    async def test_renaming_a_journal_with_a_task_due_this_week_marks_today(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(30), end=_instant(30, 10)
        )
        task_repo.count_not_done_tasks_by_due_journal.return_value = {JOURNAL_ID: 1}

        await service.invalidate_for_event(
            "JournalUpdated",
            {"journal_id": JOURNAL_ID, "changed_fields": {"title": ["Old", "New"]}},
        )

        task_repo.count_not_done_tasks_by_due_journal.assert_awaited_once_with(
            [JOURNAL_ID], USER_ID
        )
        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 30), datetime.date(2026, 4, 30)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_renaming_an_ended_journal_a_task_is_overdue_in_marks_today(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(24), end=_instant(24, 10)
        )
        task_repo.count_not_done_tasks_by_due_journal.return_value = {JOURNAL_ID: 2}

        await service.invalidate_for_event("JournalUpdated", {"journal_id": JOURNAL_ID})

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_a_journal_with_no_open_tasks_leaves_today_alone(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(30), end=_instant(30, 10)
        )

        await service.invalidate_for_event("JournalUpdated", {"journal_id": JOURNAL_ID})

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 30), datetime.date(2026, 4, 30))
        }

    @pytest.mark.asyncio
    async def test_a_journal_out_of_reach_is_not_asked_for_its_task_count(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        task_repo: AsyncMock,
    ) -> None:
        """Beyond the week: no task due in it has a dated line on the briefing."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27) + datetime.timedelta(days=9),
            end=_instant(27, 10) + datetime.timedelta(days=9),
        )

        await service.invalidate_for_event("JournalUpdated", {"journal_id": JOURNAL_ID})

        task_repo.count_not_done_tasks_by_due_journal.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_journal_moved_out_of_the_week_marks_today(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Its tasks leave the briefing; the span it left is what reached it."""
        moved_to = _instant(27) + datetime.timedelta(days=20)
        journal_repo.find_by_id.return_value = _journal(
            start=moved_to, end=moved_to + datetime.timedelta(hours=1)
        )
        task_repo.count_not_done_tasks_by_due_journal.return_value = {JOURNAL_ID: 1}

        await service.invalidate_for_event(
            "JournalUpdated",
            {
                "journal_id": JOURNAL_ID,
                "changed_fields": {
                    "event_date_range": [
                        _range_string(_instant(29), _instant(29, 10)),
                        _range_string(moved_to, moved_to + datetime.timedelta(hours=1)),
                    ]
                },
            },
        )

        assert (USER_ID, TODAY, TODAY) in _invalidated(summary_repo)


class TestAListTaskLosingItsDueJournalToADelete:
    """A deleted journal takes a list task's due anchor; the task goes undated.

    The journal's own days come from ``JournalDeleted``. The task's line on
    today's briefing is the other half, and the row that would place it is gone,
    so today is marked — as for a deleted task.
    """

    @pytest.mark.asyncio
    async def test_losing_the_due_journal_marks_today(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        await service.invalidate_for_event(
            "TaskJournalLinksRemoved",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "journal_id": JOURNAL_ID,
                "changed_fields": {"due_journal_id": [JOURNAL_ID, None]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_losing_only_a_mention_marks_nothing(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        """Creating and intermediate journals are never rendered on a briefing."""
        await service.invalidate_for_event(
            "TaskJournalLinksRemoved",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "journal_id": JOURNAL_ID,
                "changed_fields": {"creating_journal_id": [JOURNAL_ID, None]},
            },
        )

        summary_repo.invalidate_for_range.assert_not_awaited()

    def test_the_consumer_subscribes_to_it(self) -> None:
        assert "TaskJournalLinksRemoved" in HANDLED_EVENT_TYPES


class TestAJournalChangeInvalidatesItsWholeSpan:
    """A journal is part of every day it overlaps, so a change makes them stale."""

    @pytest.mark.asyncio
    async def test_a_single_day_journal_invalidates_its_day(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        await service.invalidate_for_event("JournalCreated", {"journal_id": JOURNAL_ID})

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }

    @pytest.mark.asyncio
    async def test_a_multi_day_journal_invalidates_every_day_in_one_statement(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(24, 18), end=_instant(26, 8)
        )

        await service.invalidate_for_event("JournalUpdated", {"journal_id": JOURNAL_ID})

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 26))
        }
        assert summary_repo.invalidate_for_range.await_count == 1

    @pytest.mark.asyncio
    async def test_the_span_is_read_in_the_users_zone(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        date_resolver: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """22:00 UTC on the 26th is the 27th in Sydney — the day it belongs to.

        The handler this replaces read ``.date()`` off the stored instant, so it
        invalidated the 26th and left the day the user can actually see stale.
        """
        date_resolver.timezone_for.return_value = SYDNEY
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(26, 22), end=_instant(26, 23)
        )

        await service.invalidate_for_event("JournalCreated", {"journal_id": JOURNAL_ID})

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }

    @pytest.mark.asyncio
    async def test_a_journal_moved_off_a_day_invalidates_the_day_it_left(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Defect 1 of the four: the old day kept a summary that still counted it."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27, 9), end=_instant(27, 10)
        )

        await service.invalidate_for_event(
            "JournalUpdated",
            {
                "journal_id": JOURNAL_ID,
                "changed_fields": {
                    "event_date_range": [
                        _range_string(_instant(20, 9), _instant(20, 10)),
                        _range_string(_instant(27, 9), _instant(27, 10)),
                    ]
                },
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 20)),
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27)),
        }

    @pytest.mark.asyncio
    async def test_an_edit_that_moved_the_clock_but_not_the_day_costs_one_statement(
        self,
        service: DailySummaryInvalidationService,
        summary_repo: AsyncMock,
    ) -> None:
        await service.invalidate_for_event(
            "JournalUpdated",
            {
                "journal_id": JOURNAL_ID,
                "changed_fields": {
                    "event_date_range": [
                        _range_string(_instant(27, 6), _instant(27, 7)),
                        _range_string(_instant(27, 9), _instant(27, 10)),
                    ]
                },
            },
        )

        assert summary_repo.invalidate_for_range.await_count == 1

    @pytest.mark.asyncio
    async def test_an_unparseable_old_range_still_invalidates_the_current_day(
        self,
        service: DailySummaryInvalidationService,
        summary_repo: AsyncMock,
    ) -> None:
        """The payload arrives back through Redis as a string, so it is data.

        A malformed or legacy value must not cost the invalidation that *can*
        be made, and must not raise into the consumer's retry path.
        """
        await service.invalidate_for_event(
            "JournalUpdated",
            {
                "journal_id": JOURNAL_ID,
                "changed_fields": {"event_date_range": ["not-a-range", "nor-this"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }

    @pytest.mark.asyncio
    async def test_a_journal_that_no_longer_exists_invalidates_nothing(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = None

        await service.invalidate_for_event("JournalUpdated", {"journal_id": JOURNAL_ID})

        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_payload_without_a_journal_id_invalidates_nothing(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        await service.invalidate_for_event("JournalUpdated", {})

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()


class TestADeletedJournal:
    """Defect 2 of the four: deleting a journal invalidated nothing at all.

    The row is gone by the time the consumer runs, so the day can only come from
    the event — which is why ``JournalDeleted`` now carries the range it had.
    """

    @pytest.mark.asyncio
    async def test_the_carried_range_is_what_makes_the_day_resolvable(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        await service.invalidate_for_event(
            "JournalDeleted",
            {
                "journal_id": JOURNAL_ID,
                "user_id": USER_ID,
                "event_date_range": _range_string(_instant(24, 18), _instant(26, 8)),
            },
        )

        journal_repo.find_by_id.assert_not_awaited()
        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 26))
        }

    @pytest.mark.asyncio
    async def test_the_deleted_journals_day_is_read_in_the_users_zone(
        self,
        service: DailySummaryInvalidationService,
        date_resolver: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        date_resolver.timezone_for.return_value = SYDNEY

        await service.invalidate_for_event(
            "JournalDeleted",
            {
                "journal_id": JOURNAL_ID,
                "user_id": USER_ID,
                "event_date_range": _range_string(_instant(26, 22), _instant(26, 23)),
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }

    @pytest.mark.asyncio
    async def test_an_event_published_before_the_range_was_carried_is_not_an_error(
        self,
        service: DailySummaryInvalidationService,
        summary_repo: AsyncMock,
    ) -> None:
        """A stream entry outlives a deploy; it must not poison the consumer."""
        await service.invalidate_for_event(
            "JournalDeleted", {"journal_id": JOURNAL_ID, "user_id": USER_ID}
        )

        summary_repo.invalidate_for_range.assert_not_awaited()


class TestTheTypeEventsThatWerePublishedAndIgnored:
    """``event_count`` is derived from types, and the EVENT type *is* the agenda.

    Neither was in the set the previous handler matched, so adding or removing a
    type left the day's counters and its agenda stale.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize("event_type", ["JournalTypeAdded", "JournalTypeRemoved"])
    async def test_a_type_change_invalidates_the_journals_span(
        self,
        service: DailySummaryInvalidationService,
        summary_repo: AsyncMock,
        event_type: str,
    ) -> None:
        await service.invalidate_for_event(event_type, {"journal_id": JOURNAL_ID})

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }


class TestAContactChangingOnAJournal:
    """Defect 3 of the four: ``contact_count`` could be wrong with no correction.

    ``JournalContactService`` publishes ``ContactSummaryRefreshRequested``, whose
    aggregate is the contact — so the journal it happened on has to travel on the
    payload for this to be answerable at all.
    """

    @pytest.mark.asyncio
    async def test_a_refresh_caused_by_a_journal_invalidates_that_journals_span(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        await service.invalidate_for_event(
            "ContactSummaryRefreshRequested",
            {"contact_id": 7, "journal_id": JOURNAL_ID},
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }

    @pytest.mark.asyncio
    async def test_a_refresh_caused_by_a_contact_edit_invalidates_nothing(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Most of these events come from contact edits and name no journal."""
        await service.invalidate_for_event(
            "ContactSummaryRefreshRequested", {"contact_id": 7, "journal_id": None}
        )

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()


class TestWhatMustNotInvalidate:
    """Every negative here is a summary that would be thrown away for nothing."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "event_type",
        [
            "JournalTagAssigned",
            "JournalTagRemoved",
            "JournalTagDeleted",
            "JournalTagMerged",
            "JournalTagRenamed",
        ],
    )
    async def test_journal_tag_events_invalidate_nothing(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        event_type: str,
    ) -> None:
        """Defect 4 of the four, checked and found not to be one.

        ITER18-004 Phase 4f predicted tags would matter here because the
        dashboard's agenda card renders them (**W15**). The *summary*'s agenda
        does not: ``AgendaEntry`` carries no tags and the prompt builder renders
        none, so invalidating on a tag change would discard a cached summary the
        change cannot alter. Asserted rather than assumed, so that indexing tags
        into the prompt cannot ship without this failing.
        """
        await service.invalidate_for_event(event_type, {"journal_id": JOURNAL_ID})

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("event_type", ["TaskJournalLinked", "TaskJournalUnlinked"])
    async def test_a_tasks_intermediate_journal_links_invalidate_nothing(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        event_type: str,
    ) -> None:
        """A task's *mention* links are on the read model and never rendered.

        ``_task_line`` and ``_past_task_line`` render the text, the due journal,
        the contacts and the resolution — ``intermediate_journals`` is populated
        and dropped. Attaching a journal to a task therefore cannot change a
        prompt, and invalidating on it would pay for a regeneration that
        produces the same prose.
        """
        await service.invalidate_for_event(
            event_type, {"task_id": 5, "user_id": USER_ID, "journal_id": JOURNAL_ID}
        )

        task_repo.find_by_id.assert_not_awaited()
        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_unhandled_event_type_invalidates_nothing(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        await service.invalidate_for_event("ContactCreated", {"contact_id": 1})

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    def test_nothing_that_could_generate_a_summary_is_injected(self) -> None:
        """Laziness is structural, not a decision taken per event.

        The constructor takes four reads — journal, task, contact and the
        user's timezone — and the summary repository. No prompt builder, no AI
        client, no ``DailySummaryService``, so no event this consumer receives *can* cost
        a generation. That is what "never regenerated underneath the user" means
        at this layer, and a signature is the only place it can be asserted
        rather than described.
        """
        parameters = set(
            inspect.signature(DailySummaryInvalidationService.__init__).parameters
        )

        assert parameters == {
            "self",
            "journal_repo",
            "date_resolver",
            "summary_repo",
            "task_repo",
            "task_list_repo",
            "contact_repo",
        }


class TestATaskChangeFollowsItsDueJournal:
    """A task's days are its **due** journal's, and the two halves differ.

    The current day's prompt lists the not-done tasks whose due journal starts
    inside the week ahead; a past day's lists what was due in that day's
    journals. So a change to a task ahead of the user makes *today* stale and a
    change to one behind them makes *that day* stale — never both.
    """

    @pytest.mark.asyncio
    async def test_a_task_due_today_makes_today_stale(
        self,
        service: DailySummaryInvalidationService,
        summary_repo: AsyncMock,
    ) -> None:
        await service.invalidate_for_event(
            "TaskCreated",
            {"task_id": 5, "user_id": USER_ID, "due_journal_id": JOURNAL_ID},
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_task_due_later_this_week_makes_today_stale_not_its_own_day(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The forward-looking list is rendered on today's prompt and no other."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(30), end=_instant(30, 10)
        )

        await service.invalidate_for_event(
            "TaskCreated",
            {"task_id": 5, "user_id": USER_ID, "due_journal_id": JOURNAL_ID},
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_an_undated_task_created_on_a_list_makes_nothing_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Undated backlog is on no summary."""
        task_repo.find_by_id.return_value = Task(
            id=5, user_id=USER_ID, text="pack the tent", task_list_id=9, position=0
        )

        await service.invalidate_for_event(
            "TaskCreated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "task_list_id": 9,
                "due_date": None,
                "creating_journal_id": None,
                "due_journal_id": None,
            },
        )

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_task_created_on_a_list_due_this_week_makes_today_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """A due date in the window puts it on today's briefing."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="pack the tent",
            task_list_id=9,
            position=0,
            due_date=datetime.date(2026, 4, 29),
        )

        await service.invalidate_for_event(
            "TaskCreated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "task_list_id": 9,
                "due_date": "2026-04-29",
                "creating_journal_id": None,
                "due_journal_id": None,
            },
        )

        journal_repo.find_by_id.assert_not_awaited()
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_completing_an_overdue_due_date_list_task_makes_its_day_and_today_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Otherwise the briefing calls a ticked-off chore outstanding all day,
        and the summary of the day it was due goes on reporting it undone.
        """
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="put the bins out",
            task_list_id=9,
            position=0,
            due_date=datetime.date(2026, 4, 25),
            status=TaskStatus.DONE,
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"status": ["not_done", "done"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 25), datetime.date(2026, 4, 25)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_completing_a_list_task_overdue_in_an_ended_journal_makes_today_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Its journal's day and today, which still briefs it as overdue."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="return the hire car",
            task_list_id=9,
            position=0,
            due_journal_id=JOURNAL_ID,
            status=TaskStatus.DONE,
        )
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(24), end=_instant(24, 10)
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"status": ["not_done", "done"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_a_list_task_swapping_a_distant_journal_for_tomorrow_makes_today_stale(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """One edit clears the journal and sets a due date; the date is read too."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27) + datetime.timedelta(days=21),
            end=_instant(27, 10) + datetime.timedelta(days=21),
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {
                    "due_journal_id": [JOURNAL_ID, None],
                    "due_date": [None, "2026-04-28"],
                },
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_list_task_leaving_an_ended_journal_still_makes_today_stale(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Overdue in the journal it left, so today's line about it is stale."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(24), end=_instant(24, 10)
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {
                    "due_journal_id": [JOURNAL_ID, None],
                    "due_date": [None, "2026-05-20"],
                },
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_a_task_created_on_a_list_due_in_a_journal_makes_today_stale(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Keyed on the due journal, list or not: today's briefing names it."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(30), end=_instant(30, 10)
        )

        await service.invalidate_for_event(
            "TaskCreated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "task_list_id": 9,
                "due_date": None,
                "creating_journal_id": None,
                "due_journal_id": JOURNAL_ID,
            },
        )

        journal_repo.find_by_id.assert_awaited_once_with(JOURNAL_ID)
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_dated_task_joining_a_list_makes_its_due_day_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """It drops out of its due journal's summary, which leaves lists out,
        and — overdue on a list rather than lapsed — joins today's briefing.

        The membership event names no journal, so the task is read — and a
        journal-only task keeps its due journal when it joins a list.
        """
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="book the venue",
            creating_journal_id=JOURNAL_ID,
            due_journal_id=JOURNAL_ID,
            task_list_id=9,
            position=0,
        )
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(20), end=_instant(20, 10)
        )

        await service.invalidate_for_event(
            "TaskListMembershipChanged",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"task_list_id": [None, 9]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 20)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_an_undated_list_task_moving_lists_makes_nothing_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        task_repo.find_by_id.return_value = Task(
            id=5, user_id=USER_ID, text="pack the tent", task_list_id=10, position=3
        )

        await service.invalidate_for_event(
            "TaskListMembershipChanged",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"task_list_id": [9, 10]},
            },
        )

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_task_due_beyond_the_week_makes_nothing_stale(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """No prompt names it, so regenerating anything would be waste."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27) + datetime.timedelta(days=8),
            end=_instant(27, 10) + datetime.timedelta(days=8),
        )

        await service.invalidate_for_event(
            "TaskCreated",
            {"task_id": 5, "user_id": USER_ID, "due_journal_id": JOURNAL_ID},
        )

        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_task_due_on_a_past_day_makes_that_day_stale(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """That day's prompt says what was due on it and how it resolved."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(20), end=_instant(20, 10)
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"status": ["not_done", "done"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 20))
        }

    @pytest.mark.asyncio
    async def test_a_task_due_in_a_past_multi_day_journal_covers_every_day(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(20), end=_instant(22, 10)
        )

        await service.invalidate_for_event(
            "TaskUpdated", {"task_id": 5, "user_id": USER_ID, "changed_fields": {}}
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 22))
        }

    @pytest.mark.asyncio
    async def test_an_update_carries_no_journal_so_the_task_is_read(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """``TaskUpdated`` names only what changed — never an anchor it kept."""
        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"status": ["not_done", "done"]},
            },
        )

        task_repo.find_by_id.assert_awaited_once_with(5, USER_ID)
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_recurrence_change_alone_makes_nothing_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """No summary shows it, and deleting a long series changes many past tasks."""
        task_repo.find_by_id.return_value = _overdue_chore()

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"recurrence": ["series:5f0c", None]},
            },
        )

        assert _invalidated(summary_repo) == set()

    @pytest.mark.asyncio
    async def test_a_recurrence_change_beside_a_status_still_marks_the_day(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        task_repo.find_by_id.return_value = _overdue_chore(TaskStatus.CANCELLED)

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {
                    "status": ["not_done", "cancelled"],
                    "recurrence": ["series:5f0c", None],
                },
            },
        )

        assert (USER_ID, TODAY, TODAY) in _invalidated(summary_repo)

    @pytest.mark.asyncio
    async def test_a_task_that_no_longer_exists_makes_nothing_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        task_repo.find_by_id.return_value = None

        await service.invalidate_for_event(
            "TaskUpdated", {"task_id": 5, "user_id": USER_ID, "changed_fields": {}}
        )

        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_task_with_no_due_journal_makes_nothing_stale(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """An undated list task has no journal day for its change to touch."""
        task_repo.find_by_id.return_value = Task(
            id=5, user_id=USER_ID, text="pack the tent", task_list_id=3, position=0
        )

        await service.invalidate_for_event(
            "TaskUpdated", {"task_id": 5, "user_id": USER_ID, "changed_fields": {}}
        )

        journal_repo.find_by_id.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_day_is_the_users_not_utcs(
        self,
        service: DailySummaryInvalidationService,
        date_resolver: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Judged from Sydney, where it is already the 28th.

        The window opens on the user's today, so a task due on the 27th is
        *behind* this user and makes that past day stale rather than today.
        """
        date_resolver.timezone_for.return_value = SYDNEY
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27, 1), end=_instant(27, 2)
        )

        await service.invalidate_for_event(
            "TaskCreated",
            {"task_id": 5, "user_id": USER_ID, "due_journal_id": JOURNAL_ID},
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }
        assert (USER_ID, SYDNEY_TODAY, SYDNEY_TODAY) not in _invalidated(summary_repo)


class TestARetargetInvalidatesBothDays:
    """The criterion in its own words: the day that lost it and the day that gained it."""

    @pytest.mark.asyncio
    async def test_both_journals_days_are_marked(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        was = _journal(start=_instant(20), end=_instant(20, 10))
        now = _journal(start=_instant(27), end=_instant(27, 10))
        journal_repo.find_by_id.side_effect = lambda journal_id: (
            was if journal_id == 1 else now
        )

        await service.invalidate_for_event(
            "TaskDueJournalRetargeted",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_journal_id": [1, 2]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 20)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_a_list_tasks_plain_due_journal_change_marks_both_days(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """A list task's due journal moves by ``TaskUpdated``, not by a retarget."""
        was = _journal(start=_instant(20), end=_instant(20, 10))
        now = _journal(start=_instant(27), end=_instant(27, 10))
        journal_repo.find_by_id.side_effect = lambda journal_id: (
            was if journal_id == 1 else now
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_journal_id": [1, 2]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 20)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    @pytest.mark.parametrize("pair", [[None, 2], [2, None]], ids=["set", "cleared"])
    async def test_a_set_or_cleared_due_journal_marks_the_one_journal_it_names(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        pair: list[int | None],
    ) -> None:
        """The ``None`` side names no journal, and is skipped rather than read."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27), end=_instant(27, 10)
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_journal_id": pair},
            },
        )

        journal_repo.find_by_id.assert_awaited_once_with(2)
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_merge_that_moved_the_due_anchor_marks_what_it_can(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The absorbed journal is **deleted by the merge**, so it has no days.

        ``TaskJournalLinksRepointed`` carries ``(absorbed, survivor)``, and the
        absorbed row is gone by the time this runs — its own ``JournalDeleted``
        carried its days, which is what covers the day it was on.
        """
        journal_repo.find_by_id.side_effect = lambda journal_id: (
            None if journal_id == 1 else _journal()
        )

        await service.invalidate_for_event(
            "TaskJournalLinksRepointed",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "source_journal_id": 1,
                "target_journal_id": 2,
                "changed_fields": {"due_journal_id": [1, 2]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.parametrize(
        "event_type", ["TaskJournalLinksRepointed", "TaskDueJournalRetargeted"]
    )
    @pytest.mark.asyncio
    async def test_a_due_journal_since_deleted_marks_today(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        event_type: str,
    ) -> None:
        """Nothing is left to say the task was not on the briefing through it."""
        journal_repo.find_by_id.side_effect = lambda journal_id: (
            None if journal_id == 1 else OUT_OF_REACH
        )

        await service.invalidate_for_event(
            event_type,
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_journal_id": [1, 2]},
            },
        )

        assert _invalidated(summary_repo) == TODAY_ONLY

    @pytest.mark.asyncio
    async def test_a_merge_that_left_the_due_anchor_alone_reads_the_task(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Only some merges move the anchor, so the pair may be absent entirely."""
        await service.invalidate_for_event(
            "TaskJournalLinksRepointed",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "source_journal_id": 1,
                "target_journal_id": 2,
                "changed_fields": {"journal_1": [1, None]},
            },
        )

        task_repo.find_by_id.assert_awaited_once_with(5, USER_ID)
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}


class TestADeletedTask:
    """The one event whose day cannot be resolved at all."""

    @pytest.mark.asyncio
    async def test_today_is_marked_without_reading_anything(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """``TaskDeleted`` is deliberately minimal and the row is gone.

        Today is marked because a deleted task still named in today's prose is
        the visible harm; a past day that named it keeps doing so, and that is
        recorded as a limitation rather than papered over.
        """
        await service.invalidate_for_event(
            "TaskDeleted", {"task_id": 5, "user_id": USER_ID}
        )

        task_repo.find_by_id.assert_not_awaited()
        journal_repo.find_by_id.assert_not_awaited()
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}


class TestAnImportantDateChange:
    """The current day only — the current day of the contact's owner.

    Every contact event names the contact's owner, so it is that user's day,
    in that user's timezone, that goes stale; nobody else's summary mentions
    the contact.
    """

    @pytest.mark.asyncio
    async def test_a_date_falling_in_the_week_marks_today(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        await service.invalidate_for_event(
            "ImportantDateAdded", {"contact_id": 101, "user_id": USER_ID, "date_id": 1}
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_date_outside_the_week_marks_nothing(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """A date added far from the week cannot be in this week's summary.

        Without the window test, adding a birthday six months away would cost
        an AI call for a summary that could not have mentioned it.
        """
        contact_repo.get_important_dates.return_value = [
            stored_date(1, month=11, day=3)
        ]

        await service.invalidate_for_event(
            "ImportantDateAdded", {"contact_id": 101, "user_id": USER_ID, "date_id": 1}
        )

        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_deleted_date_marks_today_without_a_window_test(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """There is no row left to test, so the safe answer is the only one."""
        await service.invalidate_for_event(
            "ImportantDateDeleted",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "date_id": 1,
                "date_type": "birthday",
            },
        )

        contact_repo.get_important_dates.assert_not_awaited()
        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_contact_update_that_added_or_removed_a_date_marks_today(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        """The whole-contact save's *delete* path, which publishes no deletion
        event.

        A date the save removes leaves no event of its own; the aggregate
        ``important_dates`` row is the only announcement that it went away. Its
        presence is the whole question — its value names the dates either side.
        """
        await service.invalidate_for_event(
            "ContactUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "changed_fields": {
                    "important_dates": [
                        "birthday:1990-03-09, work_anniversary:2015",
                        "birthday:1990-03-09",
                    ]
                },
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_deleted_contact_marks_today(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        """Its dates go with it, by cascade, and nothing else announces them.

        ``ContactService.delete_contact`` publishes only ``ContactDeleted``; the
        important-date rows are removed by the foreign key. A summary that
        listed one would otherwise go on naming a contact that no longer exists.
        Raised by review.
        """
        await service.invalidate_for_event(
            "ContactDeleted", {"contact_id": 101, "user_id": USER_ID}
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_contact_merge_marks_today(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        """The dates survive a merge; the name rendered beside them does not.

        ``ContactMergeService`` re-points the absorbed contact's date rows onto
        the survivor and deletes the absorbed row, publishing ``ContactUpdated``
        with ``merged_from`` — never ``important_dates``, since the count did
        not change. A date line renders the contact's display name, so a summary
        generated before the merge names somebody who has gone. Raised by
        review.
        """
        await service.invalidate_for_event(
            "ContactUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "changed_fields": {"merged_from": [7, 101]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_a_contact_update_that_touched_no_dates_marks_nothing(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        """A renamed contact is a limitation this phase records, not a target."""
        await service.invalidate_for_event(
            "ContactUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "changed_fields": {"first_name": ["Ada", "Augusta"]},
            },
        )

        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_edit_into_the_week_marks_today(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The stored row is the date as it now reads, two days ahead."""
        await service.invalidate_for_event(
            "ImportantDateUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "date_id": 1,
                "changed_fields": {"month": [11, 4], "day": [3, 29]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_an_edit_out_of_the_week_marks_today(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The summary still lists the date where it used to be, so the row as
        it now reads — six months away — is not the only one to test."""
        contact_repo.get_important_dates.return_value = [
            stored_date(1, month=11, day=3)
        ]

        await service.invalidate_for_event(
            "ImportantDateUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "date_id": 1,
                "changed_fields": {"month": [4, 11], "day": [29, 3]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_an_edit_far_from_the_week_either_side_marks_nothing(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """A birth year corrected on a November birthday moves nothing this
        week's summary could say."""
        contact_repo.get_important_dates.return_value = [
            stored_date(1, month=11, day=3, year=1991)
        ]

        await service.invalidate_for_event(
            "ImportantDateUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "date_id": 1,
                "changed_fields": {"year": [1990, 1991]},
            },
        )

        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_edit_whose_old_date_cannot_be_rebuilt_marks_today(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Without a before-image there is nothing to test it against, so the
        safe answer is the only one."""
        contact_repo.get_important_dates.return_value = [
            stored_date(1, month=11, day=3)
        ]

        await service.invalidate_for_event(
            "ImportantDateUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "date_id": 1,
                "changed_fields": {"precision": ["no-such-precision", "day_month"]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_an_edit_of_a_date_that_is_gone_marks_today(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        contact_repo.get_important_dates.return_value = []

        await service.invalidate_for_event(
            "ImportantDateUpdated",
            {
                "contact_id": 101,
                "user_id": USER_ID,
                "date_id": 1,
                "changed_fields": {"year": [1, 2]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    def test_an_important_date_edit_is_a_handled_event(self) -> None:
        """Both the per-date PUT and the whole-contact save publish one."""
        assert "ImportantDateUpdated" in HANDLED_EVENT_TYPES

    @pytest.mark.asyncio
    async def test_a_date_row_that_is_gone_marks_today(
        self,
        service: DailySummaryInvalidationService,
        contact_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Deleted between the write and this consumer running."""
        contact_repo.get_important_dates.return_value = []

        await service.invalidate_for_event(
            "ImportantDateAdded", {"contact_id": 101, "user_id": USER_ID, "date_id": 1}
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_it_is_the_owners_today_in_the_owners_timezone(
        self,
        service: DailySummaryInvalidationService,
        date_resolver: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Only the owner's summary can mention the contact, so only theirs goes."""
        date_resolver.timezone_for.side_effect = lambda user_id: (
            SYDNEY if user_id == "user-sydney" else UTC_ZONE
        )

        await service.invalidate_for_event(
            "ImportantDateAdded",
            {"contact_id": 101, "user_id": "user-sydney", "date_id": 1},
        )

        assert _invalidated(summary_repo) == {
            ("user-sydney", SYDNEY_TODAY, SYDNEY_TODAY)
        }

    @pytest.mark.asyncio
    async def test_an_event_naming_no_owner_marks_nothing(
        self, service: DailySummaryInvalidationService, summary_repo: AsyncMock
    ) -> None:
        """Whose day it is cannot be guessed; marking everyone's would be one."""
        await service.invalidate_for_event(
            "ImportantDateAdded", {"contact_id": 101, "date_id": 1}
        )

        summary_repo.invalidate_for_range.assert_not_awaited()


class TestAJournalMergeMovingTheTargetsDates:
    """A merge moves the surviving journal's dates, and the day it left matters.

    ``JournalMergeService`` used to publish ``changed_fields["event_date_range"]``
    as a ``{start, end}`` mapping of the **new** range alone. Nothing could use
    that: the history projection skips any value that is not a two-element
    sequence, and this mapping has no old range in it at all, so the day the
    target moved off kept a summary that still counted it. The merge now
    publishes the same ``(old, new)`` pair every other date change does.
    """

    @pytest.mark.asyncio
    async def test_the_pair_a_merge_now_publishes_marks_both_days(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27, 9), end=_instant(27, 10)
        )

        await service.invalidate_for_event(
            "JournalUpdated",
            {
                "journal_id": JOURNAL_ID,
                "changed_fields": {
                    "event_date_range": [
                        _range_string(_instant(20, 9), _instant(20, 10)),
                        _range_string(_instant(27, 9), _instant(27, 10)),
                    ],
                    "merged_from": [7, 42],
                },
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 20), datetime.date(2026, 4, 20)),
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27)),
        }

    @pytest.mark.asyncio
    async def test_the_mapping_it_used_to_publish_marks_only_the_current_day(
        self,
        service: DailySummaryInvalidationService,
        summary_repo: AsyncMock,
    ) -> None:
        """Pinned so the old shape cannot come back unnoticed.

        A mapping carries no old range, so there is nothing to recover from it —
        which is why the fix had to be at the publisher rather than here.
        """
        await service.invalidate_for_event(
            "JournalUpdated",
            {
                "journal_id": JOURNAL_ID,
                "changed_fields": {
                    "event_date_range": {
                        "start": _instant(27, 9).isoformat(),
                        "end": _instant(27, 10).isoformat(),
                    }
                },
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 27), datetime.date(2026, 4, 27))
        }


class TestTheDaysATaskLeaves:
    """A due-date edit marks the days of the date it **left**, as well as the new one.

    The ``(old, new)`` pair travels on the event; the task read for it only
    knows where the task is now.
    """

    @pytest.mark.asyncio
    async def test_re_dating_tomorrows_chore_beyond_the_week_marks_today(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Today's briefing named it for tomorrow; now no briefing this week does."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="put the bins out",
            task_list_id=9,
            position=0,
            due_date=datetime.date(2026, 5, 20),
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_date": ["2026-04-28", "2026-05-20"]},
            },
        )

        assert _invalidated(summary_repo) == {(USER_ID, TODAY, TODAY)}

    @pytest.mark.asyncio
    async def test_re_dating_an_overdue_chore_marks_the_day_it_left_and_today(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The day it was due reported it undone; today briefed it as overdue."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="put the bins out",
            task_list_id=9,
            position=0,
            due_date=datetime.date(2026, 5, 20),
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_date": ["2026-04-24", "2026-05-20"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_clearing_an_overdue_due_date_marks_the_day_it_left_and_today(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Undated now, so the read alone would find no day at all."""
        task_repo.find_by_id.return_value = Task(
            id=5, user_id=USER_ID, text="put the bins out", task_list_id=9, position=0
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_date": ["2026-04-24", None]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_swapping_an_overdue_date_for_a_distant_journal_marks_the_date_it_left(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """One edit names both pairs; the journal it gained is beyond the week."""
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(27) + datetime.timedelta(days=21),
            end=_instant(27, 10) + datetime.timedelta(days=21),
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {
                    "due_journal_id": [None, JOURNAL_ID],
                    "due_date": ["2026-04-24", None],
                },
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_a_re_date_consumed_after_a_delete_still_marks_the_day_it_left(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The deletion marks only today; the old day is known only from here."""
        task_repo.find_by_id.return_value = None

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_date": ["2026-04-18", "2026-05-20"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 18), datetime.date(2026, 4, 18)),
        }

    @pytest.mark.asyncio
    async def test_an_unreadable_side_of_the_pair_still_answers_the_other(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The payload is data off a stream, so one bad value costs only itself."""
        task_repo.find_by_id.return_value = None

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_date": ["not-a-date", "2026-04-18"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 18), datetime.date(2026, 4, 18)),
        }


class TestATaskLeavingAList:
    """Off its list, a task due in an ended journal is lapsed, not overdue."""

    @pytest.mark.asyncio
    async def test_leaving_a_list_while_overdue_in_an_ended_journal_marks_today(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Today briefed it as overdue; journal-only, it has lapsed and goes quiet."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="return the hire car",
            creating_journal_id=JOURNAL_ID,
            due_journal_id=JOURNAL_ID,
        )
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(24), end=_instant(24, 10)
        )

        await service.invalidate_for_event(
            "TaskListMembershipChanged",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"task_list_id": [9, None]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
        }

    @pytest.mark.asyncio
    async def test_leaving_a_list_long_after_its_journal_ended_marks_only_that_day(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Past the overdue week it was on no briefing, so today is left alone."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="return the hire car",
            creating_journal_id=JOURNAL_ID,
            due_journal_id=JOURNAL_ID,
        )
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(17), end=_instant(17, 10)
        )

        await service.invalidate_for_event(
            "TaskListMembershipChanged",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"task_list_id": [9, None]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 17), datetime.date(2026, 4, 17)),
        }


def _overdue_chore(status: TaskStatus = TaskStatus.NOT_DONE) -> Task:
    """A due-date list task three days overdue against ``TODAY``."""
    return Task(
        id=6,
        user_id=USER_ID,
        text="put the bins out",
        task_list_id=9,
        position=0,
        due_date=datetime.date(2026, 4, 24),
        status=status,
    )


def _task_due_in_the_journal() -> Task:
    return Task(
        id=7,
        user_id=USER_ID,
        text="pitch the tent",
        task_list_id=9,
        position=1,
        due_journal_id=JOURNAL_ID,
    )


class TestAListChanging:
    """Archiving, unarchiving or renaming a list changes every day naming its tasks.

    An archived list's tasks are on no summary, and a list task's line names
    its list, so each of these marks the days its dated tasks are on.
    """

    @pytest.mark.parametrize(
        "changed_fields",
        [
            {"archived_at": [None, "2026-04-27T21:00:00+00:00"]},
            {"archived_at": ["2026-04-20T21:00:00+00:00", None]},
            {"name": ["Chores", "House chores"]},
        ],
        ids=["archived", "unarchived", "renamed"],
    )
    @pytest.mark.asyncio
    async def test_the_days_of_every_dated_task_on_the_list_are_marked(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        changed_fields: dict[str, list[str | None]],
    ) -> None:
        """The overdue chore's day and today; the trip under way up to today."""
        task_repo.find_dated_tasks_on_list.return_value = [
            _overdue_chore(),
            _task_due_in_the_journal(),
        ]
        journal_repo.find_by_ids_for_user.return_value = [
            _journal(start=_instant(25), end=_instant(29, 10))
        ]

        await service.invalidate_for_event(
            "TaskListUpdated",
            {"task_list_id": 9, "user_id": USER_ID, "changed_fields": changed_fields},
        )

        task_repo.find_dated_tasks_on_list.assert_awaited_once_with(9, USER_ID)
        journal_repo.find_by_ids_for_user.assert_awaited_once_with(
            USER_ID, [JOURNAL_ID]
        )
        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
            (USER_ID, TODAY, TODAY),
            (USER_ID, datetime.date(2026, 4, 25), TODAY),
        }

    @pytest.mark.asyncio
    async def test_a_done_task_marks_only_its_past_day(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """Today's briefing never named it; the day it was due did."""
        task_repo.find_dated_tasks_on_list.return_value = [
            _overdue_chore(TaskStatus.DONE)
        ]

        await service.invalidate_for_event(
            "TaskListUpdated",
            {
                "task_list_id": 9,
                "user_id": USER_ID,
                "changed_fields": {"archived_at": [None, "2026-04-27T21:00:00+00:00"]},
            },
        )

        assert _invalidated(summary_repo) == {
            (USER_ID, datetime.date(2026, 4, 24), datetime.date(2026, 4, 24)),
        }

    @pytest.mark.asyncio
    async def test_a_change_no_summary_shows_reads_and_marks_nothing(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """The icon is not rendered."""
        await service.invalidate_for_event(
            "TaskListUpdated",
            {
                "task_list_id": 9,
                "user_id": USER_ID,
                "changed_fields": {"icon": [None, "tent"]},
            },
        )

        task_repo.find_dated_tasks_on_list.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_list_of_undated_tasks_reads_no_journals_and_marks_nothing(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        task_repo.find_dated_tasks_on_list.return_value = []

        await service.invalidate_for_event(
            "TaskListUpdated",
            {
                "task_list_id": 9,
                "user_id": USER_ID,
                "changed_fields": {"archived_at": [None, "2026-04-27T21:00:00+00:00"]},
            },
        )

        journal_repo.find_by_ids_for_user.assert_not_awaited()
        summary_repo.invalidate_for_range.assert_not_awaited()

    def test_the_consumer_subscribes_to_it(self) -> None:
        assert "TaskListUpdated" in HANDLED_EVENT_TYPES


#: A journal three days ahead, and one three weeks ahead, of ``TODAY``.
THIS_WEEK = _journal(start=_instant(30), end=_instant(30, 10))
OUT_OF_REACH = _journal(
    start=_instant(27) + datetime.timedelta(days=21),
    end=_instant(27, 10) + datetime.timedelta(days=21),
)
TODAY_ONLY = {(USER_ID, TODAY, TODAY)}


class TestAListsJournalChanging:
    """The association is what puts a list's undated tasks on today's briefing.

    Removing it always marks today: by the time the event is read, the journal
    may have moved or the list been emptied, so neither can say it was absent.
    """

    @pytest.mark.parametrize(
        ("pair", "journals", "expected"),
        [
            ([None, 1], [THIS_WEEK], TODAY_ONLY),
            ([None, 1], [OUT_OF_REACH], set()),
            ([None, 1], [], set()),
            ([1, None], [], TODAY_ONLY),
            ([1, 2], [OUT_OF_REACH], TODAY_ONLY),
            ("not a pair", [THIS_WEEK], set()),
            ([None, "junk"], [THIS_WEEK], set()),
            ([None, {}], [THIS_WEEK], set()),
        ],
        ids=[
            "added-this-week",
            "added-out-of-reach",
            "added-to-a-journal-since-deleted",
            "removed",
            "swapped",
            "unreadable-pair",
            "unreadable-id",
            "unreadable-type",
        ],
    )
    @pytest.mark.asyncio
    async def test_it_marks_today_when_the_briefing_can_change(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        pair: Any,
        journals: list[Journal],
        expected: set[tuple[str, datetime.date, datetime.date]],
    ) -> None:
        journal_repo.find_by_ids_for_user.return_value = journals

        await service.invalidate_for_event(
            "TaskListUpdated",
            {
                "task_list_id": 9,
                "user_id": USER_ID,
                "changed_fields": {"associated_journal_id": pair},
            },
        )

        assert _invalidated(summary_repo) == expected

    @pytest.mark.parametrize(
        ("changed_fields", "archived_at", "journal", "expected"),
        [
            ({"archived_at": [None, NOW.isoformat()]}, NOW, OUT_OF_REACH, TODAY_ONLY),
            ({"archived_at": [NOW.isoformat(), None]}, None, THIS_WEEK, TODAY_ONLY),
            ({"archived_at": [NOW.isoformat(), None]}, None, OUT_OF_REACH, set()),
            ({"name": ["Pack", "Packing"]}, None, THIS_WEEK, TODAY_ONLY),
            ({"name": ["Pack", "Packing"]}, None, OUT_OF_REACH, set()),
        ],
        ids=[
            "archived-wherever-the-journal-now-is",
            "unarchived",
            "unarchived-out-of-reach",
            "renamed",
            "renamed-out-of-reach",
        ],
    )
    @pytest.mark.asyncio
    async def test_the_list_itself_changing(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        task_list_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        changed_fields: dict[str, list[str | None]],
        archived_at: datetime.datetime | None,
        journal: Journal,
        expected: set[tuple[str, datetime.date, datetime.date]],
    ) -> None:
        """A list of undated tasks alone: only its line can change."""
        task_repo.find_dated_tasks_on_list.return_value = []
        task_list_repo.find_by_ids.side_effect = None
        task_list_repo.find_by_ids.return_value = {
            9: _task_list(associated_journal_id=JOURNAL_ID, archived_at=archived_at)
        }
        journal_repo.find_by_ids_for_user.return_value = [journal]

        await service.invalidate_for_event(
            "TaskListUpdated",
            {"task_list_id": 9, "user_id": USER_ID, "changed_fields": changed_fields},
        )

        assert _invalidated(summary_repo) == expected


class TestAJournalWithAListChanging:
    """A list's line names its journal, and is there only while it is this week."""

    @pytest.mark.parametrize(
        ("now", "moved_from", "archived_at", "marks_today"),
        [
            (THIS_WEEK, None, None, True),
            (OUT_OF_REACH, THIS_WEEK, None, True),
            (OUT_OF_REACH, None, None, False),
            (THIS_WEEK, None, NOW, False),
        ],
        ids=["renamed", "moved-out-of-the-week", "out-of-reach", "archived-list"],
    )
    @pytest.mark.asyncio
    async def test_it_marks_today_while_it_surfaces_the_list(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        task_list_repo: AsyncMock,
        summary_repo: AsyncMock,
        now: Journal,
        moved_from: Journal | None,
        archived_at: datetime.datetime | None,
        marks_today: bool,
    ) -> None:
        journal_repo.find_by_id.return_value = now
        task_list_repo.find_associated_with_journal.return_value = [
            _task_list(associated_journal_id=JOURNAL_ID, archived_at=archived_at)
        ]
        changed_fields: dict[str, list[str]] = {"title": ["Hut", "Hut trip"]}
        if moved_from is not None:
            old = moved_from.event_date_range
            changed_fields["event_date_range"] = [
                _range_string(old.start, old.end),
                "unread",
            ]

        await service.invalidate_for_event(
            "JournalUpdated",
            {"journal_id": JOURNAL_ID, "changed_fields": changed_fields},
        )

        assert ((USER_ID, TODAY, TODAY) in _invalidated(summary_repo)) is marks_today

    @pytest.mark.parametrize(
        ("task_fields", "list_journal", "marks_today"),
        [
            ({"due_journal_id": JOURNAL_ID}, THIS_WEEK, True),
            ({"due_journal_id": JOURNAL_ID}, OUT_OF_REACH, False),
            ({"creating_journal_id": JOURNAL_ID}, THIS_WEEK, False),
            (
                {"due_journal_id": JOURNAL_ID, "status": TaskStatus.DONE},
                THIS_WEEK,
                False,
            ),
        ],
        ids=["due-in-it", "list-not-surfaced", "only-created-in-it", "done"],
    )
    @pytest.mark.asyncio
    async def test_a_distant_due_journal_of_a_task_on_a_surfaced_list(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        task_repo: AsyncMock,
        task_list_repo: AsyncMock,
        summary_repo: AsyncMock,
        task_fields: dict[str, Any],
        list_journal: Journal,
        marks_today: bool,
    ) -> None:
        """Cancelling it leaves the task undated, which puts it on the line."""
        journal_repo.find_by_id.return_value = OUT_OF_REACH
        journal_repo.find_by_ids_for_user.return_value = [list_journal]
        task_repo.find_tasks_for_journal.return_value = [
            Task(
                id=5,
                user_id=USER_ID,
                text="passport",
                task_list_id=9,
                position=0,
                **task_fields,
            )
        ]
        task_list_repo.find_by_ids.side_effect = None
        task_list_repo.find_by_ids.return_value = {
            9: _task_list(associated_journal_id=77)
        }

        await service.invalidate_for_event(
            "JournalUpdated",
            {"journal_id": JOURNAL_ID, "changed_fields": {"calendar_info": True}},
        )

        assert ((USER_ID, TODAY, TODAY) in _invalidated(summary_repo)) is marks_today


class TestATaskOnASurfacedListChanging:
    """The list's line counts and names its undated open tasks."""

    @pytest.fixture(autouse=True)
    def _packing_for_a_trip_this_week(
        self, task_repo: AsyncMock, task_list_repo: AsyncMock, journal_repo: AsyncMock
    ) -> None:
        """List 9 belongs to a journal this week; every other list to none."""
        task_repo.find_by_id.return_value = Task(
            id=5, user_id=USER_ID, text="passport", task_list_id=9, position=0
        )
        task_list_repo.find_by_ids.side_effect = lambda list_ids, _user_id: {
            list_id: _task_list(
                list_id, associated_journal_id=JOURNAL_ID if list_id == 9 else None
            )
            for list_id in list_ids
        }
        journal_repo.find_by_ids_for_user.return_value = [THIS_WEEK]

    @pytest.mark.parametrize(
        ("event_type", "changed_fields"),
        [
            ("TaskCreated", {}),
            ("TaskUpdated", {"status": ["not_done", "done"]}),
            ("TaskUpdated", {"due_date": [None, "2026-06-30"]}),
            ("TaskUpdated", {"due_journal_id": [None, 2]}),
            ("TaskJournalLinksRepointed", {"due_journal_id": [1, 2]}),
            ("TaskListMembershipChanged", {"task_list_id": [10, 9]}),
        ],
        ids=[
            "created",
            "completed",
            "given-a-distant-date",
            "given-a-distant-journal",
            "due-journal-merged-into-a-distant-one",
            "moved-onto-it",
        ],
    )
    @pytest.mark.asyncio
    async def test_it_marks_today(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        event_type: str,
        changed_fields: dict[str, list[Any]],
    ) -> None:
        journal_repo.find_by_id.return_value = OUT_OF_REACH

        await service.invalidate_for_event(
            event_type,
            {"task_id": 5, "user_id": USER_ID, "changed_fields": changed_fields},
        )

        assert _invalidated(summary_repo) == TODAY_ONLY

    @pytest.mark.asyncio
    async def test_a_task_created_due_in_a_distant_journal_marks_today(
        self,
        service: DailySummaryInvalidationService,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """That journal may be cancelled already, which leaves the task undated."""
        journal_repo.find_by_id.return_value = OUT_OF_REACH

        await service.invalidate_for_event(
            "TaskCreated",
            {"task_id": 5, "user_id": USER_ID, "due_journal_id": 2, "task_list_id": 9},
        )

        assert _invalidated(summary_repo) == TODAY_ONLY

    @pytest.mark.parametrize("unreadable", ["junk", {}], ids=["id", "type"])
    @pytest.mark.asyncio
    async def test_an_unreadable_list_does_not_lose_the_readable_one(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        summary_repo: AsyncMock,
        unreadable: Any,
    ) -> None:
        """Raising would retry the event until it was dead-lettered."""
        task_repo.find_by_id.return_value = None

        await service.invalidate_for_event(
            "TaskListMembershipChanged",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"task_list_id": [unreadable, 9]},
            },
        )
        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_journal_id": [unreadable, None]},
            },
        )

        assert _invalidated(summary_repo) == TODAY_ONLY

    @pytest.mark.asyncio
    async def test_an_overdue_task_repointed_by_a_merge_marks_today(
        self,
        service: DailySummaryInvalidationService,
        task_list_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
    ) -> None:
        """On any list, it stays on the briefing for a week after the journal."""
        task_list_repo.find_by_ids.side_effect = None
        task_list_repo.find_by_ids.return_value = {9: _task_list()}
        journal_repo.find_by_id.return_value = _journal(
            start=_instant(24), end=_instant(24, 10)
        )

        await service.invalidate_for_event(
            "TaskJournalLinksRepointed",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"due_journal_id": [1, 2]},
            },
        )

        assert TODAY_ONLY < _invalidated(summary_repo)

    @pytest.mark.parametrize("list_deleted", [False, True], ids=["moved", "deleted"])
    @pytest.mark.asyncio
    async def test_leaving_the_list_marks_today(
        self,
        service: DailySummaryInvalidationService,
        task_repo: AsyncMock,
        task_list_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        list_deleted: bool,
    ) -> None:
        """A deleted list cannot say which journal it had, so it counts."""
        task_repo.find_by_id.return_value = Task(
            id=5,
            user_id=USER_ID,
            text="passport",
            creating_journal_id=JOURNAL_ID,
            due_journal_id=2,
        )
        journal_repo.find_by_id.return_value = OUT_OF_REACH
        if list_deleted:
            task_list_repo.find_by_ids.side_effect = None
            task_list_repo.find_by_ids.return_value = {}

        await service.invalidate_for_event(
            "TaskListMembershipChanged",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"task_list_id": [9, None]},
            },
        )

        assert _invalidated(summary_repo) == TODAY_ONLY

    @pytest.mark.parametrize(
        ("journal", "archived_at"),
        [(OUT_OF_REACH, None), (THIS_WEEK, NOW)],
        ids=["journal-out-of-reach", "archived-list"],
    )
    @pytest.mark.asyncio
    async def test_a_list_that_is_not_surfaced_marks_nothing(
        self,
        service: DailySummaryInvalidationService,
        task_list_repo: AsyncMock,
        journal_repo: AsyncMock,
        summary_repo: AsyncMock,
        journal: Journal,
        archived_at: datetime.datetime | None,
    ) -> None:
        task_list_repo.find_by_ids.side_effect = None
        task_list_repo.find_by_ids.return_value = {
            9: _task_list(associated_journal_id=JOURNAL_ID, archived_at=archived_at)
        }
        journal_repo.find_by_ids_for_user.side_effect = lambda _user_id, ids: (
            [journal] if ids else []
        )

        await service.invalidate_for_event(
            "TaskUpdated",
            {
                "task_id": 5,
                "user_id": USER_ID,
                "changed_fields": {"status": ["not_done", "done"]},
            },
        )

        summary_repo.invalidate_for_range.assert_not_awaited()
