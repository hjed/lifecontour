/**
 * Calendar event helper functions.
 *
 * Pure functions to transform DisplayJournal arrays into CalendarEvent
 * objects suitable for month and agenda calendar views.
 * These helpers ensure alternate calendar views reuse the canonical
 * journal/event contracts without forking event semantics.
 */

import {
  format,
  subDays,
  addDays,
  endOfMonth,
  startOfMonth,
  startOfWeek,
  endOfWeek,
  parseISO,
  eachDayOfInterval,
} from 'date-fns';
import { DisplayJournal } from '@/utils/journalTransformers';
import {
  JournalType,
  EventState,
  CalendarInfoData,
  EventDateRange,
} from '@/types/journals';
import { localDateIn, minutesIntoDayIn, zonedDateTime } from '@/lib/date-utils';

/**
 * A calendar event derived from a DisplayJournal.
 * Used by CalendarMonthView and CalendarAgendaView for rendering.
 */
export interface CalendarEvent {
  /** Journal ID — used for navigation links */
  id: string;
  /** Journal title */
  title: string;
  /** Display date in YYYY-MM-DD format (local) — start of the event */
  date: string;
  /** End date in YYYY-MM-DD format (local) — same as date for single-day events */
  endDate: string;
  /** Whether this event spans multiple days */
  isMultiDay: boolean;
  /** Start time as HH:MM, or null for all-day / non-event journals */
  startTime: string | null;
  /** End time as HH:MM, or null for all-day / non-event journals */
  endTime: string | null;
  /** Whether this is an all-day event */
  isAllDay: boolean;
  /** ISO instant the event starts: its clock time in its own zone when it has both */
  startAt: string;
  /** ISO instant the event ends; equal to `startAt` when a timed event has no end time */
  endAt: string;
  /** The zone the event's row was written in, which its calendar dates belong to; null when it records none */
  timeZone: string | null;
  /** Calendar colour for visual coding (hex string) */
  calendarColor: string;
  /** Calendar name for tooltip / screen readers */
  calendarName?: string;
  /** Event state (invited, tentative, confirmed, cancelled) */
  eventState?: EventState;
  /** Whether the event is cancelled */
  isCancelled: boolean;
  /** Journal types (for type icon rendering) */
  journalTypes: JournalType[];
  /** Whether the journal has pending reviews */
  hasPendingReviews: boolean;
  /** Whether the event is synced to Google Calendar */
  isSyncedToGoogle: boolean;
}

const DEFAULT_CALENDAR_COLOR = '#6b7280';

/**
 * Extract the HH:MM portion from an HH:MM:SS time string.
 */
function formatTimeShort(time: string | null | undefined): string | null {
  if (!time) return null;
  // Handle HH:MM:SS or HH:MM format
  const parts = time.split(':');
  if (parts.length >= 2) {
    return `${parts[0]}:${parts[1]}`;
  }
  return null;
}

/**
 * Extract CalendarInfoData from a DisplayJournal's type_data.
 */
function getCalendarInfo(
  journal: DisplayJournal
): CalendarInfoData | undefined {
  return journal.type_data?.event as CalendarInfoData | undefined;
}

/**
 * The instant a bound of a timed event falls at: the stored instant when it
 * already reads `time` on the zone's clock (an import, which keeps the real
 * instant, even in an hour the clocks repeat), otherwise `time` on the stored
 * instant's day in the zone (the create form stores that day's midnight).
 */
function boundAt(stored: string, time: string, timezone: string): string {
  const [hours, minutes] = time.split(':').map(Number);
  if (minutesIntoDayIn(timezone, stored) === hours * 60 + minutes) {
    return new Date(stored).toISOString();
  }
  return zonedDateTime(
    localDateIn(timezone, stored),
    time,
    timezone
  ).toISOString();
}

/**
 * The instants a journal starts and ends.
 *
 * A timed event's clock times only mean something in the zone its row records,
 * on the days its range names in that zone. Without both, the stored range is
 * the best answer there is.
 */
function eventInstants(
  range: EventDateRange,
  calendarInfo: CalendarInfoData | undefined
): { startAt: string; endAt: string } {
  const storedStart = new Date(range.start).toISOString();
  const storedEnd = new Date(range.end).toISOString();
  const timezone = calendarInfo?.timezone;
  const startTime = calendarInfo?.start_time;
  if (calendarInfo?.is_all_day !== false || !timezone || !startTime) {
    return { startAt: storedStart, endAt: storedEnd };
  }

  const startAt = boundAt(range.start, startTime, timezone);
  const endTime = calendarInfo.end_time;
  const endAt = endTime ? boundAt(range.end, endTime, timezone) : startAt;
  return { startAt, endAt };
}

/**
 * Convert a DisplayJournal into a CalendarEvent for calendar views.
 */
