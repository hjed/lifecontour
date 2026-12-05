'use client';

import { useMemo, useState } from 'react';
import type { UniqueIdentifier } from '@dnd-kit/core';
import { useRouter } from 'next/navigation';
import type { Route } from 'next';
import { Plus } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Sortable, SortableContent } from '@/components/ui/sortable';
import { moveToIndex } from '@/lib/api/cached-order';
import { useMoveTaskList, useTaskLists } from '@/lib/api/task-lists';
import { tasksOverviewSummary } from '@/lib/task-display';
import type { TaskListSummaryResource } from '@/types/task-lists';
import { ArchivedTaskListsLink } from './ArchivedTaskListsLink';
import { TaskListCard } from './TaskListCard';
import { TaskListFormDialog } from './TaskListFormDialog';
import { TaskListLinkCard } from './TaskListLinkCard';
import { SortableTaskListItem } from './SortableTaskListItem';
import { useDroppedOrder } from './useDroppedOrder';

const LOADING_CARDS = 4;

const GRID_CLASSES =
  'flex flex-col gap-3 sm:grid sm:grid-cols-[repeat(auto-fill,minmax(min(100%,20rem),1fr))] sm:gap-4';

function TasksOverviewLoading() {
  return (
    <div
      role='status'
      aria-busy='true'
      aria-label='Loading lists'
      className={GRID_CLASSES}
    >
      {Array.from({ length: LOADING_CARDS }, (_, index) => (
        <Skeleton key={index} className='h-18 w-full rounded-xl sm:h-48' />
      ))}
    </div>
  );
}

function TasksOverviewEmpty({ onCreate }: { readonly onCreate: () => void }) {
  return (
    <div className='rounded-xl border border-dashed px-4 py-12 text-center'>
      <p className='text-foreground text-base font-medium'>No lists yet</p>
      <p className='text-muted-foreground mt-1 text-sm'>
        Lists hold tasks that don&apos;t belong to a journal.
      </p>
      <Button type='button' onClick={onCreate} className='mt-4 max-sm:min-h-11'>
        <Plus aria-hidden='true' />
        Create your first list
      </Button>
    </div>
  );
}

function TaskListGrid({
  lists,
}: {
  readonly lists: readonly TaskListSummaryResource[];
}) {
  const move = useMoveTaskList();
  const { shown, hold, release } = useDroppedOrder(lists);
  const value = useMemo(() => [...shown], [shown]);
  const reorderable = shown.length > 1;

  const onMove = ({
    active,
    overIndex,
  }: {
    readonly active: { readonly id: UniqueIdentifier };
    readonly overIndex: number;
  }) => {
    const listId = String(active.id);
    hold(moveToIndex(shown, listId, overIndex).map(list => list.id));
    move.mutate({ listId, index: overIndex }, { onSettled: () => release() });
  };

  return (
    <Sortable
      value={value}
      getItemValue={list => list.id}
      getItemLabel={list => list.attributes.name}
      orientation='mixed'
      onMove={onMove}
    >
      <SortableContent asChild>
        <ul aria-label='Lists' className={GRID_CLASSES}>
          {shown.map(list => (
            <SortableTaskListItem
              key={list.id}
              list={list}
              reorderable={reorderable}
            >
              <div className='h-full max-sm:hidden'>
                <TaskListCard list={list} />
              </div>
              <div className='sm:hidden'>
                <TaskListLinkCard list={list} />
              </div>
            </SortableTaskListItem>
          ))}
        </ul>
      </SortableContent>
    </Sortable>
  );
}

/**
 * The Tasks overview: every active list in the user's order, as a card with
 * tickable previews from `sm` up and as a link row below it, and the way to
 * create a list, then the way to the archived lists.
 */
export function TasksOverview() {
  const router = useRouter();
  const lists = useTaskLists();
  const [formOpen, setFormOpen] = useState(false);
  const openForm = () => setFormOpen(true);

  const form = (
    <TaskListFormDialog
      open={formOpen}
      onOpenChange={setFormOpen}
      subject={{
        kind: 'create',
        onCreated: list => router.push(`/tasks/${list.id}` as Route),
      }}
    />
  );

  if (!lists.data) {
    return (
      <div className='mx-auto max-w-6xl space-y-5'>
        <h1 className='text-2xl font-semibold'>Tasks</h1>
        {lists.error ? (
          <Alert variant='destructive'>
            <AlertDescription className='flex flex-wrap items-center gap-3'>
              Couldn&apos;t load your lists: {lists.error.message}
              <Button
                type='button'
                variant='outline'
                size='sm'
                onClick={() => void lists.refetch()}
                className='max-sm:min-h-11'
              >
                Try again
              </Button>
            </AlertDescription>
          </Alert>
        ) : (
          <TasksOverviewLoading />
        )}
      </div>
    );
  }

  const all = lists.data.data;
  const hasLists = all.length > 0;

  return (
    <div className='mx-auto max-w-6xl space-y-5'>
      <div className='flex flex-wrap items-center gap-x-4 gap-y-1'>
        <h1 className='text-2xl font-semibold'>Tasks</h1>
        {hasLists && (
          <p
            data-testid='tasks-overview-summary'
            className='text-muted-foreground text-sm'
          >
            {tasksOverviewSummary(all)}
          </p>
        )}
        {hasLists && (
          <Button
            type='button'
            data-testid='tasks-overview-new-list'
            onClick={openForm}
            className='ml-auto max-sm:hidden'
          >
            <Plus aria-hidden='true' />
            New list
          </Button>
        )}
      </div>
      {hasLists ? (
        <>
          <TaskListGrid lists={all} />
          <Button
            type='button'
            variant='outline'
            data-testid='tasks-overview-new-list-phone'
            onClick={openForm}
            className='h-12 w-full border-dashed sm:hidden'
          >
            <Plus aria-hidden='true' />
            New list
          </Button>
        </>
      ) : (
        <TasksOverviewEmpty onCreate={openForm} />
      )}
      <ArchivedTaskListsLink />
      {form}
    </div>
  );
}
