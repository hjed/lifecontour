'use client';

import { MoreHorizontal } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useArchiveTaskList, useUpdateTaskList } from '@/lib/api/task-lists';

const ITEM_CLASS = 'max-sm:min-h-11';

interface JournalTaskListMenuProps {
  readonly listId: string;
  readonly name: string;
}

/**
 * What can be done to a list from its journal's page. Each act takes effect at
 * once, and takes the list, and this menu with it, out of the active lists.
 */
export function JournalTaskListMenu({
  listId,
  name,
}: JournalTaskListMenuProps) {
  const update = useUpdateTaskList();
  const archive = useArchiveTaskList();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant='ghost'
          size='icon'
          aria-label={`Actions for ${name}`}
          className='max-sm:size-11'
        >
          <MoreHorizontal aria-hidden='true' />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align='end'>
        <DropdownMenuItem
          className={ITEM_CLASS}
          onSelect={() =>
            update.mutate({ listId, associated_journal_id: null })
          }
        >
          Unlink from this journal
        </DropdownMenuItem>
        <DropdownMenuItem
          className={ITEM_CLASS}
          onSelect={() => archive.mutate(listId)}
        >
          Archive
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
