'use client';

import { useEffect, useRef, useState } from 'react';
import { Plus } from 'lucide-react';
import { ArchivedTaskListRow } from '@/components/tasks/ArchivedTaskListRow';
import { TaskListFormDialog } from '@/components/tasks/TaskListFormDialog';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useRowFocusHandOff, type RowFocus } from '@/hooks/useRowFocusHandOff';
import { useJournalTaskLists } from '@/lib/api/list-tasks';
import { readOnlyListNote } from '@/lib/journal-task-lists';
import { JournalTaskListCard } from './JournalTaskListCard';
import { LinkTaskListDialog } from './LinkTaskListDialog';

const ARCHIVED_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-list-id',
  target: 'button',
};

interface JournalListsSectionProps {
  /** The journal being viewed. */
  readonly journalId: string;
}

/**
 * The lists associated with a journal: the active ones with their open tasks,
 * then the archived ones as read-only rows.
 */
export function JournalListsSection({ journalId }: JournalListsSectionProps) {
  const { data, errorUpdateCount, errorUpdatedAt } =
    useJournalTaskLists(journalId);
  const lists = data?.data ?? [];
  const active = lists.filter(list => !list.attributes.archived);
  const archived = lists.filter(list => list.attributes.archived);

  const [creating, setCreating] = useState(false);
  const newListButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const archivedRows = useRef<HTMLUListElement>(null);
  const handOff = useRowFocusHandOff(
    archived,
    archivedRows,
    heading,
    ARCHIVED_ROW_FOCUS
  );

  // Not as the list leaves: an open menu holds focus until its own effects are
  // cleaned up, which is before this runs.
  const focusLeftWithList = useRef(false);
  useEffect(() => {
    if (!focusLeftWithList.current) return;
    focusLeftWithList.current = false;
    const focused = document.activeElement;
    if (focused === null || focused === document.body) heading.current?.focus();
  });

  if (!data && errorUpdateCount === 0) return null;

  return (
    <Card data-testid='journal-lists-section'>
      <CardHeader className='flex flex-row flex-wrap items-center justify-between gap-3 space-y-0'>
        <CardTitle ref={heading} tabIndex={-1} className='text-lg outline-none'>
          Lists
        </CardTitle>
        <div className='flex items-center gap-2'>
          <LinkTaskListDialog journalId={journalId} />
          <Button
            ref={newListButton}
            type='button'
            size='sm'
            onClick={() => setCreating(true)}
            className='max-sm:min-h-11'
          >
            <Plus aria-hidden='true' />
            New list
          </Button>
          <TaskListFormDialog
            open={creating}
            onOpenChange={setCreating}
            subject={{ kind: 'create', journalId }}
            returnFocusTo={() => newListButton.current}
          />
        </div>
      </CardHeader>
      <CardContent className='space-y-4'>
        {!data && (
          <p role='status' className='text-muted-foreground text-sm'>
            This journal&rsquo;s lists could not be loaded.
          </p>
        )}
        {data && lists.length === 0 && (
          <p className='text-muted-foreground text-sm'>
            No lists are linked to this journal yet.
          </p>
        )}
        {active.map(list => (
          <JournalTaskListCard
            key={list.id}
            list={list}
            onLeaveWithFocus={() => {
              focusLeftWithList.current = true;
            }}
          />
        ))}
        {archived.length > 0 && (
          <ul
            ref={archivedRows}
            aria-label='Archived lists'
            onFocus={handOff.onFocus}
            onBlur={handOff.onBlur}
            className='rounded-xl border border-dashed px-4 max-sm:px-3 [&>li:last-child]:border-b-0'
          >
            {archived.map(list => (
              <ArchivedTaskListRow
                key={list.id}
                list={list}
                note={readOnlyListNote(list)}
                marked
                readFailedAt={errorUpdatedAt}
              />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
