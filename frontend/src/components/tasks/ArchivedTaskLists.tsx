'use client';

import { useId, useRef, useState, type MouseEvent } from 'react';
import { Search } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { useDebounce } from '@/hooks/useDebounce';
import { useFocusAfterRead } from '@/hooks/useFocusAfterRead';
import { useRowFocusHandOff, type RowFocus } from '@/hooks/useRowFocusHandOff';
import { useUserTimezone } from '@/lib/api/settings';
import {
  ARCHIVED_LISTS_PAGE_SIZE,
  useArchivedTaskLists,
} from '@/lib/api/task-lists';
import {
  archivedListNote,
  archivedListsSummary,
  groupByArchivedMonth,
  type ArchivedMonthGroup,
} from '@/lib/archived-task-lists';
import type { ArchivedTaskListSummaryResource } from '@/types/task-lists';
import { ArchivedTaskListRow } from './ArchivedTaskListRow';
import { TaskListBreadcrumb } from './TaskListBreadcrumb';

const FILTER_DEBOUNCE_MS = 300;
const LOADING_ROWS = 3;
const LIST_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-list-id',
  target: 'button',
};

/** Each list once, first sighting kept, should two pages overlap. */
function uniqueById(
  lists: readonly ArchivedTaskListSummaryResource[]
): ArchivedTaskListSummaryResource[] {
  const seen = new Set<string>();
  return lists.filter(list => !seen.has(list.id) && !!seen.add(list.id));
}

function ArchivedMonth({
  group,
  timeZone,
  readFailedAt,
}: {
  readonly group: ArchivedMonthGroup;
  readonly timeZone: string;
  readonly readFailedAt: number;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId}>
      <h2
        id={headingId}
        className='text-muted-foreground mb-1 text-sm font-semibold'
      >
        {group.title}
      </h2>
      <ul className='border-border border-t'>
        {group.lists.map(list => (
          <ArchivedTaskListRow
            key={list.id}
            list={list}
            note={archivedListNote(list, timeZone)}
            readFailedAt={readFailedAt}
          />
        ))}
      </ul>
    </section>
  );
}

function ArchivedListsEmpty({ name }: { readonly name: string }) {
  return (
    <div className='rounded-xl border border-dashed px-4 py-12 text-center'>
      {name === '' ? (
        <>
          <p className='text-foreground text-base font-medium'>
            No archived lists
          </p>
          <p className='text-muted-foreground mt-1 text-sm'>
            Lists you archive appear here.
          </p>
        </>
      ) : (
        <p className='text-foreground text-base font-medium wrap-anywhere'>
          No archived lists match “{name}”
        </p>
      )}
    </div>
  );
}

/**
 * The archived lists page: the user's archived lists in month groups, newest
 * first, filtered by name and read a page at a time.
 */
export function ArchivedTaskLists() {
  const [filter, setFilter] = useState('');
  const name = useDebounce(filter, FILTER_DEBOUNCE_MS).trim();
  const archived = useArchivedTaskLists({ name });
  const timeZone = useUserTimezone();

  const pages = archived.data?.pages;
  const lists = uniqueById(pages?.flatMap(page => page.data) ?? []);
  const total = pages?.[pages.length - 1]?.meta.total_count;

  const container = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const handOff = useRowFocusHandOff(lists, container, heading, LIST_ROW_FOCUS);
  const focusAfterRead = useFocusAfterRead(
    lists,
    archived.isFetching,
    container,
    heading,
    LIST_ROW_FOCUS
  );
  const reading = archived.isFetching;
  const readNextPage = (event: MouseEvent<HTMLButtonElement>) => {
    if (reading) return;
    focusAfterRead(event.currentTarget, lists[lists.length - 1]?.id ?? null);
    void archived.fetchNextPage();
  };

  let body;
  if (archived.isPending) {
    body = (
      <div
        role='status'
        aria-busy='true'
        aria-label='Loading archived lists'
        className='space-y-2'
      >
        {Array.from({ length: LOADING_ROWS }, (_, index) => (
          <Skeleton key={index} className='h-14 w-full' />
        ))}
      </div>
    );
  } else if (!pages) {
    body = (
      <Alert variant='destructive'>
        <AlertDescription className='flex flex-wrap items-center gap-3'>
          Couldn&apos;t load your archived lists: {archived.error?.message}
          <Button
            type='button'
            variant='outline'
            size='sm'
            onClick={() => void archived.refetch()}
            className='max-sm:min-h-11'
          >
            Try again
          </Button>
        </AlertDescription>
      </Alert>
    );
  } else if (lists.length === 0) {
    body = <ArchivedListsEmpty name={name} />;
  } else {
    body = (
      <>
        <div
          ref={container}
          onFocus={handOff.onFocus}
          onBlur={handOff.onBlur}
          className='space-y-6'
        >
          {groupByArchivedMonth(lists, timeZone).map(group => (
            <ArchivedMonth
              key={group.key}
              group={group}
              timeZone={timeZone}
              readFailedAt={archived.errorUpdatedAt}
            />
          ))}
        </div>
        {archived.isFetchNextPageError ? (
          <Alert variant='destructive'>
            <AlertDescription className='flex flex-wrap items-center gap-3'>
              Couldn&apos;t load more archived lists: {archived.error?.message}
              <Button
                type='button'
                variant='outline'
                size='sm'
                aria-busy={reading}
                aria-disabled={reading || undefined}
                onClick={readNextPage}
                className='max-sm:min-h-11'
              >
                Try again
              </Button>
            </AlertDescription>
          </Alert>
        ) : (
          archived.hasNextPage &&
          total !== undefined && (
            <Button
              type='button'
              variant='outline'
              aria-busy={reading}
              aria-disabled={reading || undefined}
              onClick={readNextPage}
              className='w-full max-sm:min-h-11'
            >
              Show {Math.min(ARCHIVED_LISTS_PAGE_SIZE, total - lists.length)}{' '}
              more
            </Button>
          )
        )}
      </>
    );
  }

  return (
    <div className='mx-auto max-w-3xl space-y-5'>
      <TaskListBreadcrumb name='Archived lists' />
      <div>
        <h1
          ref={heading}
          tabIndex={-1}
          className='text-2xl font-semibold outline-none'
        >
          Archived lists
        </h1>
        <p
          data-testid='archived-lists-summary'
          aria-live='polite'
          className='text-muted-foreground text-sm'
        >
          {total !== undefined &&
            `${archivedListsSummary(total, name !== '')} `}
          Archived lists are read-only until unarchived.
        </p>
      </div>
      <div role='search' aria-label='Archived lists' className='relative'>
        <Search
          aria-hidden='true'
          className='text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2'
        />
        <Input
          type='search'
          aria-label='Filter archived lists by name'
          placeholder='Filter by name'
          value={filter}
          onChange={event => setFilter(event.target.value)}
          autoComplete='off'
          className='pl-9 max-sm:h-11'
        />
      </div>
      {body}
    </div>
  );
}
