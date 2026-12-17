/**
 * DashboardListRow — a list surfaced through its journal, as **one** row of
 * the Tasks card (**W34**).
 *
 * The spec's *"a thirty-item packing list costs one row"*: the list's name,
 * the journal it is for and how many of its undated tasks are open, dated on
 * the day the server placed them — the journal's first day, or today while it
 * is under way. The same bordered row and accent bar as `DashboardTaskRow`,
 * coloured by the journal as a task due in it would be.
 *
 * It expands in place to tick tasks off, as the agenda's tomorrow does
 * (**W19**): the first {@link EXPANDED_TASKS}, then a link to the rest on the
 * list. Ticking one off moves the keyboard to its neighbour before the task
 * leaves; ticking off the last hands it to the card through `onEmptied`.
 */

'use client';

import { useId, useRef, useState } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { CalendarClock, ChevronDown, ChevronUp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible';
import { DashboardTaskCheckbox } from './DashboardTaskCheckbox';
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

/** How many of a list's tasks an expanded row shows, as the card shows rows. */
export const EXPANDED_TASKS = 5;

interface DashboardListRowProps {
  readonly entry: SurfacedListEntry;
  /** The window's first day, `YYYY-MM-DD`, that `days_away` counts from. */
  readonly windowStart: string;
  /** Its last task is being ticked off, so the row is about to go. */
  readonly onEmptied: () => void;
}

export function DashboardListRow({
  entry,
  windowStart,
  onEmptied,
}: DashboardListRowProps) {
  const { list, journal, daysAway, openCount } = surfacedListOf(entry);
  const [expanded, setExpanded] = useState(false);
  const nameId = useId();
  const tasksRef = useRef<HTMLUListElement>(null);
  const shown = entry.tasks.slice(0, EXPANDED_TASKS);
  const notShown = openCount - shown.length;

  const focusNeighbourOf = (position: number) => {
    const boxes =
      tasksRef.current?.querySelectorAll<HTMLElement>('[role="checkbox"]');
    const neighbour = boxes?.[position + 1] ?? boxes?.[position - 1];
    if (neighbour) neighbour.focus();
    else onEmptied();
  };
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
          id={nameId}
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

      <Collapsible open={expanded} onOpenChange={setExpanded}>
        <CollapsibleTrigger asChild>
          <Button
            type='button'
            variant='outline'
            size='sm'
            aria-describedby={nameId}
            className='mt-2 max-sm:min-h-11'
          >
            {expanded ? 'Hide' : 'Show'}
            {expanded ? (
              <ChevronUp aria-hidden='true' />
            ) : (
              <ChevronDown aria-hidden='true' />
            )}
          </Button>
        </CollapsibleTrigger>
        <CollapsibleContent className='border-border mt-2 border-t pt-1'>
          <ul ref={tasksRef} data-testid='dashboard-list-tasks'>
            {shown.map((task, position) => (
              <li
                key={task.task_id}
                className='flex min-h-12 items-center gap-3'
              >
                <span className='flex size-6 shrink-0 items-center justify-center'>
                  <DashboardTaskCheckbox
                    taskId={task.task_id}
                    text={task.text}
                    onTicked={() => focusNeighbourOf(position)}
                  />
                </span>
                <span className='min-w-0 text-sm wrap-anywhere'>
                  {task.text}
                </span>
              </li>
            ))}
          </ul>
          {notShown > 0 && (
            <Link
              href={`/tasks/${list.id}` as Route}
              className='text-foreground inline-flex items-center py-1.5 text-sm underline underline-offset-2 max-sm:min-h-11'
            >
              {notShown} more on the list
            </Link>
          )}
        </CollapsibleContent>
      </Collapsible>
    </li>
  );
}
