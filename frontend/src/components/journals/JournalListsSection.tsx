'use client';

import { useRef, type ReactNode, type Ref } from 'react';
import { ArchivedTaskListRow } from '@/components/tasks/ArchivedTaskListRow';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useRowFocusHandOff, type RowFocus } from '@/hooks/useRowFocusHandOff';
import { useJournalTaskLists } from '@/lib/api/list-tasks';
import { readOnlyListNote } from '@/lib/journal-task-lists';
import { JournalTaskListCard } from './JournalTaskListCard';

const ARCHIVED_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-list-id',
  target: 'button',
};

interface JournalListsSectionProps {
  /** The journal being viewed. */
  readonly journalId: string;
}

function ListsCard({
  headingRef,
  children,
}: {
  readonly headingRef?: Ref<HTMLHeadingElement>;
  readonly children: ReactNode;
}) {
  return (
    <Card data-testid='journal-lists-section'>
      <CardHeader>
        <CardTitle
          ref={headingRef}
          tabIndex={-1}
          className='text-lg outline-none'
        >
          Lists
        </CardTitle>
      </CardHeader>
      <CardContent className='space-y-4'>{children}</CardContent>
    </Card>
  );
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

  const heading = useRef<HTMLHeadingElement>(null);
  const archivedRows = useRef<HTMLUListElement>(null);
  const handOff = useRowFocusHandOff(
    archived,
    archivedRows,
    heading,
    ARCHIVED_ROW_FOCUS
  );

  if (!data && errorUpdateCount > 0) {
    return (
      <ListsCard>
        <p role='status' className='text-muted-foreground text-sm'>
          This journal&rsquo;s lists could not be loaded.
        </p>
      </ListsCard>
    );
  }

  if (lists.length === 0) return null;

  return (
    <ListsCard headingRef={heading}>
      {active.map(list => (
        <JournalTaskListCard key={list.id} list={list} />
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
    </ListsCard>
  );
}
