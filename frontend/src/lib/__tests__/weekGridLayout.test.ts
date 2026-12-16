import { CalendarEvent } from '../calendarEventHelpers';
import { zonedDateTime } from '../date-utils';
import { makeCalendarEvent } from '@/test-utils/calendar-event';
import {
  drawnBounds,
  eventCountsByDay,
  layoutDay,
  layoutWeekGrid,
} from '../weekGridLayout';

const SYDNEY = 'Australia/Sydney';
const NEW_YORK = 'America/New_York';
/** Monday 13 April 2026; Sydney is on +10:00 all week. */
const WEEK_START = '2026-04-13';

const at = (day: string, time: string, zone = SYDNEY) =>
  zonedDateTime(day, time, zone).toISOString();

function makeEvent(
  id: string,
  startAt: string,
  endAt: string,
  overrides: Partial<CalendarEvent> = {}
): CalendarEvent {
  return makeCalendarEvent({
    id,
    title: `Event ${id}`,
    date: startAt.slice(0, 10),
    endDate: endAt.slice(0, 10),
    startTime: '00:00',
    endTime: '00:00',
    startAt,
    endAt,
    ...overrides,
  });
}

function allDayEvent(id: string, firstDay: string, lastDay: string) {
  return makeEvent(id, at(firstDay, '00:00'), at(lastDay, '00:00'), {
    isAllDay: true,
    startTime: null,
    endTime: null,
  });
}

