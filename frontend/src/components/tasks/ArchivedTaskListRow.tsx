'use client';

import Link from 'next/link';
import type { Route } from 'next';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { useUnarchiveTaskList } from '@/lib/api/task-lists';
import type { TaskListAttributes } from '@/types/task-lists';
import { TaskIconGlyph } from './TaskIconGlyph';

interface ArchivedTaskListRowProps {
  readonly list: {
    readonly id: string;
    readonly attributes: Pick<TaskListAttributes, 'name' | 'icon'>;
  };
  /** The line under the name. */
  readonly note: string;
  /** Says the list is archived, where the page around the row does not. */
  readonly marked?: boolean;
  /** When a read of the lists last failed; 0 if none has. */
  readonly readFailedAt: number;
}

/**
 * One archived list: its name, linking to its read-only page, its note, and
 * Unarchive — busy from the press until the list's refetch takes the row away,
 * or until a read after the press fails and leaves the row standing.
 */
export function ArchivedTaskListRow({
  list,
  note,
  marked = false,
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
        {marked && (
          <Badge variant='outline' className='ml-2 align-middle'>
            Archived
          </Badge>
        )}
        <p className='text-muted-foreground text-xs'>{note}</p>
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
