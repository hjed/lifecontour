'use client';

import Link from 'next/link';
import type { Route } from 'next';
import { Button } from '@/components/ui/button';
import { useUnarchiveTaskList } from '@/lib/api/task-lists';
import { archivedListNote } from '@/lib/archived-task-lists';
import type { ArchivedTaskListSummaryResource } from '@/types/task-lists';
import { TaskIconGlyph } from './TaskIconGlyph';

interface ArchivedTaskListRowProps {
  readonly list: ArchivedTaskListSummaryResource;
  readonly timeZone: string;
  /** When a read of the archived lists last failed; 0 if none has. */
  readonly readFailedAt: number;
}

/**
 * One archived list: its name, linking to its read-only page, its note, and
 * Unarchive — busy from the press until the list's refetch takes the row away,
 * or until a read after the press fails and leaves the row standing.
 */
export function ArchivedTaskListRow({
  list,
  timeZone,
  readFailedAt,
}: ArchivedTaskListRowProps) {
  const { name, icon } = list.attributes;
  const unarchive = useUnarchiveTaskList();
  const readFailedSincePress = readFailedAt >= unarchive.submittedAt;
  const busy =
    unarchive.isPending || (unarchive.isSuccess && !readFailedSincePress);

  return (
    <li
      data-list-id={list.id}
      className='border-border flex min-h-14 flex-wrap items-center gap-3 border-b py-2'
    >
      {icon && (
        <span
          data-testid='archived-list-icon'
          className='bg-muted text-foreground flex size-9 shrink-0 items-center justify-center rounded-lg'
        >
          <TaskIconGlyph icon={icon} className='size-4' />
        </span>
      )}
      <div className='min-w-0 flex-1 basis-60'>
        <Link
          href={`/tasks/${list.id}` as Route}
          className='text-foreground inline-flex items-center font-medium wrap-anywhere underline-offset-4 hover:underline max-sm:min-h-11'
        >
          {name}
        </Link>
        <p className='text-muted-foreground text-xs'>
          {archivedListNote(list, timeZone)}
        </p>
      </div>
      <Button
        type='button'
        variant='outline'
        size='sm'
        aria-label={`Unarchive ${name}`}
        aria-busy={busy}
        aria-disabled={busy || undefined}
        onClick={() => {
          if (!busy) unarchive.mutate(list.id);
        }}
        className='max-sm:min-h-11'
      >
        Unarchive
      </Button>
    </li>
  );
}
