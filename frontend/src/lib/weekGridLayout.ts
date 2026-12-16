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
 * Lays out a week of events that starts on the ISO date `weekStart`, reading
 * timed events' instants in `timeZone`.
 *
 * A timed event that stays within one day becomes a block (one ending at
 * exactly midnight ends at 24:00 on its own day). Anything else — all-day
 * events, journals that are not events, a timed event with no start time, and
 * one that crosses midnight — becomes a span in the all-day row. Events
 * outside the week are dropped and spans are clipped to it.
 */
export function layoutWeekGrid(
  events: CalendarEvent[],
  weekStart: string,
  timeZone: string
): WeekGridLayout {
  const dayOf = (instant: string, zone: string) =>
    daysBetween(weekStart, localDateIn(zone, instant));

  const spans: Placed[] = [];
  const blocksByDay = new Map<DayIndex, UnpackedBlock[]>();

  for (const event of events) {
    const isTimed = !event.isAllDay && event.startTime !== null;
    const datesZone = isTimed ? timeZone : (event.timeZone ?? timeZone);
    const startDay = dayOf(event.startAt, datesZone);
    const endDay = dayOf(event.endAt, datesZone);
    const startMinute = minutesIntoDayIn(timeZone, event.startAt);
    const endMinute = minutesIntoDayIn(timeZone, event.endAt);
    const endsOnMidnight = endMinute === 0 && isWholeMinute(event.endAt);
    const endsAtMidnightAfter = endDay === startDay + 1 && endsOnMidnight;

    if (isTimed && (endDay === startDay || endsAtMidnightAfter)) {
      if (!isDayIndex(startDay)) continue;
      const dayBlocks = blocksByDay.get(startDay) ?? [];
      const endClockMinute = endsAtMidnightAfter ? MINUTES_IN_DAY : endMinute;
      dayBlocks.push({
        event,
        dayIndex: startDay,
        startMinute,
        endMinute: wallClockEnd(event, startMinute, endClockMinute),
        endClockMinute,
      });
      blocksByDay.set(startDay, dayBlocks);
      continue;
    }

    const lastDay = isTimed && endsOnMidnight ? endDay - 1 : endDay;
    if (lastDay < 0 || startDay >= DAYS_IN_WEEK) continue;
    spans.push({ event, startDay, endDay: Math.max(lastDay, startDay) });
  }

  const timed = [...blocksByDay.keys()]
    .sort((a, b) => a - b)
    .flatMap(day => packDay(blocksByDay.get(day) ?? []));

  return { ...stackAllDay(spans), timed };
}
