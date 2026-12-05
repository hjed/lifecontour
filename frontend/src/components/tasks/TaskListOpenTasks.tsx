'use client';

import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  type RefObject,
} from 'react';
import type { UniqueIdentifier } from '@dnd-kit/core';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Sortable, SortableContent } from '@/components/ui/sortable';
import { useRowFocusHandOff } from '@/hooks/useRowFocusHandOff';
import { useReorderListTask } from '@/lib/api/list-tasks';
import { TASK_LIST_CHANGED } from '@/lib/api/task-lists';
import { TaskApiError } from '@/lib/api/tasks';
import { INFO_MESSAGES } from '@/lib/constants';
import { planTaskDrop } from '@/lib/list-task-order';
import { TaskStatus, type ListTaskReadResource } from '@/types/tasks';
import { taskReorderAnnouncements } from './task-reorder-announcements';
import { TaskListAddRow } from './TaskListAddRow';
import { TaskRow } from './TaskRow';
import { useDroppedOrder } from './useDroppedOrder';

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

function tellIfListChanged(error: unknown) {
  if (error instanceof TaskApiError && error.code === TASK_LIST_CHANGED) {
    toast.info(INFO_MESSAGES.TASK_LIST_CHANGED_WHILE_MOVING);
  }
}

interface SortableTaskRowsProps {
  readonly listId: string;
  /** The rows as shown: in the order the last drop left them. */
  readonly tasks: readonly ListTaskReadResource[];
  readonly listRef: RefObject<HTMLUListElement | null>;
  readonly droppedOrder: Pick<
    ReturnType<typeof useDroppedOrder>,
    'hold' | 'release'
  >;
}

/**
 * The open tasks in the user's order, each moved by its handle or the
 * keyboard. A drop is sent as the open task it now follows; one that leaves
 * it after the same task, having passed only ticked rows, sends nothing.
 */
function SortableTaskRows({
  listId,
  tasks,
  listRef,
  droppedOrder: { hold, release },
}: SortableTaskRowsProps) {
  const reorder = useReorderListTask();
  const openCount = tasks.filter(
    task => task.attributes.status === TaskStatus.NOT_DONE
  ).length;

  const onMove = ({
    active,
    overIndex,
  }: {
    readonly active: { readonly id: UniqueIdentifier };
    readonly overIndex: number;
  }) => {
    const taskId = String(active.id);
    const drop = planTaskDrop(tasks, taskId, overIndex);
    if (!drop.moves) return;
    hold(drop.order);
    // Settled through the promise, not `mutate`'s callbacks, which a newer
    // drop or an unmount would silently drop.
    reorder
      .mutateAsync({ listId, taskId, afterTaskId: drop.afterTaskId })
      .catch(tellIfListChanged)
      .finally(() => release(drop.order));
  };
  const value = useMemo(() => [...tasks], [tasks]);
  const announcements = useMemo(() => taskReorderAnnouncements(tasks), [tasks]);

  return (
    <Sortable
      value={value}
      getItemValue={task => task.id}
      orientation='vertical'
      accessibility={{ announcements }}
      onMove={onMove}
    >
      <SortableContent asChild>
        <ul ref={listRef}>
          {tasks.map(task => (
            <TaskRow
              key={task.id}
              task={task}
              sortable={{
                handle:
                  openCount > 1 &&
                  task.attributes.status === TaskStatus.NOT_DONE,
              }}
            />
          ))}
        </ul>
      </SortableContent>
    </Sortable>
  );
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
  const { shown, hold, release } = useDroppedOrder(tasks);
  const { onFocus, onBlur } = useRowFocusHandOff(shown, list, heading);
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
      {shown.length > 0 && readOnly && (
        <ul ref={list}>
          {shown.map(task => (
            <TaskRow key={task.id} task={task} readOnly />
          ))}
        </ul>
      )}
      {shown.length > 0 && !readOnly && (
        <SortableTaskRows
          listId={listId}
          tasks={shown}
          listRef={list}
          droppedOrder={{ hold, release }}
        />
      )}
      {shown.length === 0 && (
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
