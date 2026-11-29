'use client';

/**
 * The list page header's actions: a menu whose Rename and Change icon open the
 * one list form, starting on the name or on the chosen icon.
 *
 * The form is a sibling of the menu, not inside it, so closing the menu does
 * not unmount it. The form gives focus back to the trigger when it closes: the
 * item that opened it is gone by then.
 */

import { useRef, useState } from 'react';
import { MoreHorizontal } from 'lucide-react';

import {
  TaskListFormDialog,
  type TaskListFormFocus,
} from './TaskListFormDialog';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import type { TaskListResource } from '@/types/task-lists';

interface TaskListActionsProps {
  readonly list: Pick<TaskListResource, 'id' | 'attributes'>;
}

const ITEM_CLASS = 'max-sm:min-h-11';

export function TaskListActions({ list }: TaskListActionsProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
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
        </DropdownMenuContent>
      </DropdownMenu>
      <TaskListFormDialog
        open={form.open}
        onOpenChange={open => setForm(current => ({ ...current, open }))}
        subject={{ kind: 'edit', list }}
        initialFocus={form.focus}
        onCloseAutoFocus={event => {
          event.preventDefault();
          triggerRef.current?.focus();
        }}
      />
    </>
  );
}
