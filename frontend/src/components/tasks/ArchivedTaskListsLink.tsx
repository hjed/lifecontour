'use client';

import Link from 'next/link';
import { Archive, ChevronRight } from 'lucide-react';
import { useArchivedTaskLists } from '@/lib/api/task-lists';

/**
 * The Tasks overview's way to the archived lists page, with how many there
 * are once the archived listing's first page answers — the page's own
 * unfiltered read, so opening it costs nothing more. A count a later read
 * failed to refresh may be stale, so it is left out.
 */
export function ArchivedTaskListsLink() {
  const archived = useArchivedTaskLists();
  const total = archived.isError
    ? undefined
    : archived.data?.pages[0]?.meta.total_count;

  return (
    <Link
      href='/tasks/archived'
      aria-label={
        total === undefined ? 'Archived lists' : `Archived lists, ${total}`
      }
      className='border-border hover:bg-muted/50 text-foreground flex min-h-13 items-center gap-3 rounded-xl border px-4 text-sm font-medium transition-colors'
    >
      <Archive aria-hidden='true' className='text-muted-foreground size-4' />
      <span>Archived lists</span>
      {total !== undefined && (
        <span className='text-muted-foreground font-normal'>· {total}</span>
      )}
      <ChevronRight
        aria-hidden='true'
        className='text-muted-foreground ml-auto size-4'
      />
    </Link>
  );
}
