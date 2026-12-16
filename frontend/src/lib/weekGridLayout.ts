/**
 * Where each event goes in the week time grid.
 *
 * A timed event is placed by its instants in the user's zone. An event without
 * a clock time keeps the calendar dates it was written for, read in the zone its
 * row records (the user's when it records none), so a holiday on the 15th stays
 * on the 15th for a user in a zone where its midnight falls on the 14th.
 */

import { CalendarEvent } from '@/lib/calendarEventHelpers';
import { localDateIn, minutesIntoDayIn } from '@/lib/date-utils';

export type DayIndex = 0 | 1 | 2 | 3 | 4 | 5 | 6;

export interface TimedBlock {
  event: CalendarEvent;
  dayIndex: DayIndex;
  startMinute: number;
  /** Where the block is drawn to; across the hour the clocks repeat it keeps the event's length. */
  endMinute: number;
  /** The end the wall clock reads, for labels. */
  endClockMinute: number;
  lane: number;
  laneCount: number;
}

export interface AllDaySpan {
  event: CalendarEvent;
  startDay: DayIndex;
  endDay: DayIndex;
  row: AllDayRow;
}

export interface WeekGridLayout {
  allDay: AllDaySpan[];
  /** How many all-day events each day has beyond the rows shown. */
  hiddenAllDay: number[];
  timed: TimedBlock[];
}

type AllDayRow = 0 | 1;

const DAYS_IN_WEEK = 7;
const MINUTES_IN_DAY = 24 * 60;
const MS_IN_DAY = 24 * 60 * 60 * 1000;
const ALL_DAY_ROWS: readonly AllDayRow[] = [0, 1];
/** Minutes into a day as a 24-hour clock time, `HH:MM`; 1440 is `24:00`. */
export const clockTime = (minute: number) =>
  `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`;

/** The shortest a block is drawn, so it is also the shortest it is packed. */
export const MIN_BLOCK_MINUTES = 30;

interface Placed {
  event: CalendarEvent;
  startDay: number;
  endDay: number;
}

type UnpackedBlock = Omit<TimedBlock, 'lane' | 'laneCount'>;

function isWholeMinute(instant: string): boolean {
  return Date.parse(instant) % 60_000 === 0;
}

function daysBetween(fromIsoDate: string, toIsoDate: string): number {
  return Math.round(
    (Date.parse(`${toIsoDate}T00:00:00Z`) -
      Date.parse(`${fromIsoDate}T00:00:00Z`)) /
      MS_IN_DAY
  );
}

function isDayIndex(day: number): day is DayIndex {
  return Number.isInteger(day) && day >= 0 && day < DAYS_IN_WEEK;
}

function clampToWeek(day: number): DayIndex {
  const clamped = Math.min(Math.max(day, 0), DAYS_IN_WEEK - 1);
  if (!isDayIndex(clamped)) {
    throw new RangeError(`Day ${day} cannot be placed in a week`);
  }
  return clamped;
}

/**
 * Where a block is drawn, in minutes of its day: at least
 * {@link MIN_BLOCK_MINUTES} tall, and moved up from the day's end when that
 * leaves it too little room. Blocks are packed into lanes by these bounds, so
 * none covers another.
 */
export function drawnBounds(block: {
  readonly startMinute: number;
  readonly endMinute: number;
}): { top: number; bottom: number } {
  const length = Math.max(
    block.endMinute - block.startMinute,
    MIN_BLOCK_MINUTES
  );
  const top = Math.min(block.startMinute, MINUTES_IN_DAY - length);
  return { top, bottom: top + length };
}

/**
 * Sorts a day's blocks and lays out each run of overlapping ones side by
 * side: a block takes the first lane free when it starts, and every block in
 * the run shares the run's lane count.
 */
function packDay(blocks: UnpackedBlock[]): TimedBlock[] {
  const sorted = [...blocks].sort(
    (a, b) =>
      drawnBounds(a).top - drawnBounds(b).top ||
      drawnBounds(b).bottom - drawnBounds(a).bottom ||
      a.startMinute - b.startMinute
  );

  const packed: TimedBlock[] = [];
  let run: TimedBlock[] = [];
  let laneEnds: number[] = [];
  let runEnd = -1;

  const closeRun = () => {
    for (const block of run) block.laneCount = laneEnds.length;
    packed.push(...run);
    run = [];
    laneEnds = [];
  };

  for (const block of sorted) {
    const { top, bottom } = drawnBounds(block);
    if (top >= runEnd) closeRun();

    const freeLane = laneEnds.findIndex(end => end <= top);
    const lane = freeLane === -1 ? laneEnds.length : freeLane;
    laneEnds[lane] = bottom;
    runEnd = Math.max(runEnd, bottom);
    run.push({ ...block, lane, laneCount: 0 });
  }
  closeRun();

  return packed;
}

function stackAllDay(spans: Placed[]): Omit<WeekGridLayout, 'timed'> {
  const sorted = [...spans].sort(
    (a, b) =>
      a.startDay - b.startDay || b.endDay - b.startDay - (a.endDay - a.startDay)
  );

  const rowEnds: number[] = ALL_DAY_ROWS.map(() => -1);
  const allDay: AllDaySpan[] = [];
  const hiddenAllDay: number[] = Array.from({ length: DAYS_IN_WEEK }, () => 0);

  for (const span of sorted) {
    const startDay = clampToWeek(span.startDay);
    const endDay = clampToWeek(span.endDay);
    const row = ALL_DAY_ROWS.find(candidate => rowEnds[candidate] < startDay);

    if (row === undefined) {
      for (let day = startDay; day <= endDay; day++) hiddenAllDay[day]++;
      continue;
    }
    rowEnds[row] = endDay;
    allDay.push({ event: span.event, startDay, endDay, row });
  }

  return { allDay, hiddenAllDay };
}

