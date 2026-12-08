"""Journals as the task read surfaces show them, resolved for one owner.

Shared by the task reads and the task list reads, so a task's due journal and a
list's associated journal are dated and judged cancelled by one rule.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core_shared.models.tasks import TaskJournalRef

from app.core.journal.services.journal_date_resolver import (
    journal_date,
    journal_last_day,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from zoneinfo import ZoneInfo

    from core_shared.models.journals import Journal

    from app.core.journal.models.repositories import (
        CalendarInfoRepository,
        JournalRepository,
    )


async def resolve_journal_refs(
    journal_repo: JournalRepository,
    calendar_info_repo: CalendarInfoRepository,
    user_id: str,
    journal_ids: Sequence[int],
    timezone: ZoneInfo,
) -> dict[int, TaskJournalRef]:
    """Every one of the user's journals among ``journal_ids``, keyed by id.

    Two queries for any number of journals: one owner-scoped fetch, then one
    batch cancellation lookup over whatever came back. Ownership is enforced
    by the first query rather than by a comparison afterwards, so another
    user's journal is simply absent.
    """
    journals = {
        journal.id: journal
        for journal in await journal_repo.find_by_ids_for_user(
            user_id, list(journal_ids)
        )
        if journal.id is not None
    }
    cancelled_ids = await calendar_info_repo.find_cancelled_journal_ids(list(journals))
    return {
        journal_id: _journal_ref(
            journal_id, journal, timezone, cancelled=journal_id in cancelled_ids
        )
        for journal_id, journal in journals.items()
    }


def _journal_ref(
    journal_id: int, journal: Journal, timezone: ZoneInfo, *, cancelled: bool
) -> TaskJournalRef:
    """One journal as a read surface sees it, dated in the user's timezone."""
    return TaskJournalRef(
        id=journal_id,
        title=journal.title,
        date=journal_date(journal, timezone),
        last_day=journal_last_day(journal, timezone),
        cancelled=cancelled,
    )