export function toCalendarEvent(journal: DisplayJournal): CalendarEvent {
  const calendarInfo = getCalendarInfo(journal);

  const isAllDay = calendarInfo?.is_all_day ?? true;
  const startTime = formatTimeShort(calendarInfo?.start_time);
  const endTime = formatTimeShort(calendarInfo?.end_time);
  const eventState = calendarInfo?.event_state;
  const isCancelled = eventState === EventState.CANCELLED;

  // Extract the date portions from the event_date_range
  const dateStr = journal.event_date_range.start;
  const endDateStr = journal.event_date_range.end;
  const localDate = format(parseISO(dateStr), 'yyyy-MM-dd');
  const localEndDate = format(parseISO(endDateStr), 'yyyy-MM-dd');
  const isMultiDay = localDate !== localEndDate;

  return {
    id: journal.id,
    title: journal.title,
    date: localDate,
    endDate: localEndDate,
    isMultiDay,
    startTime,
    endTime,
    isAllDay,
    ...eventInstants(journal.event_date_range, calendarInfo),
    timeZone: calendarInfo?.timezone ?? null,
    calendarColor: journal.calendar?.color || DEFAULT_CALENDAR_COLOR,
    calendarName: journal.calendar?.name,
    eventState,
    isCancelled,
    journalTypes: journal.types,
    hasPendingReviews: journal.has_pending_reviews ?? false,
    isSyncedToGoogle: journal.calendar?.is_synced_to_google ?? false,
  };
}

/**
 * Batch conversion of DisplayJournals to CalendarEvents.
 */
export function toCalendarEvents(journals: DisplayJournal[]): CalendarEvent[] {
  return journals.map(toCalendarEvent);
}

/**
 * Group calendar events into date buckets keyed by YYYY-MM-DD.
 * Events are placed in the bucket matching their `date` field.
 */
export function groupEventsByDate(
  events: CalendarEvent[]
): Record<string, CalendarEvent[]> {
  const grouped: Record<string, CalendarEvent[]> = {};

  for (const event of events) {
    if (event.isMultiDay && event.endDate && event.endDate !== event.date) {
      // Multiday events: place into every date bucket they span
      const days = eachDayOfInterval({
        start: parseISO(event.date),
        end: parseISO(event.endDate),
      });
      for (const day of days) {
        const dayKey = format(day, 'yyyy-MM-dd');
        if (!grouped[dayKey]) {
          grouped[dayKey] = [];
        }
        grouped[dayKey].push(event);
      }
    } else {
      // Single-day events: place into their date bucket
      if (!grouped[event.date]) {
        grouped[event.date] = [];
      }
      grouped[event.date].push(event);
    }
  }

  return grouped;
}

/**
 * Get the date range (YYYY-MM-DD strings) for a calendar month.
 * @param year - Full year (e.g. 2026)
 * @param month - 0-indexed month (0 = January, 11 = December)
 */
export function getMonthDateRange(
  year: number,
  month: number
): { start: string; end: string } {
  const monthStart = startOfMonth(new Date(year, month, 1));
  const monthEnd = endOfMonth(new Date(year, month, 1));

  const gridStart = startOfWeek(monthStart, { weekStartsOn: 1 });
  const gridEnd = endOfWeek(monthEnd, { weekStartsOn: 1 });

  return {
    start: format(gridStart, 'yyyy-MM-dd'),
    end: format(gridEnd, 'yyyy-MM-dd'),
  };
}

/**
 * Get the date range for an agenda view centered on an anchor date.
 * @param anchorDate - The center date for the agenda window
 * @param daysForward - Number of days to include after the anchor
 * @param daysBack - Number of days to include before the anchor
 */
export function getAgendaDateRange(
  anchorDate: Date,
  daysForward: number,
  daysBack: number
): { start: string; end: string } {
  const start = subDays(anchorDate, daysBack);
  const end = addDays(anchorDate, daysForward);

  return {
    start: format(start, 'yyyy-MM-dd'),
    end: format(end, 'yyyy-MM-dd'),
  };
}

/**
 * Get the date range for a calendar week view (Mon-Sun).
 * @param date - Any date within the target week
 */
export function getWeekDateRange(date: Date): { start: string; end: string } {
  const start = startOfWeek(date, { weekStartsOn: 1 });
  const end = endOfWeek(date, { weekStartsOn: 1 });

  return {
    start: format(start, 'yyyy-MM-dd'),
    end: format(end, 'yyyy-MM-dd'),
  };
}

/**
 * The range to fetch for the week containing `date`. The grid places events
 * in the user's zone, and an event's stored date bound is midnight in its own
 * zone, up to a day before its clock time. Zones span 26 hours, so an event
 * drawn on Monday can be stored two days earlier; one drawn on Sunday is
 * stored no later than a day after it.
 */
export function getWeekFetchRange(date: Date): { start: string; end: string } {
  const week = getWeekDateRange(date);
  return {
    start: format(subDays(parseISO(week.start), 2), 'yyyy-MM-dd'),
    end: format(addDays(parseISO(week.end), 1), 'yyyy-MM-dd'),
  };
}

/**
 * Get the date range for a single day view.
 * @param date - The target date
 */
export function getDayDateRange(date: Date): { start: string; end: string } {
  const dateStr = format(date, 'yyyy-MM-dd');
  return {
    start: dateStr,
    end: dateStr,
  };
}