type Placement =
  | {
      kind: 'timed';
      event: CalendarEvent;
      day: number;
      startMinute: number;
      endMinute: number;
      endClockMinute: number;
    }
  | { kind: 'span'; event: CalendarEvent; startDay: number; endDay: number };

/**
 * Where a same-day event ends on its day's wall clock. Across the hour the
 * clocks repeat, the end reads earlier than the start; the event then keeps
 * its real length instead.
 */
function wallClockEnd(
  event: CalendarEvent,
  startMinute: number,
  endMinute: number
): number {
  if (endMinute >= startMinute) return endMinute;
  const lengthMinutes =
    (Date.parse(event.endAt) - Date.parse(event.startAt)) / 60_000;
  return Math.min(startMinute + lengthMinutes, MINUTES_IN_DAY);
}

/**
 * Where one event falls, counting days from the ISO date `origin`. A timed
 * event's instants are read in `timeZone`; an event without a clock time keeps
 * its written dates, read in the zone its row records.
 *
 * A timed event that stays within one day is timed (one ending at exactly
 * midnight ends at 24:00 on its own day). Anything else — all-day events,
 * journals that are not events, a timed event with no start time, and one
 * that crosses midnight — is a span of days.
 */
function placeEvent(
  event: CalendarEvent,
  origin: string,
  timeZone: string
): Placement {
  const isTimed = !event.isAllDay && event.startTime !== null;
  const datesZone = isTimed ? timeZone : (event.timeZone ?? timeZone);
  const dayOf = (instant: string) =>
    daysBetween(origin, localDateIn(datesZone, instant));
  const startDay = dayOf(event.startAt);
  const endDay = dayOf(event.endAt);
  const startMinute = minutesIntoDayIn(timeZone, event.startAt);
  const endMinute = minutesIntoDayIn(timeZone, event.endAt);
  const endsOnMidnight = endMinute === 0 && isWholeMinute(event.endAt);
  const endsAtMidnightAfter = endDay === startDay + 1 && endsOnMidnight;

  if (isTimed && (endDay === startDay || endsAtMidnightAfter)) {
    const endClockMinute = endsAtMidnightAfter ? MINUTES_IN_DAY : endMinute;
    return {
      kind: 'timed',
      event,
      day: startDay,
      startMinute,
      endMinute: wallClockEnd(event, startMinute, endClockMinute),
      endClockMinute,
    };
  }

  const lastDay = isTimed && endsOnMidnight ? endDay - 1 : endDay;
  return {
    kind: 'span',
    event,
    startDay,
    endDay: Math.max(lastDay, startDay),
  };
}

/**
 * Lays out a week of events that starts on the ISO date `weekStart`, with
 * `timeZone` the user's: timed events become blocks, the rest spans in
 * the all-day row (see {@link placeEvent}). Events outside the week are
 * dropped and spans are clipped to it.
 */
export function layoutWeekGrid(
  events: CalendarEvent[],
  weekStart: string,
  timeZone: string
): WeekGridLayout {
  const spans: Placed[] = [];
  const blocksByDay = new Map<DayIndex, UnpackedBlock[]>();

  for (const event of events) {
    const placement = placeEvent(event, weekStart, timeZone);

    if (placement.kind === 'timed') {
      const { day, startMinute, endMinute, endClockMinute } = placement;
      if (!isDayIndex(day)) continue;
      const dayBlocks = blocksByDay.get(day) ?? [];
      dayBlocks.push({
        event,
        dayIndex: day,
        startMinute,
        endMinute,
        endClockMinute,
      });
      blocksByDay.set(day, dayBlocks);
      continue;
    }

    const { startDay, endDay } = placement;
    if (endDay < 0 || startDay >= DAYS_IN_WEEK) continue;
    spans.push({ event, startDay, endDay });
  }

  const timed = [...blocksByDay.keys()]
    .sort((a, b) => a - b)
    .flatMap(day => packDay(blocksByDay.get(day) ?? []));

  return { ...stackAllDay(spans), timed };
}

/** How many events each day of a laid-out week holds, hidden ones included. */
export function eventCountsByDay(layout: WeekGridLayout): number[] {
  const counts = [...layout.hiddenAllDay];
  for (const span of layout.allDay) {
    for (let day = span.startDay; day <= span.endDay; day++) counts[day]++;
  }
  for (const block of layout.timed) counts[block.dayIndex]++;
  return counts;
}

export interface DayTimedEvent {
  event: CalendarEvent;
  startMinute: number;
  /** The end the wall clock reads. */
  endMinute: number;
}

export interface DayAgenda {
  allDay: CalendarEvent[];
  timed: DayTimedEvent[];
}

/**
 * The events on the ISO date `day` in `timeZone`, split as the week grid
 * splits them: spans covering the day are all day, and the day's timed
 * events follow the clock.
 */
export function layoutDay(
  events: CalendarEvent[],
  day: string,
  timeZone: string
): DayAgenda {
  const allDay: CalendarEvent[] = [];
  const timed: DayTimedEvent[] = [];

  for (const event of events) {
    const placement = placeEvent(event, day, timeZone);
    if (placement.kind === 'timed') {
      const { startMinute, endClockMinute } = placement;
      if (placement.day === 0) {
        timed.push({ event, startMinute, endMinute: endClockMinute });
      }
    } else if (placement.startDay <= 0 && placement.endDay >= 0) {
      allDay.push(event);
    }
  }

  timed.sort(
    (a, b) => a.startMinute - b.startMinute || a.endMinute - b.endMinute
  );
  return { allDay, timed };
}
