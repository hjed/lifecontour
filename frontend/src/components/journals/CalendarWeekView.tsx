/**
 * CalendarWeekView — a week time grid: an hour gutter and seven day columns,
 * with timed events placed by time in the user's timezone, overlapping events
 * side by side, and an all-day row above.
 */

'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { addDays, endOfWeek, format, startOfWeek } from 'date-fns';
import { enAU } from 'date-fns/locale';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useUserTimezone } from '@/lib/api/settings';
import { CalendarEvent, getWeekDateRange } from '@/lib/calendarEventHelpers';
import { minutesIntoDayIn, todayIn, zonedCalendarDay } from '@/lib/date-utils';
import { cn } from '@/lib/utils';
import {
  AllDaySpan,
  TimedBlock,
  WeekGridLayout,
  drawnBounds,
  layoutWeekGrid,
} from '@/lib/weekGridLayout';

const MINUTES_IN_DAY = 24 * 60;
const DEFAULT_FIRST_HOUR = 7;
/** Room above the first hour line, so its label is not cut in half. */
const HOUR_LABEL_CLEARANCE_PX = 8;
const MINUTE_MS = 60_000;
const HOURS = Array.from({ length: 24 }, (_, hour) => hour);

interface CalendarWeekViewProps {
  /** The anchor date to determine which week to show */
  readonly anchorDate: Date;
  /** Calendar events to display */
  readonly events: CalendarEvent[];
  /** Callback when week navigation is triggered */
  readonly onWeekChange: (newAnchorDate: Date) => void;
  /** Callback when an empty slot is clicked (e.g. to create a new event) */
  readonly onSlotClick?: (date: string) => void;
  /** Opens Day view on a date (`YYYY-MM-DD`) */
  readonly onOpenDay?: (date: string) => void;
  /** Loading state */
  readonly isLoading?: boolean;
  readonly className?: string;
}

interface WeekDay {
  key: string;
  date: Date;
}

const percent = (part: number, whole: number) => `${(part * 100) / whole}%`;

const clockTime = (minute: number) =>
  `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`;

const columnLabel = (day: Date) =>
  format(day, 'EEEE, MMMM d, yyyy', { locale: enAU });

const eventTint = (color: string) => ({
  backgroundColor: `color-mix(in srgb, ${color} 15%, transparent)`,
  borderColor: `color-mix(in srgb, ${color} 45%, transparent)`,
});

/** An event link's name: what the block shows, and what only its styling says. */
function eventName(event: CalendarEvent, timeRange?: string): string {
  return [
    event.title,
    timeRange,
    event.isCancelled && 'cancelled',
    event.hasPendingReviews && 'needs review',
  ]
    .filter(Boolean)
    .join(', ');
}

function eventCountLabel(count: number): string {
  if (count === 0) return '';
  return `, ${count} event${count === 1 ? '' : 's'}`;
}

/** "13–19 Apr 2026", "27 Apr – 3 May 2026" or "28 Dec 2026 – 3 Jan 2027". */
function compactWeekLabel(start: Date, end: Date): string {
  const endLabel = format(end, 'd MMM yyyy');
  if (start.getFullYear() !== end.getFullYear()) {
    return `${format(start, 'd MMM yyyy')} – ${endLabel}`;
  }
  if (start.getMonth() !== end.getMonth()) {
    return `${format(start, 'd MMM')} – ${endLabel}`;
  }
  return `${format(start, 'd')}–${endLabel}`;
}

function countsByDay(layout: WeekGridLayout): number[] {
  const counts = [...layout.hiddenAllDay];
  for (const span of layout.allDay) {
    for (let day = span.startDay; day <= span.endDay; day++) counts[day]++;
  }
  for (const block of layout.timed) counts[block.dayIndex]++;
  return counts;
}

function firstVisibleMinute(timed: TimedBlock[]): number {
  const earliest = Math.min(
    DEFAULT_FIRST_HOUR * 60,
    ...timed.map(block => block.startMinute)
  );
  return Math.floor(earliest / 60) * 60;
}

