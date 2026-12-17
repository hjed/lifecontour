'use client';

import { useId, useRef } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { TaskIconGlyph } from '@/components/tasks/TaskIconGlyph';
import { TaskListAddRow } from '@/components/tasks/TaskListAddRow';
import { TaskListPreviewRows } from '@/components/tasks/TaskListPreviewRows';
import { journalListSummary } from '@/lib/journal-task-lists';
import type { JournalTaskListResource } from '@/types/task-lists';
import { isListTask } from '@/types/tasks';

const SHOWN_TASKS = 5;

interface JournalTaskListCardProps {
  readonly list: JournalTaskListResource;
}

/** An active list on its journal's page, its first open tasks worked in place. */
export function JournalTaskListCard({ list }: JournalTaskListCardProps) {
  const headingId = useId();
  const nameLink = useRef<HTMLAnchorElement>(null);
  const addInput = useRef<HTMLInputElement>(null);
  const { name, icon, open_tasks } = list.attributes;
  const href = `/tasks/${list.id}` as Route;

  return (
    <article
      aria-labelledby={headingId}
      data-testid={`journal-list-${list.id}`}
      className='flex min-w-0 flex-col gap-3 rounded-xl border p-4 max-sm:p-3'
    >
      <div className='flex items-center gap-3'>
        {icon && (
          <span className='bg-muted text-foreground flex size-10 shrink-0 items-center justify-center rounded-lg'>
            <TaskIconGlyph icon={icon} className='size-5' />
          </span>
        )}
        <div className='min-w-0 flex-1'>
          <h4 id={headingId} className='font-semibold wrap-anywhere'>
            <Link
              ref={nameLink}
              href={href}
              className='inline-flex items-center underline-offset-4 hover:underline max-sm:min-h-11'
            >
              {name}
            </Link>
          </h4>
          <p className='text-muted-foreground text-sm'>
            {journalListSummary(list)}
          </p>
        </div>
        <Link
          href={href}
          className='text-muted-foreground hover:text-foreground inline-flex shrink-0 items-center text-sm underline-offset-4 hover:underline max-sm:min-h-11'
        >
          Open list
          <span className='sr-only'> {name}</span>
        </Link>
      </div>
      <TaskListPreviewRows
        listId={list.id}
        name={name}
        rows={open_tasks.filter(isListTask)}
        limit={SHOWN_TASKS}
        moreWording={more => ({
          shown: `${more} more open ${more === 1 ? 'task' : 'tasks'}`,
          spoken: `on ${name}`,
        })}
        nameLink={nameLink}
        addRow={
          <TaskListAddRow
            listId={list.id}
            listName={name}
            inputRef={addInput}
          />
        }
      />
    </article>
  );
}
