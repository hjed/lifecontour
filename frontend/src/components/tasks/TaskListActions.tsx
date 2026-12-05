'use client';

/**
 * The list page header's actions: a menu whose Rename and Change icon open the
 * one list form, starting on the name or on the chosen icon, whose Archive
 * archives the list at once (the page's archived notice offers the undo),
 * whose Delete… asks first, and whose History opens the list's own history. A read-only (archived) list
 * offers History alone: its history stays readable while nothing else can
 * change.
 *
 * The form, the delete confirmation and the history are siblings of the menu,
 * not inside it, so closing the menu does not unmount them. The confirmation
 * stays mounted when the list turns read-only: a refusal's re-read can archive
 * it while the dialog is open. Each gives focus back to the trigger when it
 * closes: the item that opened it is gone by then.
 */

import { useRef, useState } from 'react';
import { MoreHorizontal } from 'lucide-react';

import { DeleteTaskListDialog } from './DeleteTaskListDialog';
import {
  TaskListFormDialog,
  type TaskListFormFocus,
} from './TaskListFormDialog';
import { TaskListHistoryDialog } from './TaskListHistoryDialog';
import { Button } from '@/components/ui/button';
import { useArchiveTaskList } from '@/lib/api/task-lists';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import type { TaskListResource } from '@/types/task-lists';

interface TaskListActionsProps {
  readonly list: Pick<TaskListResource, 'id' | 'attributes'>;
  /** The list is archived: only its history is offered. */
  readonly readOnly?: boolean;
}

const ITEM_CLASS = 'max-sm:min-h-11';

export function TaskListActions({
  list,
  readOnly = false,
}: TaskListActionsProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const archive = useArchiveTaskList();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const returnFocus = (event: Event) => {
    event.preventDefault();
    triggerRef.current?.focus();
  };
  const [form, setForm] = useState<{
    open: boolean;
    focus: TaskListFormFocus;
  }>({ open: false, focus: 'name' });

  const openForm = (focus: TaskListFormFocus) => setForm({ open: true, focus });

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            ref={triggerRef}
            variant='ghost'
            size='icon'
            aria-label='List actions'
            className='max-sm:size-11'
          >
            <MoreHorizontal aria-hidden='true' />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align='end'>
          {!readOnly && (
            <>
              <DropdownMenuItem
                className={ITEM_CLASS}
                onSelect={() => openForm('name')}
              >
                Rename
              </DropdownMenuItem>
              <DropdownMenuItem
                className={ITEM_CLASS}
                onSelect={() => openForm('icon')}
              >
                Change icon
              </DropdownMenuItem>
              <DropdownMenuItem
                className={ITEM_CLASS}
                onSelect={() => archive.mutate(list.id)}
              >
                Archive
              </DropdownMenuItem>
              <DropdownMenuItem
                className={ITEM_CLASS}
                onSelect={() => setDeleteOpen(true)}
              >
                Delete…
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuItem
            className={ITEM_CLASS}
            onSelect={() => setHistoryOpen(true)}
          >
            History
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {!readOnly && (
        <TaskListFormDialog
          open={form.open}
          onOpenChange={open => setForm(current => ({ ...current, open }))}
          subject={{ kind: 'edit', list }}
          initialFocus={form.focus}
          onCloseAutoFocus={returnFocus}
        />
      )}
      <DeleteTaskListDialog
        list={list}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        onCloseAutoFocus={returnFocus}
      />
      <TaskListHistoryDialog
        listId={list.id}
        listName={list.attributes.name}
        open={historyOpen}
        onOpenChange={setHistoryOpen}
        onCloseAutoFocus={returnFocus}
      />
    </>
  );
}
