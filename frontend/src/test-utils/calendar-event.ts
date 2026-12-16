import type { CalendarEvent } from '@/lib/calendarEventHelpers';
import { JournalType } from '@/types/journals';

/** A one-hour timed event on 15 April 2026, with any field overridden. */
export function makeCalendarEvent(
  overrides: Partial<CalendarEvent> = {}
): CalendarEvent {
  return {
    id: '1',
    title: 'Test Event',
    date: '2026-04-15',
    endDate: '2026-04-15',
    isMultiDay: false,
    startTime: '10:00',
    endTime: '11:00',
    isAllDay: false,
    startAt: '2026-04-15T00:00:00.000Z',
    endAt: '2026-04-15T01:00:00.000Z',
    timeZone: null,
    calendarColor: '#3b82f6',
    calendarName: 'Personal',
    isCancelled: false,
    journalTypes: [JournalType.EVENT],
    hasPendingReviews: false,
    isSyncedToGoogle: false,
    ...overrides,
  };
}
