'use client';

import { useId, useRef } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import { TASK_LIST_PREVIEW_SIZE } from '@/lib/task-display';
import type { TaskListSummaryResource } from '@/types/task-lists';
import { JournalRefLink } from './JournalRefLink';
import { TaskIconGlyph } from './TaskIconGlyph';
import { TaskListPreviewRows } from './TaskListPreviewRows';
import { useTaskListCardRows } from './useTaskListCardRows';

interface TaskListCardProps {
  readonly list: TaskListSummaryResource;
}

function TaskListCardLoading({ name }: { readonly name: string }) {
  return (
    <div
      role='status'
      aria-busy='true'
      aria-label={`Loading ${name}'s tasks`}
      className='space-y-2'
    >
      {Array.from({ length: TASK_LIST_PREVIEW_SIZE }, (_, index) => (
        <Skeleton key={index} className='h-10 w-full' />
      ))}
    </div>
  );
}

/**
 * A list on the Tasks overview from `sm` up: its name, its open count, and its
 * first open tasks, which can be ticked where they are.
 */
export function TaskListCard({ list }: TaskListCardProps) {
  const rows = useTaskListCardRows(list);
  const headingId = useId();
  const nameLink = useRef<HTMLAnchorElement>(null);
  const { name, icon, associated_journal } = list.attributes;

  return (
    <article
      aria-labelledby={headingId}
      data-testid={`task-list-card-${list.id}`}
      className='bg-card text-card-foreground flex h-full min-w-0 flex-col gap-3 rounded-xl border p-4'
    >
      <div className='flex items-center gap-3'>
        {icon && (
          <span
            data-testid='task-list-card-icon'
            className='bg-muted text-foreground flex size-10 shrink-0 items-center justify-center rounded-lg'
          >
            <TaskIconGlyph icon={icon} className='size-5' />
          </span>
        )}
        <h2
          id={headingId}
          className='min-w-0 flex-1 text-lg font-semibold wrap-anywhere'
        >
          {rows.state === 'gone' ? (
            name
          ) : (
            <Link
              ref={nameLink}
              href={`/tasks/${list.id}` as Route}
              className='underline-offset-4 hover:underline'
            >
              {name}
            </Link>
          )}
        </h2>
        {rows.state !== 'gone' && (
          <Badge variant='secondary' className='shrink-0'>
            {rows.openCount} open
          </Badge>
        )}
      </div>
      {associated_journal && rows.state !== 'gone' && (
        <JournalRefLink
          journal={associated_journal}
          testId='task-list-card-journal'
        />
      )}
      {rows.state === 'loading' && <TaskListCardLoading name={name} />}
      {rows.state === 'failed' && (
        <p className='text-muted-foreground text-sm'>
          Couldn&apos;t load this list&apos;s tasks.
        </p>
      )}
      {rows.state === 'gone' && (
        <p className='text-muted-foreground text-sm'>
          This list no longer exists.
        </p>
      )}
      {rows.state === 'ready' && (
        <TaskListPreviewRows
          listId={list.id}
          name={name}
          rows={rows.rows}
          limit={TASK_LIST_PREVIEW_SIZE}
          moreWording={more => ({
            shown: `${more} more`,
            spoken: `${more === 1 ? 'task' : 'tasks'} on ${name}`,
          })}
          nameLink={nameLink}
        />
      )}
    </article>
  );
}
