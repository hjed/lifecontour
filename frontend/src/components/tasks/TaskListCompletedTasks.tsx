'use client';

import { useId, useRef, useState, type MouseEvent } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible';
import { Skeleton } from '@/components/ui/skeleton';
import { useFocusAfterRead } from '@/hooks/useFocusAfterRead';
import { useRowFocusHandOff } from '@/hooks/useRowFocusHandOff';
import { useTaskListCompletedTasks } from '@/lib/api/list-tasks';
import { isListTask, type ListTaskReadResource } from '@/types/tasks';
import { TaskRow } from './TaskRow';

interface TaskListCompletedTasksProps {
  readonly listId: string;
  /** The list is archived: its closed tasks cannot be reopened. */
  readonly readOnly?: boolean;
}

const LOADING_ROWS = 2;

/** Each task once, first sighting kept, should two pages overlap. */
function uniqueById(
  tasks: readonly ListTaskReadResource[]
): ListTaskReadResource[] {
  const seen = new Set<string>();
  return tasks.filter(task => !seen.has(task.id) && !!seen.add(task.id));
}

export function TaskListCompletedTasks({
  listId,
  readOnly = false,
}: TaskListCompletedTasksProps) {
  const [isOpen, setIsOpen] = useState(false);
  const triggerId = useId();
  const list = useRef<HTMLUListElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const completed = useTaskListCompletedTasks(listId);

  const pages = completed.data?.pages;
  const tasks = uniqueById(
    pages?.flatMap(page => page.data).filter(isListTask) ?? []
  );
  const latest = pages?.[pages.length - 1]?.meta;
  const total = latest?.total_count;
  const perPage = latest?.per_page ?? 0;
  // A page fetched while a refetch is out would cancel that refetch and land
  // on the stale pages, so both wait for any read in flight.
  const reading = completed.isFetching;
  const { onFocus, onBlur } = useRowFocusHandOff(tasks, list, trigger);
  const focusAfterRead = useFocusAfterRead(tasks, reading, list, trigger);

  const accessibleName =
    total === undefined ? 'Completed tasks' : `Completed tasks, ${total}`;
  const remaining = total === undefined ? 0 : total - tasks.length;

  const showMore = (event: MouseEvent<HTMLButtonElement>) => {
    if (reading) return;
    focusAfterRead(event.currentTarget, tasks[tasks.length - 1]?.id ?? null);
    void completed.fetchNextPage();
  };
  const tryAgain = (event: MouseEvent<HTMLButtonElement>) => {
    if (reading) return;
    focusAfterRead(event.currentTarget, null);
    void completed.refetch();
  };

  return (
    <Collapsible open={isOpen} onOpenChange={setIsOpen} asChild>
      <section onFocus={onFocus} onBlur={onBlur}>
        <h2>
          <CollapsibleTrigger asChild>
            <Button
              ref={trigger}
              id={triggerId}
              type='button'
              variant='ghost'
              aria-label={accessibleName}
              className='text-muted-foreground h-10 gap-2 px-1 font-semibold max-sm:min-h-11'
            >
              {isOpen ? (
                <ChevronDown aria-hidden='true' className='size-4' />
              ) : (
                <ChevronRight aria-hidden='true' className='size-4' />
              )}
              Completed{total === undefined ? '' : ` · ${total}`}
            </Button>
          </CollapsibleTrigger>
        </h2>
        <CollapsibleContent role='region' aria-labelledby={triggerId}>
          {completed.isPending ? (
            <div
              role='status'
              aria-busy='true'
              aria-label='Loading completed tasks'
              className='space-y-2 py-2'
            >
              {Array.from({ length: LOADING_ROWS }, (_, index) => (
                <Skeleton key={index} className='h-12 w-full' />
              ))}
            </div>
          ) : !pages ? (
            <Alert variant='destructive' className='my-2'>
              <AlertDescription className='flex flex-wrap items-center gap-2'>
                Couldn&apos;t load the completed tasks.
                <Button
                  type='button'
                  variant='outline'
                  size='sm'
                  aria-disabled={reading || undefined}
                  aria-busy={reading}
                  onClick={tryAgain}
                  className='max-sm:min-h-11'
                >
                  Try again
                </Button>
              </AlertDescription>
            </Alert>
          ) : tasks.length === 0 ? (
            <p className='text-muted-foreground py-4 text-sm'>
              No completed tasks yet.
            </p>
          ) : (
            <ul ref={list}>
              {tasks.map(task => (
                <TaskRow key={task.id} task={task} readOnly={readOnly} />
              ))}
            </ul>
          )}
          {completed.isFetchNextPageError && (
            <p role='alert' className='text-destructive pt-2 text-sm'>
              Couldn&apos;t load more completed tasks.
            </p>
          )}
          {completed.hasNextPage && (
            <Button
              type='button'
              variant='link'
              aria-disabled={reading || undefined}
              aria-busy={reading}
              onClick={showMore}
              className='mt-2 px-1 max-sm:min-h-11'
            >
              {remaining > 0
                ? `Show ${Math.min(perPage, remaining)} more`
                : 'Show more'}
            </Button>
          )}
        </CollapsibleContent>
      </section>
    </Collapsible>
  );
}
