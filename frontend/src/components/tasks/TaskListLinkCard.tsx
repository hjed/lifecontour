'use client';

import { useId } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { ChevronRight } from 'lucide-react';
import { Skeleton } from '@/components/ui/skeleton';
import { journalRefWording, listCardPreviewNote } from '@/lib/task-display';
import type { TaskListSummaryResource } from '@/types/task-lists';
import type { TaskJournalRef } from '@/types/tasks';
import { TaskIconGlyph } from './TaskIconGlyph';
import {
  useTaskListCardRows,
  type TaskListCardRows,
} from './useTaskListCardRows';

interface TaskListLinkCardProps {
  readonly list: TaskListSummaryResource;
}

const ROW_CLASSES =
  'bg-card text-card-foreground flex min-h-18 items-center gap-3 rounded-lg border px-3 py-2';

function ListIconTile({ list }: TaskListLinkCardProps) {
  const { icon } = list.attributes;
  if (!icon) return null;
  return (
    <span className='bg-muted text-foreground flex size-10 shrink-0 items-center justify-center rounded-lg'>
      <TaskIconGlyph icon={icon} className='size-5' />
    </span>
  );
}

function LinkCardNote({
  rows,
  journal,
  id,
}: {
  readonly rows: Exclude<TaskListCardRows, { state: 'gone' }>;
  readonly journal: TaskJournalRef | null;
  readonly id: string;
}) {
  if (journal) {
    return (
      <span id={id} className='text-muted-foreground block truncate text-sm'>
        {journalRefWording(journal)}
      </span>
    );
  }
  switch (rows.state) {
    case 'loading':
      return (
        <Skeleton
          data-testid='task-list-link-card-note-loading'
          className='mt-1 h-4 w-3/4'
        />
      );
    case 'failed':
      return (
        <span id={id} className='text-muted-foreground block text-sm'>
          Couldn&apos;t load this list&apos;s tasks.
        </span>
      );
    case 'ready':
      return (
        <span id={id} className='text-muted-foreground block truncate text-sm'>
          {listCardPreviewNote(rows.rows)}
        </span>
      );
  }
}

/**
 * A list on a phone's Tasks overview: one link to the list, carrying its
 * count, its overdue line and a one-line note of what is next.
 */
export function TaskListLinkCard({ list }: TaskListLinkCardProps) {
  const rows = useTaskListCardRows(list);
  const ids = useId();
  const nameId = `${ids}-name`;
  const countId = `${ids}-count`;
  const overdueId = `${ids}-overdue`;
  const noteId = `${ids}-note`;
  const testId = `task-list-link-card-${list.id}`;
  const name = (
    <span id={nameId} className='block font-semibold wrap-anywhere'>
      {list.attributes.name}
    </span>
  );

  if (rows.state === 'gone') {
    return (
      <div data-testid={testId} className={ROW_CLASSES}>
        <ListIconTile list={list} />
        <span className='min-w-0 flex-1'>
          {name}
          <span className='text-muted-foreground block text-sm'>
            This list no longer exists.
          </span>
        </span>
      </div>
    );
  }

  const overdueCount = rows.state === 'ready' ? rows.overdueCount : 0;
  const describedBy = [
    countId,
    overdueCount > 0 ? overdueId : null,
    rows.state === 'loading' && !list.attributes.associated_journal
      ? null
      : noteId,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <Link
      href={`/tasks/${list.id}` as Route}
      data-testid={testId}
      aria-labelledby={nameId}
      aria-describedby={describedBy}
      className={`${ROW_CLASSES} hover:bg-accent focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none`}
    >
      <ListIconTile list={list} />
      <span className='min-w-0 flex-1'>
        {name}
        {overdueCount > 0 && (
          <span id={overdueId} className='text-destructive block text-xs'>
            {overdueCount} overdue
          </span>
        )}
        <LinkCardNote
          rows={rows}
          journal={list.attributes.associated_journal}
          id={noteId}
        />
      </span>
      <span aria-hidden='true' className='text-muted-foreground tabular-nums'>
        {rows.openCount}
      </span>
      <span id={countId} className='sr-only'>
        {rows.openCount} open
      </span>
      <ChevronRight
        aria-hidden='true'
        className='text-muted-foreground size-4 shrink-0'
      />
    </Link>
  );
}