export function CalendarWeekView({
  anchorDate,
  events,
  onWeekChange,
  onSlotClick,
  onOpenDay,
  isLoading = false,
  className,
}: CalendarWeekViewProps) {
  const timeZone = useUserTimezone();
  const gridStart = startOfWeek(anchorDate, { weekStartsOn: 1 });
  const gridEnd = endOfWeek(anchorDate, { weekStartsOn: 1 });
  const weekStart = getWeekDateRange(anchorDate).start;
  const days: WeekDay[] = Array.from({ length: 7 }, (_, index) => {
    const date = addDays(gridStart, index);
    return { key: format(date, 'yyyy-MM-dd'), date };
  });
  const now = useNow();
  const today = todayIn(timeZone, now);

  const layout = useMemo(
    () => layoutWeekGrid(events, weekStart, timeZone),
    [events, weekStart, timeZone]
  );
  const dayCounts = countsByDay(layout);
  const scrollMinute = firstVisibleMinute(layout.timed);

  const scrollBoxRef = useRef<HTMLDivElement>(null);
  // The week and the box it was scrolled in: loading swaps the box out.
  const scrolledRef = useRef<{ week: string; box: HTMLElement } | null>(null);
  useLayoutEffect(() => {
    const box = scrollBoxRef.current;
    const scrolled = scrolledRef.current;
    if (!box || (scrolled?.week === weekStart && scrolled.box === box)) return;
    scrolledRef.current = { week: weekStart, box };
    const hourLine = (box.scrollHeight * scrollMinute) / MINUTES_IN_DAY;
    box.scrollTop = Math.max(0, hourLine - HOUR_LABEL_CLEARANCE_PX);
  }, [weekStart, scrollMinute, isLoading]);

  const weekLabel = `${format(gridStart, 'MMM d, yyyy')} - ${format(gridEnd, 'MMM d, yyyy')}`;
  const todayIndex = days.findIndex(day => day.key === today);

  return (
    <div
      className={cn('flex flex-col gap-2', className)}
      data-testid='calendar-week-view'
    >
      <div className='flex items-center gap-1 px-2 md:px-0'>
        <Button
          variant='outline'
          className='h-11 px-3'
          onClick={() => onWeekChange(zonedCalendarDay(new Date(), timeZone))}
        >
          Today
        </Button>
        <Button
          variant='ghost'
          size='icon'
          className='size-11'
          onClick={() => onWeekChange(addDays(anchorDate, -7))}
          aria-label='Previous week'
        >
          <ChevronLeft />
        </Button>
        <h2 className='min-w-0 flex-1 truncate text-center text-base font-semibold md:text-lg'>
          <span className='md:hidden'>
            {compactWeekLabel(gridStart, gridEnd)}
          </span>
          <span className='hidden md:inline'>{weekLabel}</span>
        </h2>
        <Button
          variant='ghost'
          size='icon'
          className='size-11'
          onClick={() => onWeekChange(addDays(anchorDate, 7))}
          aria-label='Next week'
        >
          <ChevronRight />
        </Button>
      </div>

      {isLoading ? (
        <div className='text-muted-foreground py-12 text-center'>
          Loading week...
        </div>
      ) : (
        <div className='[--gutter:2.5rem] [--hour-height:2.25rem] md:[--gutter:3.5rem] md:[--hour-height:3rem]'>
          <WeekDayHeaders days={days} today={today} onOpenDay={onOpenDay} />
          <WeekAllDayRow days={days} layout={layout} onOpenDay={onOpenDay} />
          <div
            ref={scrollBoxRef}
            className='h-[calc(100dvh-28.75rem-env(safe-area-inset-bottom))] min-h-48 [scrollbar-gutter:stable] overflow-y-auto md:h-[40rem]'
            data-testid='week-time-grid'
          >
            <div className='relative flex h-[calc(var(--hour-height)*24)]'>
              <HourGutter />
              <div className='relative grid min-w-0 flex-1 grid-cols-7'>
                {HOURS.slice(1).map(hour => (
                  <div
                    key={hour}
                    aria-hidden='true'
                    className='border-border pointer-events-none absolute inset-x-0 border-t'
                    style={{ top: percent(hour, 24) }}
                  />
                ))}
                {todayIndex !== -1 && (
                  <NowLine
                    dayIndex={todayIndex}
                    minute={minutesIntoDayIn(timeZone, now)}
                  />
                )}
                {days.map((day, index) => (
                  <WeekDayColumn
                    key={day.key}
                    day={day}
                    isToday={day.key === today}
                    blocks={layout.timed.filter(
                      block => block.dayIndex === index
                    )}
                    eventCount={dayCounts[index]}
                    onSlotClick={onSlotClick}
                  />
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function WeekDayHeaders({
  days,
  today,
  onOpenDay,
}: {
  readonly days: WeekDay[];
  readonly today: string;
  readonly onOpenDay?: (date: string) => void;
}) {
  return (
    <div className='border-border grid [scrollbar-gutter:stable] grid-cols-[var(--gutter)_repeat(7,minmax(0,1fr))] overflow-y-hidden border-b'>
      <span />
      {days.map(day => {
        const isToday = day.key === today;
        const className =
          'flex h-12 flex-col items-center justify-center gap-0.5';
        const content = (
          <>
            <span
              className={cn(
                'text-[0.6875rem] leading-3 font-medium',
                isToday ? 'text-primary' : 'text-muted-foreground'
              )}
            >
              {format(day.date, 'EEE', { locale: enAU })}
            </span>
            <span
              className={cn(
                'flex size-6.5 items-center justify-center rounded-full text-sm font-semibold',
                isToday && 'bg-primary text-primary-foreground'
              )}
            >
              {day.date.getDate()}
            </span>
          </>
        );
        if (!onOpenDay) {
          return (
            <div
              key={day.key}
              className={className}
              data-today={isToday || undefined}
            >
              {content}
            </div>
          );
        }
        return (
          <button
            key={day.key}
            type='button'
            className={cn(
              className,
              'hover:bg-muted/50 focus-visible:ring-ring rounded-md outline-none focus-visible:ring-2 focus-visible:ring-inset'
            )}
            data-today={isToday || undefined}
            aria-current={isToday ? 'date' : undefined}
            aria-label={`${format(day.date, 'EEE d', { locale: enAU })}, open ${format(day.date, 'EEEE, MMMM d', { locale: enAU })} in Day view`}
            onClick={() => onOpenDay(day.key)}
          >
            {content}
          </button>
        );
      })}
    </div>
  );
}

function WeekAllDayRow({
  days,
  layout,
  onOpenDay,
}: {
  readonly days: WeekDay[];
  readonly layout: WeekGridLayout;
  readonly onOpenDay?: (date: string) => void;
}) {
  return (
    <div
      className='border-border flex [scrollbar-gutter:stable] overflow-y-hidden border-b'
      data-testid='week-all-day-row'
    >
      <span className='text-muted-foreground w-(--gutter) shrink-0 pt-1 pr-1 text-right text-[0.625rem] leading-3'>
        all day
      </span>
      <div className='relative h-14 min-w-0 flex-1'>
        {layout.allDay.map(span => (
          <AllDayChip key={span.event.id} span={span} />
        ))}
        {days.map((day, index) => {
          const hidden = layout.hiddenAllDay[index];
          if (hidden === 0) return null;
          return (
            <HiddenAllDayCount
              key={day.key}
              day={day}
              dayIndex={index}
              hidden={hidden}
              onOpenDay={onOpenDay}
            />
          );
        })}
      </div>
    </div>
  );
}

function HiddenAllDayCount({
  day,
  dayIndex,
  hidden,
  onOpenDay,
}: {
  readonly day: WeekDay;
  readonly dayIndex: number;
  readonly hidden: number;
  readonly onOpenDay?: (date: string) => void;
}) {
  const position = {
    left: percent(dayIndex, 7),
    width: percent(1, 7),
  };
  const className =
    'text-muted-foreground absolute top-[2.625rem] h-3 text-center text-[0.625rem] leading-3 font-medium';
  if (!onOpenDay) {
    return (
      <span className={className} style={position}>
        +{hidden}
      </span>
    );
  }
  return (
    <button
      type='button'
      className={cn(
        className,
        'hover:text-foreground focus-visible:ring-ring rounded outline-none after:absolute after:inset-x-0 after:top-0 after:-bottom-0.5 focus-visible:ring-2'
      )}
      style={position}
      aria-label={`+${hidden} more all-day event${hidden === 1 ? '' : 's'} on ${format(day.date, 'EEEE, MMMM d', { locale: enAU })}`}
      onClick={() => onOpenDay(day.key)}
    >
      +{hidden}
    </button>
  );
}

function AllDayChip({ span }: { readonly span: AllDaySpan }) {
  const { event } = span;
  return (
    <Link
      href={`/journals/${event.id}` as Route}
      title={event.title}
      aria-label={eventName(event)}
      className={cn(
        'text-foreground focus-visible:ring-ring absolute block h-5 truncate rounded border px-1 text-[0.6875rem] leading-[1.125rem] font-medium outline-none focus-visible:ring-2',
        event.isCancelled && 'text-muted-foreground line-through'
      )}
      style={{
        left: percent(span.startDay, 7),
        width: percent(span.endDay - span.startDay + 1, 7),
        top: `${0.125 + span.row * 1.25}rem`,
        ...eventTint(event.calendarColor),
      }}
    >
      {event.title}
      <ReviewDot event={event} />
    </Link>
  );
}

function ReviewDot({ event }: { readonly event: CalendarEvent }) {
  if (!event.hasPendingReviews) return null;
  return (
    <span
      role='img'
      aria-label='Needs Review'
      data-testid='needs-review-badge'
      className='bg-destructive absolute top-0.5 right-0.5 size-1.5 rounded-full'
    />
  );
}

/** The current time, ticking on each minute boundary. */
function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const tick = () => setNow(new Date());
    let everyMinute: ReturnType<typeof setInterval> | undefined;
    const toNextMinute = setTimeout(
      () => {
        tick();
        everyMinute = setInterval(tick, MINUTE_MS);
      },
      MINUTE_MS - (Date.now() % MINUTE_MS)
    );
    return () => {
      clearTimeout(toNextMinute);
      clearInterval(everyMinute);
    };
  }, []);
  return now;
}

/** A line across today's column at the current time. */
function NowLine({
  dayIndex,
  minute,
}: {
  readonly dayIndex: number;
  readonly minute: number;
}) {
  return (
    <div
      aria-hidden='true'
      data-testid='week-now-line'
      className='bg-destructive before:bg-destructive pointer-events-none absolute z-10 h-0.5 -translate-y-1/2 before:absolute before:top-1/2 before:-left-1 before:size-2 before:-translate-y-1/2 before:rounded-full'
      style={{
        left: percent(dayIndex, 7),
        width: percent(1, 7),
        top: percent(minute, MINUTES_IN_DAY),
      }}
    />
  );
}

function HourGutter() {
  return (
    <div className='relative w-(--gutter) shrink-0' aria-hidden='true'>
      {HOURS.slice(1).map(hour => (
        <span
          key={hour}
          className='text-muted-foreground absolute right-1.5 -translate-y-1/2 text-[0.625rem] leading-3 tabular-nums'
          style={{ top: percent(hour, 24) }}
        >
          {clockTime(hour * 60)}
        </span>
      ))}
    </div>
  );
}

function WeekDayColumn({
  day,
  isToday,
  blocks,
  eventCount,
  onSlotClick,
}: {
  readonly day: WeekDay;
  readonly isToday: boolean;
  readonly blocks: TimedBlock[];
  readonly eventCount: number;
  readonly onSlotClick?: (date: string) => void;
}) {
  return (
    <div
      role='group'
      aria-label={`${columnLabel(day.date)}${eventCountLabel(eventCount)}`}
      data-testid={`day-col-${day.key}`}
      className={cn(
        'border-border relative border-l',
        isToday && 'bg-accent/40'
      )}
    >
      {onSlotClick && (
        <button
          type='button'
          aria-label={`Add event on ${format(day.date, 'EEEE, MMMM d', { locale: enAU })}`}
          data-date-key={day.key}
          className='focus-visible:ring-ring hover:bg-muted/30 absolute inset-0 appearance-none bg-transparent outline-none focus-visible:ring-2 focus-visible:ring-inset'
          onClick={() => onSlotClick(day.key)}
        />
      )}
      {blocks.map(block => (
        <TimedEventBlock key={block.event.id} block={block} />
      ))}
    </div>
  );
}

function TimedEventBlock({ block }: { readonly block: TimedBlock }) {
  const { event } = block;
  const timeRange = `${clockTime(block.startMinute)} to ${clockTime(block.endClockMinute)}`;
  const drawn = drawnBounds(block);
  return (
    <Link
      href={`/journals/${event.id}` as Route}
      aria-label={eventName(event, timeRange)}
      className={cn(
        'text-foreground focus-visible:ring-ring absolute overflow-hidden rounded-[0.3125rem] border px-0.5 py-px text-[0.625rem] leading-3 font-medium [overflow-wrap:anywhere] outline-none focus-visible:ring-2 md:px-1 md:text-xs md:leading-4',
        event.isCancelled && 'text-muted-foreground line-through'
      )}
      style={{
        top: percent(drawn.top, MINUTES_IN_DAY),
        height: percent(drawn.bottom - drawn.top, MINUTES_IN_DAY),
        left: percent(block.lane, block.laneCount),
        width: percent(1, block.laneCount),
        ...eventTint(event.calendarColor),
      }}
    >
      {event.title}
      <ReviewDot event={event} />
    </Link>
  );
}
