'use client';

/**
 * The list page header's actions: a menu whose Rename and Change icon open the
 * one list form, starting on the name or on the chosen icon, whose Link to a
 * journal… (Change journal… once linked) opens the journal dialog, also
 * offered as a button beside the menu from `sm` up, whose Archive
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

import { useLayoutEffect, useRef, useState } from 'react';
import { CalendarDays, MoreHorizontal } from 'lucide-react';

import { DeleteTaskListDialog } from './DeleteTaskListDialog';
import {
  TaskListFormDialog,
  type TaskListFormFocus,
} from './TaskListFormDialog';
import { TaskListHistoryDialog } from './TaskListHistoryDialog';
import { TaskListJournalDialog } from './TaskListJournalDialog';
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

/**
 * The header's journal button, from `sm` up. It leaves when the list turns
 * read-only, possibly while focused (a refusal's re-read archiving the list as
 * its dialog closes onto it), so it hands focus on as it goes.
 */
function HeaderJournalButton({
  label,
  onClick,
  handFocusTo,
}: {
  readonly label: string;
  readonly onClick: () => void;
  readonly handFocusTo: () => HTMLElement | null;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const handFocusToRef = useRef(handFocusTo);
  useLayoutEffect(() => {
    handFocusToRef.current = handFocusTo;
  });
  useLayoutEffect(() => {
    const button = ref.current;
    return () => {
      if (button && document.activeElement === button) {
        handFocusToRef.current()?.focus();
      }
    };
  }, []);

  return (
    <Button
      ref={ref}
      variant='outline'
      size='sm'
      className='max-sm:hidden'
      onClick={onClick}
    >
      <CalendarDays aria-hidden='true' />
      {label}
    </Button>
  );
}

export function TaskListActions({
  list,
  readOnly = false,
}: TaskListActionsProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const archive = useArchiveTaskList();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [journalOpen, setJournalOpen] = useState(false);
  const journalAction = list.attributes.associated_journal
    ? 'Change journal'
    : 'Link to a journal';
  const returnFocusToTrigger = () => triggerRef.current;
  const [form, setForm] = useState<{
    open: boolean;
    focus: TaskListFormFocus;
  }>({ open: false, focus: 'name' });

  const openForm = (focus: TaskListFormFocus) => setForm({ open: true, focus });

  // A read-only list unmounts its editing dialogs; closing them too keeps an
  // unarchive from bringing them back.
  const [wasReadOnly, setWasReadOnly] = useState(readOnly);
  if (readOnly !== wasReadOnly) {
    setWasReadOnly(readOnly);
    if (readOnly) {
      setJournalOpen(false);
      setForm(current => ({ ...current, open: false }));
    }
  }

  return (
    <>
      {!readOnly && (
        <HeaderJournalButton
          label={journalAction}
          onClick={() => setJournalOpen(true)}
          handFocusTo={returnFocusToTrigger}
        />
      )}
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
                onSelect={() => setJournalOpen(true)}
              >
                {journalAction}…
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
          returnFocusTo={returnFocusToTrigger}
        />
      )}
      {!readOnly && (
        <TaskListJournalDialog
          list={list}
          open={journalOpen}
          onOpenChange={setJournalOpen}
          returnFocusTo={returnFocusToTrigger}
        />
      )}
      <DeleteTaskListDialog
        list={list}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        returnFocusTo={returnFocusToTrigger}
      />
      <TaskListHistoryDialog
        listId={list.id}
        listName={list.attributes.name}
        open={historyOpen}
        onOpenChange={setHistoryOpen}
        returnFocusTo={returnFocusToTrigger}
      />
    </>
  );
}
