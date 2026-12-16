import {
  toCalendarEvent,
  toCalendarEvents,
  groupEventsByDate,
  getMonthDateRange,
  getAgendaDateRange,
  getWeekDateRange,
  getWeekFetchRange,
  getDayDateRange,
  CalendarEvent,
} from '../calendarEventHelpers';
import { DisplayJournal } from '@/utils/journalTransformers';
import { makeCalendarEvent } from '@/test-utils/calendar-event';
import { JournalType, EventState } from '@/types/journals';

const createMockDisplayJournal = (
  overrides: Partial<DisplayJournal> = {}
): DisplayJournal => ({
  id: '1',
  title: 'Test Journal',
  content: 'Some content',
  event_date_range: {
    start: '2026-04-15T10:00:00',
    end: '2026-04-15T11:00:00',
  },
  types: [JournalType.EVENT],
  tags: [],
  contacts: [],
  calendar: {
    id: 'cal-1',
    name: 'Personal',
    color: '#3b82f6',
  },
  type_data: {
    event: {
      calendar_id: 'cal-1',
      start_time: '10:00:00',
      end_time: '11:00:00',
      is_all_day: false,
      sync_invitees: false,
      private_description: false,
    },
  },
  ...overrides,
});

describe('calendarEventHelpers', () => {
  describe('toCalendarEvent', () => {
    it('extracts correct fields from a DisplayJournal', () => {
      const journal = createMockDisplayJournal();
      const event = toCalendarEvent(journal);

      expect(event.id).toBe('1');
      expect(event.title).toBe('Test Journal');
      expect(event.date).toBe('2026-04-15');
      expect(event.startTime).toBe('10:00');
      expect(event.endTime).toBe('11:00');
      expect(event.isAllDay).toBe(false);
      expect(event.calendarColor).toBe('#3b82f6');
      expect(event.calendarName).toBe('Personal');
      expect(event.isCancelled).toBe(false);
      expect(event.journalTypes).toEqual([JournalType.EVENT]);
      expect(event.hasPendingReviews).toBe(false);
    });

    it('handles journal without calendar (default colour)', () => {
      const journal = createMockDisplayJournal({
        calendar: null,
      });
      const event = toCalendarEvent(journal);

      expect(event.calendarColor).toBe('#6b7280');
      expect(event.calendarName).toBeUndefined();
    });

    it('handles all-day events (no start/end time)', () => {
      const journal = createMockDisplayJournal({
        type_data: {
          event: {
            calendar_id: 'cal-1',
            start_time: null,
            end_time: null,
            is_all_day: true,
            sync_invitees: false,
            private_description: false,
          },
        },
      });
      const event = toCalendarEvent(journal);

      expect(event.isAllDay).toBe(true);
      expect(event.startTime).toBeNull();
      expect(event.endTime).toBeNull();
    });

    it('handles cancelled event state', () => {
      const journal = createMockDisplayJournal({
        type_data: {
          event: {
            calendar_id: 'cal-1',
            start_time: '10:00:00',
            end_time: '11:00:00',
            is_all_day: false,
            sync_invitees: false,
            private_description: false,
            event_state: EventState.CANCELLED,
          },
        },
      });
      const event = toCalendarEvent(journal);

      expect(event.isCancelled).toBe(true);
      expect(event.eventState).toBe(EventState.CANCELLED);
    });

    it('handles journal without event type data', () => {
      const journal = createMockDisplayJournal({
        types: [JournalType.NOTE],
        type_data: {},
      });
      const event = toCalendarEvent(journal);

      expect(event.isAllDay).toBe(true);
      expect(event.startTime).toBeNull();
      expect(event.endTime).toBeNull();
      expect(event.timeZone).toBeNull();
    });

    it('propagates has_pending_reviews flag', () => {
      const journal = createMockDisplayJournal({
        has_pending_reviews: true,
      });
      const event = toCalendarEvent(journal);

      expect(event.hasPendingReviews).toBe(true);
    });
  });

  describe('toCalendarEvent startAt and endAt', () => {
    const SYDNEY = 'Australia/Sydney';
    /** The create form stores Sydney midnight of the 15th. */
    const SYDNEY_15TH = '2026-04-14T14:00:00.000Z';

    it.each([
      {
        name: 'reads an app-created event at its clock time in its own zone',
        range: [SYDNEY_15TH, SYDNEY_15TH],
        times: ['10:00:00', '11:30:00', SYDNEY],
        expected: ['2026-04-15T00:00:00.000Z', '2026-04-15T01:30:00.000Z'],
      },
      {
        name: 'reads an imported event in the zone it records, not the user’s',
        range: ['2025-01-15T05:00:00.000Z', '2025-01-15T05:00:00.000Z'],
        times: ['09:00:00', '10:00:00', 'America/New_York'],
        expected: ['2025-01-15T14:00:00.000Z', '2025-01-15T15:00:00.000Z'],
      },
      {
        name: 'takes the end time on the last day of a multi-day event',
        range: [SYDNEY_15TH, '2026-04-15T14:00:00.000Z'],
        times: ['22:00:00', '02:00:00', SYDNEY],
        expected: ['2026-04-15T12:00:00.000Z', '2026-04-15T16:00:00.000Z'],
      },
      {
        name: 'reads the clock time with the offset in force on a DST day',
        range: ['2026-10-03T14:00:00.000Z', '2026-10-03T14:00:00.000Z'],
        times: ['09:00:00', '10:00:00', SYDNEY],
        expected: ['2026-10-03T22:00:00.000Z', '2026-10-03T23:00:00.000Z'],
      },
      {
        name: 'uses the stored instants for an event with no zone',
        range: ['2026-04-15T00:00:00.000Z', '2026-04-15T01:00:00.000Z'],
        times: ['10:00:00', '11:00:00', null],
        expected: ['2026-04-15T00:00:00.000Z', '2026-04-15T01:00:00.000Z'],
      },
      {
        // The second 01:30 on the day New York's clocks go back.
        name: 'keeps an imported instant in an hour the clocks repeat',
        range: ['2025-11-02T06:30:00.000Z', '2025-11-02T07:00:00.000Z'],
        times: ['01:30:00', '02:00:00', 'America/New_York'],
        expected: ['2025-11-02T06:30:00.000Z', '2025-11-02T07:00:00.000Z'],
      },
      {
        name: 'ends a timed event with no end time where it starts',
        range: [SYDNEY_15TH, SYDNEY_15TH],
        times: ['10:00:00', null, SYDNEY],
        expected: ['2026-04-15T00:00:00.000Z', '2026-04-15T00:00:00.000Z'],
      },
    ] as const)('$name', ({ range, times, expected }) => {
      const [start_time, end_time, timezone] = times;
      const event = toCalendarEvent(
        createMockDisplayJournal({
          event_date_range: { start: range[0], end: range[1] },
          type_data: {
            event: {
              calendar_id: 'cal-1',
              is_all_day: false,
              sync_invitees: false,
              private_description: false,
              start_time,
              end_time,
              timezone,
            },
          },
        })
      );

      expect([event.startAt, event.endAt]).toEqual(expected);
    });

    it('uses the stored day bounds for an all-day event', () => {
      const event = toCalendarEvent(
        createMockDisplayJournal({
          event_date_range: {
            start: SYDNEY_15TH,
            end: '2026-04-16T14:00:00.000Z',
          },
          type_data: {
            event: {
              calendar_id: 'cal-1',
              is_all_day: true,
              sync_invitees: false,
              private_description: false,
              start_time: null,
              end_time: null,
              timezone: SYDNEY,
            },
          },
        })
      );

      expect(event.startAt).toBe(SYDNEY_15TH);
      expect(event.endAt).toBe('2026-04-16T14:00:00.000Z');
      expect(event.timeZone).toBe(SYDNEY);
    });
  });

  describe('toCalendarEvents', () => {
    it('converts an array of DisplayJournals to CalendarEvents', () => {
      const journals = [
        createMockDisplayJournal({ id: '1', title: 'First' }),
        createMockDisplayJournal({ id: '2', title: 'Second' }),
      ];

      const events = toCalendarEvents(journals);
      expect(events).toHaveLength(2);
      expect(events[0].id).toBe('1');
      expect(events[1].id).toBe('2');
    });

    it('returns empty array for empty input', () => {
      expect(toCalendarEvents([])).toEqual([]);
    });
  });

  describe('groupEventsByDate', () => {
    it('groups events into correct date buckets', () => {
      const events: CalendarEvent[] = [
        makeCalendarEvent({
          title: 'Event A',
        }),
        makeCalendarEvent({
          id: '2',
          title: 'Event B',
          startTime: '14:00',
          endTime: '15:00',
          calendarColor: '#ef4444',
        }),
        makeCalendarEvent({
          id: '3',
          title: 'Event C',
          date: '2026-04-16',
          endDate: '2026-04-16',
          startTime: null,
          endTime: null,
          isAllDay: true,
        }),
      ];

      const grouped = groupEventsByDate(events);
      expect(Object.keys(grouped)).toHaveLength(2);
      expect(grouped['2026-04-15']).toHaveLength(2);
      expect(grouped['2026-04-16']).toHaveLength(1);
    });

    it('returns empty object for empty input', () => {
      expect(groupEventsByDate([])).toEqual({});
    });
  });

  describe('getMonthDateRange', () => {
    it('returns grid boundaries including adjacent months for April 2026', () => {
      const range = getMonthDateRange(2026, 3); // 0-indexed month
      expect(range.start).toBe('2026-03-30');
      expect(range.end).toBe('2026-05-03');
    });

    it('returns grid boundaries including previous year for January', () => {
      const range = getMonthDateRange(2026, 0);
      expect(range.start).toBe('2025-12-29');
      expect(range.end).toBe('2026-02-01');
    });

    it('handles February in a leap year', () => {
      const range = getMonthDateRange(2028, 1); // 2028 is a leap year
      expect(range.start).toBe('2028-01-31');
      expect(range.end).toBe('2028-03-05');
    });

    it('handles February in a non-leap year', () => {
      const range = getMonthDateRange(2026, 1);
      expect(range.start).toBe('2026-01-26');
      expect(range.end).toBe('2026-03-01');
    });

    it('handles December spilling into next year', () => {
      const range = getMonthDateRange(2026, 11);
      expect(range.start).toBe('2026-11-30');
      expect(range.end).toBe('2027-01-03');
    });
  });

  describe('getAgendaDateRange', () => {
    it('returns correct range from anchor with defaults', () => {
      const anchor = new Date(2026, 3, 15); // April 15, 2026
      const range = getAgendaDateRange(anchor, 30, 14);
      expect(range.start).toBe('2026-04-01');
      expect(range.end).toBe('2026-05-15');
    });

    it('handles start of year', () => {
      const anchor = new Date(2026, 0, 5); // January 5, 2026
      const range = getAgendaDateRange(anchor, 30, 14);
      expect(range.start).toBe('2025-12-22');
      expect(range.end).toBe('2026-02-04');
    });
  });

  describe('getWeekDateRange', () => {
    it('returns Monday to Sunday for a given date', () => {
      const date = new Date(2026, 3, 15); // April 15, 2026 (Wednesday)
      const range = getWeekDateRange(date);
      expect(range.start).toBe('2026-04-13'); // Monday
      expect(range.end).toBe('2026-04-19'); // Sunday
    });

    it('handles a date that falls on a Sunday', () => {
      const date = new Date(2026, 3, 19); // April 19, 2026 (Sunday)
      const range = getWeekDateRange(date);
      // It should still return the Monday of that exact week
      expect(range.start).toBe('2026-04-13'); // Monday
      expect(range.end).toBe('2026-04-19'); // Sunday
    });
  });

  describe('getWeekFetchRange', () => {
    it('widens the week by two days before it and one after', () => {
      const range = getWeekFetchRange(new Date(2026, 3, 15));
      expect(range).toEqual({ start: '2026-04-11', end: '2026-04-20' });
    });

    it('reaches the stored day of an event that lands on Monday across the widest zone gap', () => {
      // 23:30 on Saturday 11 April in Pago Pago (UTC-11) is stored under 11
      // April, and is 00:30 on Monday 13 April in Kiritimati (UTC+14).
      const range = getWeekFetchRange(new Date(2026, 3, 13));
      expect(range.start <= '2026-04-11').toBe(true);
    });
  });

  describe('getDayDateRange', () => {
    it('returns the same start and end day', () => {
      const date = new Date(2026, 3, 15); // April 15, 2026
      const range = getDayDateRange(date);
      expect(range.start).toBe('2026-04-15');
      expect(range.end).toBe('2026-04-15');
    });
  });

  describe('multiday events', () => {
    it('toCalendarEvent sets endDate and isMultiDay for multiday events', () => {
      const journal = createMockDisplayJournal({
        event_date_range: {
          start: '2026-04-15T00:00:00',
          end: '2026-04-17T23:59:59',
        },
        type_data: {
          event: {
            calendar_id: 'cal-1',
            start_time: null,
            end_time: null,
            is_all_day: true,
            sync_invitees: false,
            private_description: false,
          },
        },
      });
      const event = toCalendarEvent(journal);

      expect(event.date).toBe('2026-04-15');
      expect(event.endDate).toBe('2026-04-17');
      expect(event.isMultiDay).toBe(true);
    });

    it('toCalendarEvent marks single-day events as not multiday', () => {
      const journal = createMockDisplayJournal();
      const event = toCalendarEvent(journal);

      expect(event.date).toBe('2026-04-15');
      expect(event.endDate).toBe('2026-04-15');
      expect(event.isMultiDay).toBe(false);
    });

    it('groupEventsByDate places multiday events in every day bucket', () => {
      const multidayEvent = makeCalendarEvent({
        id: '10',
        title: 'Conference',
        endDate: '2026-04-17',
        isMultiDay: true,
        startTime: null,
        endTime: null,
        isAllDay: true,
      });

      const grouped = groupEventsByDate([multidayEvent]);
      expect(Object.keys(grouped).sort()).toEqual([
        '2026-04-15',
        '2026-04-16',
        '2026-04-17',
      ]);
      // Same event should appear in each bucket
      expect(grouped['2026-04-15'][0].id).toBe('10');
      expect(grouped['2026-04-16'][0].id).toBe('10');
      expect(grouped['2026-04-17'][0].id).toBe('10');
    });

    it('groupEventsByDate handles mix of single and multiday events', () => {
      const singleEvent = makeCalendarEvent({
        title: 'Meeting',
        calendarColor: '#ef4444',
      });

      const multidayEvent = makeCalendarEvent({
        id: '2',
        title: 'Trip',
        endDate: '2026-04-16',
        isMultiDay: true,
        startTime: null,
        endTime: null,
        isAllDay: true,
      });

      const grouped = groupEventsByDate([singleEvent, multidayEvent]);
      // April 15 should have both events
      expect(grouped['2026-04-15']).toHaveLength(2);
      // April 16 should only have the multiday event
      expect(grouped['2026-04-16']).toHaveLength(1);
      expect(grouped['2026-04-16'][0].id).toBe('2');
    });
  });
});
