'use client';

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type RefObject,
} from 'react';
import { Button } from '@/components/ui/button';
import { useRowFocusHandOff } from '@/hooks/useRowFocusHandOff';
import type { ListTaskReadResource } from '@/types/tasks';
import { TaskListAddRow } from './TaskListAddRow';
import { TaskRow } from './TaskRow';

interface TaskListOpenTasksProps {
  readonly listId: string;
  readonly listName: string;
  readonly tasks: readonly ListTaskReadResource[];
  /** The list is archived: its tasks are shown, and none can be added. */
  readonly readOnly?: boolean;
}

/**
 * Unarchiving from the list's notice takes the notice, and the focus on its
 * button, away; the cursor goes to the add row that has just appeared. Not if
 * the user moved focus away themselves while the list was read-only — a click
 * on blank space, say — rather than losing it with the notice or the window.
 */
function useCursorInAddRowOnceEditable(
  readOnly: boolean,
  addRowInput: RefObject<HTMLInputElement | null>
) {
  const wasReadOnly = useRef(readOnly);
  const userMovedAway = useRef(false);

  useEffect(() => {
    if (!readOnly) return;
    userMovedAway.current = false;
    const onFocusOut = (event: FocusEvent) => {
      const left = event.target;
      const windowLostFocus = document.activeElement === left;
      if (left instanceof Element && left.isConnected && !windowLostFocus) {
        userMovedAway.current = true;
      }
    };
    const onFocusIn = () => {
      userMovedAway.current = false;
    };
    document.addEventListener('focusout', onFocusOut, true);
    document.addEventListener('focusin', onFocusIn, true);
    return () => {
      document.removeEventListener('focusout', onFocusOut, true);
      document.removeEventListener('focusin', onFocusIn, true);
    };
  }, [readOnly]);

  useLayoutEffect(() => {
    const becameEditable = wasReadOnly.current && !readOnly;
    wasReadOnly.current = readOnly;
    if (!becameEditable || userMovedAway.current) return;
    const active = document.activeElement;
    if (active === null || active === document.body) {
      addRowInput.current?.focus();
    }
  }, [readOnly, addRowInput]);
}

export function TaskListOpenTasks({
  listId,
  listName,
  tasks,
  readOnly = false,
}: TaskListOpenTasksProps) {
  const headingId = useId();
  const list = useRef<HTMLUListElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const addRowInput = useRef<HTMLInputElement>(null);
  const { onFocus, onBlur } = useRowFocusHandOff(tasks, list, heading);
  useCursorInAddRowOnceEditable(readOnly, addRowInput);

  return (
    <section
      aria-labelledby={headingId}
      onFocus={onFocus}
      onBlur={onBlur}
      className='border-border border-t'
    >
      <h2
        id={headingId}
        ref={heading}
        tabIndex={-1}
        className='sr-only focus:not-sr-only focus:block focus:py-2 focus:text-sm focus:font-medium'
      >
        Open tasks
      </h2>
      {tasks.length > 0 ? (
        <ul ref={list}>
          {tasks.map(task => (
            <TaskRow key={task.id} task={task} readOnly={readOnly} />
          ))}
        </ul>
      ) : (
        <div
          data-testid='task-list-empty'
          className='text-muted-foreground py-10 text-center text-sm'
        >
          <p className='text-foreground text-base font-medium'>
            No open tasks on this list
          </p>
          {!readOnly && (
            <Button
              type='button'
              variant='link'
              onClick={() => addRowInput.current?.focus()}
              className='max-sm:min-h-11'
            >
              Add the first task
            </Button>
          )}
        </div>
      )}
      {!readOnly && (
        <TaskListAddRow
          listId={listId}
          listName={listName}
          inputRef={addRowInput}
        />
      )}
    </section>
  );
}
