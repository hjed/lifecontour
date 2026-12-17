/**
 * DashboardListRow — a list surfaced through its journal, as **one** row of
 * the Tasks card (**W34**).
 *
 * The spec's *"a thirty-item packing list costs one row"*: the list's name,
 * the journal it is for and how many of its undated tasks are open, dated on
 * the day the server placed them — the journal's first day, or today while it
 * is under way. The same bordered row and accent bar as `DashboardTaskRow`,
 * coloured by the journal as a task due in it would be.
 */

import Link from 'next/link';
import type { Route } from 'next';
import { CalendarClock } from 'lucide-react';
import {
  surfacedListOf,
  type SurfacedListEntry,
} from '@/lib/dashboard-task-entries';
import {
  dueChipLabel,
  placedDay,
  rowTone,
} from '@/lib/dashboard-tasks-display';
import { cn } from '@/lib/utils';

interface DashboardListRowProps {
  readonly entry: SurfacedListEntry;
  /** The window's first day, `YYYY-MM-DD`, that `days_away` counts from. */
  readonly windowStart: string;
}

export function DashboardListRow({
  entry,
  windowStart,
}: DashboardListRowProps) {
  const { list, journal, daysAway, openCount } = surfacedListOf(entry);
  const placed = { days_away: daysAway };
  const tone = rowTone({ overdue: false, due_journal: journal });

  return (
    <li
      data-testid={`dashboard-list-${list.id}`}
      className='border-border relative overflow-hidden rounded-lg border py-3 pr-3 pl-4 transition-shadow hover:shadow-sm'
    >
      <span
        aria-hidden='true'
        data-testid='dashboard-list-accent'
        className={cn('absolute inset-y-0 left-0 w-1', tone.accent)}
      />

      <div className='flex flex-wrap items-start justify-between gap-x-3 gap-y-1'>
        <Link
          href={`/tasks/${list.id}` as Route}
          className='inline-flex min-w-0 items-center font-medium wrap-anywhere underline-offset-4 hover:underline max-sm:min-h-11'
        >
          {list.name}
        </Link>
        <time
          dateTime={placedDay(placed, windowStart)}
          data-testid='dashboard-list-chip'
          className={cn(
            'flex shrink-0 items-center gap-1 rounded-md border px-2 py-0.5 text-xs',
            tone.chip
          )}
        >
          <CalendarClock className='h-3 w-3' aria-hidden='true' />
          {dueChipLabel(placed, windowStart)}
        </time>
      </div>

      <p
        data-testid='dashboard-list-summary'
        className='text-muted-foreground mt-1 flex flex-wrap items-center gap-x-1 text-sm'
      >
        List for{' '}
        <Link
          href={`/journals/${journal.id}` as Route}
          className='text-foreground inline-flex min-w-0 items-center underline-offset-4 hover:underline max-sm:min-h-11'
        >
          <span className='min-w-0 wrap-anywhere'>{journal.title}</span>
        </Link>{' '}
        · {openCount} open
      </p>
    </li>
  );
}
