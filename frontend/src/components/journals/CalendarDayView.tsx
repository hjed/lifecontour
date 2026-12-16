/**
 * CalendarDayView — one day's events, with a strip to move around its week.
 *
 * Events are placed in the user's timezone, split as the week grid splits
 * them: all-day events first, then timed events by the clock.
 */

'use client';

import { useEffect, useId, useMemo, useRef } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { addDays, format, parseISO, startOfWeek } from 'date-fns';
import { enAU } from 'date-fns/locale';
import { ChevronLeft, ChevronRight, Cloud, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useUserTimezone } from '@/lib/api/settings';
import { CalendarEvent } from '@/lib/calendarEventHelpers';
import { todayIn } from '@/lib/date-utils';
import { cn } from '@/lib/utils';
import {
  DayTimedEvent,
  clockTime,
  eventCountsByDay,
  layoutDay,
  layoutWeekGrid,
} from '@/lib/weekGridLayout';
import { JUMP_TITLE_SELECTOR, JumpToDate } from './JumpToDate';

interface CalendarDayViewProps {
  /** The day to show */
  readonly anchorDate: Date;
  /** Calendar events for the day's week, which the strip marks */
  readonly events: CalendarEvent[];
  /** Callback when another day is chosen */
  readonly onDayChange: (newAnchorDate: Date) => void;
  /** Callback to create an event on the day (`YYYY-MM-DD`) */
  readonly onSlotClick?: (date: string) => void;
  /** Loading state */
  readonly isLoading?: boolean;
  /** Focus the day's title on mount, when another view opened this one */
  readonly autoFocusTitle?: boolean;
  readonly className?: string;
}

const TITLE_TEST_ID = 'day-jump-date';

const longDay = (date: Date) => format(date, 'EEEE d MMMM', { locale: enAU });

function countLabel(count: number): string {
  if (count === 0) return '';
  return `, ${count} event${count === 1 ? '' : 's'}`;
}

/** An event card's name: what the card shows, and what only its styling says. */
function eventName(event: CalendarEvent, when: string): string {
  return [
    event.title,
    when,
    event.calendarName,
    event.isCancelled && 'cancelled',
    event.hasPendingReviews && 'needs review',
    event.isSyncedToGoogle && 'synced to Google Calendar',
  ]
    .filter(Boolean)
    .join(', ');
}

export function CalendarDayView({
  anchorDate,
  events,
  onDayChange,
  onSlotClick,
  isLoading = false,
  autoFocusTitle = false,
  className,
}: CalendarDayViewProps) {
  const timeZone = useUserTimezone();
  const dateKey = format(anchorDate, 'yyyy-MM-dd');
  const weekStartDate = startOfWeek(anchorDate, { weekStartsOn: 1 });
  const weekStart = format(weekStartDate, 'yyyy-MM-dd');
  const today = todayIn(timeZone);

  const weekCounts = useMemo(
    () => eventCountsByDay(layoutWeekGrid(events, weekStart, timeZone)),
    [events, weekStart, timeZone]
  );
  const agenda = useMemo(
    () => layoutDay(events, dateKey, timeZone),
    [events, dateKey, timeZone]
  );

  const rootRef = useRef<HTMLDivElement>(null);
  const focusTitleOnMount = useRef(autoFocusTitle);
  useEffect(() => {
    if (!focusTitleOnMount.current) return;
    const titles =
      rootRef.current?.querySelectorAll<HTMLElement>(JUMP_TITLE_SELECTOR);
    // Both titles are rendered and CSS hides one; a hidden one takes no focus.
    for (const title of Array.from(titles ?? [])) {
      title.focus();
      if (document.activeElement === title) return;
    }
  }, []);

  return (
    <div
      ref={rootRef}
      className={cn('flex flex-col gap-3', className)}
      data-testid='calendar-day-view'
    >
      <div className='flex items-center gap-1'>
        <Button
          variant='ghost'
          size='icon'
          className='size-11'
          onClick={() => onDayChange(addDays(anchorDate, -1))}
          aria-label='Previous day'
        >
          <ChevronLeft />
        </Button>
        <JumpToDate
          trigger='title'
          label={longDay(anchorDate)}
          value={dateKey}
          onChange={date => onDayChange(parseISO(date))}
          testIdPrefix={TITLE_TEST_ID}
        />
        <Button
          variant='ghost'
          size='icon'
          className='size-11'
          onClick={() => onDayChange(addDays(anchorDate, 1))}
          aria-label='Next day'
        >
          <ChevronRight />
        </Button>
      </div>

      <WeekStrip
        weekStart={weekStartDate}
        counts={weekCounts}
        selected={dateKey}
        today={today}
        onPick={onDayChange}
      />

      {isLoading ? (
        <p className='text-muted-foreground py-12 text-center'>
          Loading day...
        </p>
      ) : (
        <DaySections allDay={agenda.allDay} timed={agenda.timed} />
      )}

      {onSlotClick && (
        <Button
          variant='outline'
          className='h-11 self-start'
          data-date-key={dateKey}
          aria-label={`Add event on ${format(anchorDate, 'd MMMM', { locale: enAU })}`}
          onClick={() => onSlotClick(dateKey)}
        >
          <Plus data-icon='inline-start' />
          Add event
        </Button>
      )}
    </div>
  );
}

