'use client';

import { useId, useRef } from 'react';
import { Button } from '@/components/ui/button';
import { useRowFocusHandOff } from '@/hooks/useRowFocusHandOff';
import type { ListTaskReadResource } from '@/types/tasks';
import { TaskListAddRow } from './TaskListAddRow';
import { TaskRow } from './TaskRow';

interface TaskListOpenTasksProps {
  readonly listId: string;
  readonly listName: string;
  readonly tasks: readonly ListTaskReadResource[];
}

export function TaskListOpenTasks({
  listId,
  listName,
  tasks,
}: TaskListOpenTasksProps) {
  const headingId = useId();
  const list = useRef<HTMLUListElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const addRowInput = useRef<HTMLInputElement>(null);
  const { onFocus, onBlur } = useRowFocusHandOff(tasks, list, heading);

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
            <TaskRow key={task.id} task={task} />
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
          <Button
            type='button'
            variant='link'
            onClick={() => addRowInput.current?.focus()}
            className='max-sm:min-h-11'
          >
            Add the first task
          </Button>
        </div>
      )}
      <TaskListAddRow
        listId={listId}
        listName={listName}
        inputRef={addRowInput}
      />
    </section>
  );
}
