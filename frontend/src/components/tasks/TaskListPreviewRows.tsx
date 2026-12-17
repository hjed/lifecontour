'use client';

import { useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { useRowFocusHandOff } from '@/hooks/useRowFocusHandOff';
import type { ListTaskReadResource } from '@/types/tasks';
import { TaskRow } from './TaskRow';

interface TaskListPreviewRowsProps {
  readonly listId: string;
  readonly name: string;
  readonly rows: readonly ListTaskReadResource[];
  /** How many rows to show before the link to the rest. */
  readonly limit: number;
  /** How the link to the rest reads, and what it adds for a screen reader. */
  readonly moreWording: (more: number) => {
    readonly shown: string;
    readonly spoken: string;
  };
  /** The list's name: takes focus when no row is left to. */
  readonly nameLink: RefObject<HTMLAnchorElement | null>;
  /** A row to add a task with, below the tasks shown. */
  readonly addRow?: ReactNode;
}

/**
 * A list's first open tasks where the list is only previewed: each can be
 * worked with in place, and a link leads to the rest.
 */
export function TaskListPreviewRows({
  listId,
  name,
  rows,
  limit,
  moreWording,
  nameLink,
  addRow,
}: TaskListPreviewRowsProps) {
  const list = useRef<HTMLUListElement>(null);
  const shown = rows.slice(0, limit);
  const more = rows.length - shown.length;
  const { onFocus, onBlur } = useRowFocusHandOff(shown, list, nameLink);
  const moreLinkFocused = useRef(false);

  useLayoutEffect(() => {
    if (more > 0 || !moreLinkFocused.current) return;
    moreLinkFocused.current = false;
    const active = document.activeElement;
    if (active !== null && active !== document.body) return;
    const checkboxes =
      list.current?.querySelectorAll<HTMLElement>('[role="checkbox"]') ?? [];
    (checkboxes[checkboxes.length - 1] ?? nameLink.current)?.focus();
  }, [more, nameLink]);

  const wording = moreWording(more);

  return (
    <>
      {rows.length === 0 ? (
        <p className='text-muted-foreground text-sm'>No open tasks</p>
      ) : (
        <ul
          ref={list}
          aria-label={`Open tasks on ${name}`}
          onFocus={onFocus}
          onBlur={onBlur}
        >
          {shown.map(task => (
            <TaskRow key={task.id} task={task} />
          ))}
        </ul>
      )}
      {addRow}
      {more > 0 && (
        <Link
          href={`/tasks/${listId}` as Route}
          onFocus={() => {
            moreLinkFocused.current = true;
          }}
          onBlur={event => {
            if (event.target.isConnected) moreLinkFocused.current = false;
          }}
          className='text-muted-foreground hover:text-foreground inline-flex items-center self-start text-sm underline-offset-4 hover:underline max-sm:min-h-11'
        >
          {wording.shown}
          <span className='sr-only'> {wording.spoken}</span>
        </Link>
      )}
    </>
  );
}