describe('layoutWeekGrid', () => {
  describe('timed events', () => {
    it('places an event in its day column at its wall-clock minutes', () => {
      const event = makeEvent(
        'a',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '10:30')
      );

      const { timed, allDay } = layoutWeekGrid([event], WEEK_START, SYDNEY);

      expect(allDay).toEqual([]);
      expect(timed).toEqual([
        {
          event,
          dayIndex: 2,
          startMinute: 9 * 60,
          endMinute: 10 * 60 + 30,
          endClockMinute: 10 * 60 + 30,
          lane: 0,
          laneCount: 1,
        },
      ]);
    });

    it('places events in the zone it is given, not the browser’s', () => {
      // 09:00 Wednesday in Sydney is 19:00 Tuesday in New York.
      const event = makeEvent(
        'a',
        '2026-04-14T23:00:00.000Z',
        '2026-04-15T00:00:00.000Z'
      );

      const [sydney] = layoutWeekGrid([event], WEEK_START, SYDNEY).timed;
      const [newYork] = layoutWeekGrid([event], WEEK_START, NEW_YORK).timed;

      expect(sydney).toMatchObject({ dayIndex: 2, startMinute: 9 * 60 });
      expect(newYork).toMatchObject({ dayIndex: 1, startMinute: 19 * 60 });
    });

    it('places an event imported in another zone at its instant in the user’s', () => {
      // 09:00 in New York on Tuesday 14 April is 23:00 that day in Sydney.
      const event = makeEvent(
        'ny',
        at('2026-04-14', '09:00', NEW_YORK),
        at('2026-04-14', '10:00', NEW_YORK)
      );

      const [block] = layoutWeekGrid([event], WEEK_START, SYDNEY).timed;

      expect(block).toMatchObject({
        dayIndex: 1,
        startMinute: 23 * 60,
        endMinute: 24 * 60,
      });
    });

    it('reads the wall clock on the day the clocks change', () => {
      // Sydney goes forward at 02:00 on Sunday 4 October 2026.
      const event = makeEvent(
        'dst',
        at('2026-10-04', '09:00'),
        at('2026-10-04', '10:00')
      );

      const [block] = layoutWeekGrid([event], '2026-09-28', SYDNEY).timed;

      expect(block).toMatchObject({
        dayIndex: 6,
        startMinute: 9 * 60,
        endMinute: 10 * 60,
      });
    });

    it('keeps the length of an event across the hour the clocks repeat', () => {
      // Sydney goes back from 03:00 to 02:00 on Sunday 5 April 2026, so this
      // half hour reads 02:45 to 02:15 on the wall clock.
      const event = makeEvent(
        'repeat',
        '2026-04-04T15:45:00.000Z',
        '2026-04-04T16:15:00.000Z'
      );

      const [block] = layoutWeekGrid([event], '2026-03-30', SYDNEY).timed;

      expect(block).toMatchObject({
        dayIndex: 6,
        startMinute: 2 * 60 + 45,
        endMinute: 3 * 60 + 15,
        endClockMinute: 2 * 60 + 15,
      });
    });

    it('cascades overlapping events into lanes sharing one lane count', () => {
      const first = makeEvent(
        'first',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '11:00')
      );
      const second = makeEvent(
        'second',
        at('2026-04-15', '10:00'),
        at('2026-04-15', '12:00')
      );
      const third = makeEvent(
        'third',
        at('2026-04-15', '11:00'),
        at('2026-04-15', '12:30')
      );
      const later = makeEvent(
        'later',
        at('2026-04-15', '14:00'),
        at('2026-04-15', '15:00')
      );

      const { timed } = layoutWeekGrid(
        [later, third, second, first],
        WEEK_START,
        SYDNEY
      );
      const lanes = Object.fromEntries(
        timed.map(block => [block.event.id, [block.lane, block.laneCount]])
      );

      expect(lanes).toEqual({
        first: [0, 2],
        second: [1, 2],
        third: [0, 2],
        later: [0, 1],
      });
    });

    it('packs a short late event by where it is drawn, above the day’s end', () => {
      const late = makeEvent(
        'late',
        at('2026-04-15', '23:00'),
        at('2026-04-15', '23:45')
      );
      // Drawn half an hour tall, so from 23:30: it overlaps the event above.
      const last = makeEvent(
        'last',
        at('2026-04-15', '23:50'),
        at('2026-04-15', '23:55')
      );

      const { timed } = layoutWeekGrid([late, last], WEEK_START, SYDNEY);

      expect(timed.map(block => [block.lane, block.laneCount])).toEqual([
        [0, 2],
        [1, 2],
      ]);
      expect(drawnBounds(timed[1])).toEqual({
        top: 23 * 60 + 30,
        bottom: 24 * 60,
      });
    });

    it('lists late short events in clock order whatever order they arrive in', () => {
      const last = makeEvent(
        'last',
        at('2026-04-15', '23:50'),
        at('2026-04-15', '23:55')
      );
      const earlier = makeEvent(
        'earlier',
        at('2026-04-15', '23:40'),
        at('2026-04-15', '23:45')
      );

      const { timed } = layoutWeekGrid([last, earlier], WEEK_START, SYDNEY);

      expect(timed.map(block => block.event.id)).toEqual(['earlier', 'last']);
    });

    it('gives events with no duration their own lanes', () => {
      const start = at('2026-04-15', '09:00');
      const { timed } = layoutWeekGrid(
        [makeEvent('a', start, start), makeEvent('b', start, start)],
        WEEK_START,
        SYDNEY
      );

      expect(timed.map(block => [block.lane, block.laneCount])).toEqual([
        [0, 2],
        [1, 2],
      ]);
    });

    it('keeps an event ending exactly at midnight on its own day, ending at 24:00', () => {
      const event = makeEvent(
        'late',
        at('2026-04-15', '22:00'),
        at('2026-04-16', '00:00')
      );

      const { timed, allDay } = layoutWeekGrid([event], WEEK_START, SYDNEY);

      expect(allDay).toEqual([]);
      expect(timed[0]).toMatchObject({
        dayIndex: 2,
        startMinute: 22 * 60,
        endMinute: 24 * 60,
        endClockMinute: 24 * 60,
      });
    });

    it('puts an event ending seconds after midnight in the all-day row', () => {
      const event = makeEvent(
        'past-midnight',
        at('2026-04-15', '22:00'),
        new Date(Date.parse(at('2026-04-16', '00:00')) + 30_000).toISOString()
      );

      const { timed, allDay } = layoutWeekGrid([event], WEEK_START, SYDNEY);

      expect(timed).toEqual([]);
      expect(allDay).toEqual([{ event, startDay: 2, endDay: 3, row: 0 }]);
    });

    it('passes the cancelled flag through with the event', () => {
      const event = makeEvent(
        'cancelled',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '10:00'),
        { isCancelled: true }
      );

      const [block] = layoutWeekGrid([event], WEEK_START, SYDNEY).timed;

      expect(block.event.isCancelled).toBe(true);
    });

    it('drops timed events outside the week', () => {
      const { timed } = layoutWeekGrid(
        [
          makeEvent(
            'before',
            at('2026-04-12', '09:00'),
            at('2026-04-12', '10:00')
          ),
          makeEvent(
            'after',
            at('2026-04-20', '09:00'),
            at('2026-04-20', '10:00')
          ),
        ],
        WEEK_START,
        SYDNEY
      );

      expect(timed).toEqual([]);
    });
  });

  describe('all-day row', () => {
    it('spans an all-day event across its days', () => {
      const event = allDayEvent('trip', '2026-04-14', '2026-04-16');

      const { allDay, timed } = layoutWeekGrid([event], WEEK_START, SYDNEY);

      expect(timed).toEqual([]);
      expect(allDay).toEqual([{ event, startDay: 1, endDay: 3, row: 0 }]);
    });

    it('keeps an all-day event on the dates it was written for, whatever the user’s zone', () => {
      // Midnight on Wednesday 15 April in Sydney is still Tuesday in New York.
      const event = makeEvent(
        'holiday',
        at('2026-04-15', '00:00'),
        at('2026-04-15', '23:59'),
        { isAllDay: true, startTime: null, endTime: null, timeZone: SYDNEY }
      );

      const { allDay } = layoutWeekGrid([event], WEEK_START, NEW_YORK);

      expect(allDay).toEqual([{ event, startDay: 2, endDay: 2, row: 0 }]);
    });

    it('keeps an event without a start time on its written date', () => {
      // Midnight on Monday 13 April in Sydney is Sunday, the week before, in New York.
      const event = makeEvent(
        'untimed',
        at('2026-04-13', '00:00'),
        at('2026-04-13', '00:00'),
        { startTime: null, endTime: null, timeZone: SYDNEY }
      );

      const { allDay } = layoutWeekGrid([event], WEEK_START, NEW_YORK);

      expect(allDay).toEqual([{ event, startDay: 0, endDay: 0, row: 0 }]);
    });

    it('reads the dates of an all-day event with no recorded zone in the user’s', () => {
      const event = makeEvent(
        'journal',
        at('2026-04-15', '00:00', NEW_YORK),
        at('2026-04-15', '23:59', NEW_YORK),
        { isAllDay: true, startTime: null, endTime: null, timeZone: null }
      );

      const { allDay } = layoutWeekGrid([event], WEEK_START, NEW_YORK);

      expect(allDay).toEqual([{ event, startDay: 2, endDay: 2, row: 0 }]);
    });

    it('puts a timed event that crosses midnight in the all-day row', () => {
      const event = makeEvent(
        'overnight',
        at('2026-04-15', '22:00'),
        at('2026-04-16', '02:00')
      );

      const { allDay, timed } = layoutWeekGrid([event], WEEK_START, SYDNEY);

      expect(timed).toEqual([]);
      expect(allDay).toEqual([{ event, startDay: 2, endDay: 3, row: 0 }]);
    });

    it('puts a timed event without a start time in the all-day row', () => {
      const event = makeEvent(
        'untimed',
        at('2026-04-15', '00:00'),
        at('2026-04-15', '00:00'),
        { startTime: null, endTime: null }
      );

      const { allDay } = layoutWeekGrid([event], WEEK_START, SYDNEY);

      expect(allDay).toEqual([{ event, startDay: 2, endDay: 2, row: 0 }]);
    });

    it('clips spans to the week and drops those wholly outside it', () => {
      const into = allDayEvent('into', '2026-04-11', '2026-04-14');
      const outOf = allDayEvent('outOf', '2026-04-18', '2026-04-21');
      const before = allDayEvent('before', '2026-04-10', '2026-04-12');

      const { allDay } = layoutWeekGrid(
        [into, outOf, before],
        WEEK_START,
        SYDNEY
      );

      expect(allDay).toEqual([
        { event: into, startDay: 0, endDay: 1, row: 0 },
        { event: outOf, startDay: 5, endDay: 6, row: 0 },
      ]);
    });

    it('stacks overlapping spans, longest first, in at most two rows', () => {
      const single = allDayEvent('single', '2026-04-15', '2026-04-15');
      const long = allDayEvent('long', '2026-04-14', '2026-04-16');
      const other = allDayEvent('other', '2026-04-15', '2026-04-15');
      const hidden = allDayEvent('hidden', '2026-04-15', '2026-04-16');

      const { allDay, hiddenAllDay } = layoutWeekGrid(
        [single, other, hidden, long],
        WEEK_START,
        SYDNEY
      );

      expect(allDay).toEqual([
        { event: long, startDay: 1, endDay: 3, row: 0 },
        { event: hidden, startDay: 2, endDay: 3, row: 1 },
      ]);
      expect(hiddenAllDay).toEqual([0, 0, 2, 0, 0, 0, 0]);
    });

    it('counts a hidden span on every day it covers', () => {
      const events = [
        allDayEvent('a', '2026-04-15', '2026-04-17'),
        allDayEvent('b', '2026-04-15', '2026-04-17'),
        allDayEvent('c', '2026-04-15', '2026-04-17'),
      ];

      const { hiddenAllDay } = layoutWeekGrid(events, WEEK_START, SYDNEY);

      expect(hiddenAllDay).toEqual([0, 0, 1, 1, 1, 0, 0]);
    });
  });
});