function WeekStrip({
  weekStart,
  counts,
  selected,
  today,
  onPick,
}: {
  readonly weekStart: Date;
  readonly counts: number[];
  readonly selected: string;
  readonly today: string;
  readonly onPick: (date: Date) => void;
}) {
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = addDays(weekStart, index);
    return { key: format(date, 'yyyy-MM-dd'), date, count: counts[index] };
  });

  return (
    <div
      role='group'
      aria-label={`Week of ${format(weekStart, 'd MMMM', { locale: enAU })}`}
      className='border-border grid grid-cols-7 gap-0.5 border-b pb-2'
    >
      {days.map(day => {
        const isSelected = day.key === selected;
        const isToday = day.key === today;
        return (
          <button
            key={day.key}
            type='button'
            aria-pressed={isSelected}
            aria-current={isToday ? 'date' : undefined}
            aria-label={`${longDay(day.date)}${countLabel(day.count)}`}
            data-day={day.key}
            className={cn(
              'focus-visible:ring-ring flex h-13 flex-col items-center justify-center gap-0.5 rounded-xl outline-none focus-visible:ring-2',
              isSelected
                ? 'bg-primary text-primary-foreground'
                : 'hover:bg-muted',
              !isSelected && isToday && 'text-primary ring-primary ring-1'
            )}
            onClick={() => onPick(day.date)}
          >
            <span className='text-[0.6875rem] leading-3.5 font-medium'>
              {format(day.date, 'EEE', { locale: enAU })}
            </span>
            <span className='text-[0.9375rem] leading-5 font-semibold'>
              {day.date.getDate()}
            </span>
            {day.count > 0 ? (
              <span
                aria-hidden='true'
                data-testid='day-has-events'
                className={cn(
                  'size-1 rounded-full',
                  isSelected ? 'bg-primary-foreground' : 'bg-muted-foreground'
                )}
              />
            ) : (
              <span aria-hidden='true' className='size-1' />
            )}
          </button>
        );
      })}
    </div>
  );
}

function DaySections({
  allDay,
  timed,
}: {
  readonly allDay: CalendarEvent[];
  readonly timed: DayTimedEvent[];
}) {
  if (allDay.length === 0 && timed.length === 0) {
    return (
      <p className='text-muted-foreground py-12 text-center'>
        No events on this day
      </p>
    );
  }
  return (
    <div className='flex flex-col gap-4'>
      {allDay.length > 0 && (
        <DaySection title='All day'>
          {allDay.map(event => (
            <EventCard
              key={event.id}
              event={event}
              name={eventName(event, 'all day')}
              time={
                <span
                  className={cn(
                    'text-[0.8125rem] font-semibold',
                    event.isCancelled && 'text-muted-foreground'
                  )}
                >
                  All day
                </span>
              }
            />
          ))}
        </DaySection>
      )}
      {timed.length > 0 && (
        <DaySection title='Timed'>
          {timed.map(({ event, startMinute, endMinute }) => {
            const start = clockTime(startMinute);
            const end =
              event.endAt === event.startAt ? null : clockTime(endMinute);
            return (
              <EventCard
                key={event.id}
                event={event}
                name={eventName(event, end ? `${start} to ${end}` : start)}
                wrapTitle
                time={
                  <span className='flex flex-col tabular-nums'>
                    <span className='text-sm font-semibold'>{start}</span>
                    {end && (
                      <span className='text-muted-foreground text-xs'>
                        {end}
                      </span>
                    )}
                  </span>
                }
              />
            );
          })}
        </DaySection>
      )}
    </div>
  );
}

function DaySection({
  title,
  children,
}: {
  readonly title: string;
  readonly children: React.ReactNode;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className='flex flex-col gap-2'>
      <h2
        id={headingId}
        className='text-muted-foreground text-xs font-semibold tracking-wide uppercase'
      >
        {title}
      </h2>
      <ul className='flex flex-col gap-2'>{children}</ul>
    </section>
  );
}

function EventCard({
  event,
  name,
  time,
  wrapTitle = false,
}: {
  readonly event: CalendarEvent;
  readonly name: string;
  readonly time: React.ReactNode;
  readonly wrapTitle?: boolean;
}) {
  return (
    <li>
      <Link
        href={`/journals/${event.id}` as Route}
        aria-label={name}
        className={cn(
          'bg-card text-card-foreground border-border hover:bg-muted/50 focus-visible:ring-ring relative grid min-h-14 grid-cols-[3.5rem_minmax(0,1fr)] items-center gap-3 rounded-xl border px-3 py-2 outline-none focus-visible:ring-2',
          event.hasPendingReviews && 'pr-5'
        )}
      >
        {time}
        <span className='flex min-w-0 flex-col'>
          <span
            className={cn(
              'font-medium',
              wrapTitle ? 'line-clamp-2 [overflow-wrap:anywhere]' : 'truncate',
              event.isCancelled && 'text-muted-foreground line-through'
            )}
          >
            {event.title}
          </span>
          {(event.calendarName ||
            event.isCancelled ||
            event.isSyncedToGoogle) && (
            <span className='text-muted-foreground flex items-center gap-1.5 text-[0.8125rem] leading-4.5'>
              <span
                aria-hidden='true'
                className='size-2 shrink-0 rounded-full'
                style={{ backgroundColor: event.calendarColor }}
              />
              <span className='truncate'>
                {[event.calendarName, event.isCancelled && 'cancelled']
                  .filter(Boolean)
                  .join(' · ')}
              </span>
              {event.isSyncedToGoogle && (
                <Cloud
                  aria-hidden='true'
                  data-testid='sync-indicator'
                  className='size-3.5 shrink-0'
                />
              )}
            </span>
          )}
        </span>
        {event.hasPendingReviews && (
          <span
            aria-hidden='true'
            data-testid='needs-review-badge'
            className='bg-destructive absolute top-2 right-2 size-2 rounded-full'
          />
        )}
      </Link>
    </li>
  );
}
