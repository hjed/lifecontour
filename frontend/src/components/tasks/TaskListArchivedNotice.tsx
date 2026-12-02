'use client';

import { Archive } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useUserTimezone } from '@/lib/api/settings';
import { useUnarchiveTaskList } from '@/lib/api/task-lists';
import { formatIsoDate, localDateIn } from '@/lib/date-utils';

interface TaskListArchivedNoticeProps {
  readonly listId: string;
  /** When the list was archived (ISO instant). */
  readonly archivedAt: string;
}

/**
 * Under an archived list's header: why nothing on the page can be changed,
 * and the way out.
 */
export function TaskListArchivedNotice({
  listId,
  archivedAt,
}: TaskListArchivedNoticeProps) {
  const timeZone = useUserTimezone();
  const unarchive = useUnarchiveTaskList();
  const busy = unarchive.isPending;

  return (
    <div
      data-testid='task-list-archived-notice'
      className='bg-muted/50 border-border flex flex-wrap items-center gap-3 rounded-lg border px-4 py-3 text-sm'
    >
      <Archive
        aria-hidden='true'
        className='text-muted-foreground size-4 shrink-0'
      />
      <p className='min-w-0 flex-1 basis-56'>
        Archived {formatIsoDate(localDateIn(timeZone, archivedAt))}. This list
        is read-only until you unarchive it.
      </p>
      <Button
        type='button'
        variant='outline'
        size='sm'
        aria-busy={busy}
        aria-disabled={busy || undefined}
        onClick={() => {
          if (!busy) unarchive.mutate(listId);
        }}
        className='max-sm:min-h-11'
      >
        Unarchive
      </Button>
    </div>
  );
}