describe('eventCountsByDay', () => {
  it('counts every event a day holds, the hidden all-day ones included', () => {
    const layout = layoutWeekGrid(
      [
        allDayEvent('a', '2026-04-13', '2026-04-14'),
        allDayEvent('b', '2026-04-14', '2026-04-14'),
        allDayEvent('c', '2026-04-14', '2026-04-14'),
        makeEvent('d', at('2026-04-14', '09:00'), at('2026-04-14', '10:00')),
      ],
      WEEK_START,
      SYDNEY
    );

    expect(eventCountsByDay(layout)).toEqual([1, 4, 0, 0, 0, 0, 0]);
  });
});

describe('layoutDay', () => {
  const DAY = '2026-04-15';

  it('lists the day’s timed events by the clock in the user’s zone', () => {
    const late = makeEvent('late', at(DAY, '18:00'), at(DAY, '19:00'));
    const early = makeEvent('early', at(DAY, '09:00'), at(DAY, '10:30'));

    expect(layoutDay([late, early], DAY, SYDNEY).timed).toEqual([
      { event: early, startMinute: 9 * 60, endMinute: 10 * 60 + 30 },
      { event: late, startMinute: 18 * 60, endMinute: 19 * 60 },
    ]);
  });

  it('gives the end the wall clock reads across the hour the clocks repeat', () => {
    // Sydney goes back from 03:00 to 02:00 on Sunday 5 April 2026.
    const event = makeEvent(
      'repeat',
      '2026-04-04T15:45:00.000Z',
      '2026-04-04T16:15:00.000Z'
    );

    expect(layoutDay([event], '2026-04-05', SYDNEY).timed).toEqual([
      { event, startMinute: 2 * 60 + 45, endMinute: 2 * 60 + 15 },
    ]);
  });

  it('keeps an event to the day it falls on in the user’s zone', () => {
    const morningInSydney = makeEvent('m', at(DAY, '08:00'), at(DAY, '09:00'));

    expect(layoutDay([morningInSydney], DAY, SYDNEY).timed).toHaveLength(1);
    expect(layoutDay([morningInSydney], DAY, NEW_YORK).timed).toHaveLength(0);
    expect(
      layoutDay([morningInSydney], '2026-04-14', NEW_YORK).timed
    ).toHaveLength(1);
  });

  it('lists all-day events and events crossing midnight under all day', () => {
    const trip = allDayEvent('trip', '2026-04-14', '2026-04-16');
    const overnight = makeEvent(
      'overnight',
      at('2026-04-14', '22:00'),
      at(DAY, '06:00')
    );
    const elsewhere = allDayEvent('elsewhere', '2026-04-17', '2026-04-17');

    expect(layoutDay([trip, overnight, elsewhere], DAY, SYDNEY)).toEqual({
      allDay: [trip, overnight],
      timed: [],
    });
  });

  it('ends a timed event at 24:00 when it ends at the next midnight', () => {
    const evening = makeEvent(
      'evening',
      at(DAY, '22:00'),
      at('2026-04-16', '00:00')
    );

    expect(layoutDay([evening], DAY, SYDNEY).timed).toEqual([
      { event: evening, startMinute: 22 * 60, endMinute: 24 * 60 },
    ]);
  });
});
