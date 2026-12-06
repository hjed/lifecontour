'use client';

/**
 * The list delete confirmation, opened from the list page's header.
 *
 * It states the rule rather than counts: which tasks survive depends on each
 * holding both a creating and a due journal, and completed tasks load in
 * pages, so no count the page holds would be right.
 *
 * The confirm is a plain button, not `AlertDialogAction`, which closes the
 * dialog as it is pressed: while the delete is out the dialog stays open and
 * cannot be closed, and a concurrent change is answered in place with Try
 * again. Every other refusal has been toasted by the hook, so the dialog gets
 * out of the way and the page's re-read shows what changed.
 *
 * Success replaces the page with the Tasks overview, so Back does not return
 * to a list that no longer exists. The dialog stays open and locked until the
 * route change takes it away, so the deleted list's page cannot be used in
 * between.
 */

import { useRef, useState } from 'react';
import { useRouter } from 'next/navigation';

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import { TASK_LIST_CHANGED, useDeleteTaskList } from '@/lib/api/task-lists';
import { TaskApiError } from '@/lib/api/tasks';
import type { TaskListResource } from '@/types/task-lists';

interface DeleteTaskListDialogProps {
  readonly list: Pick<TaskListResource, 'id' | 'attributes'>;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  /** Where focus goes on close: the item that opened it is gone by then. */
  readonly returnFocusTo: () => HTMLElement | null;
}

const BUTTON_CLASS = 'max-sm:min-h-11';

export function DeleteTaskListDialog({
  list,
  open,
  onOpenChange,
  returnFocusTo,
}: DeleteTaskListDialogProps) {
  const returnFocus = useReturnFocus(open, returnFocusTo);
  const router = useRouter();
  const deleteList = useDeleteTaskList();
  const [refusal, setRefusal] = useState<'changed' | null>(null);
  const [leaving, setLeaving] = useState(false);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const locked = deleteList.isPending || leaving;

  const handleOpenChange = (next: boolean) => {
    if (!next && locked) return;
    if (!next) setRefusal(null);
    onOpenChange(next);
  };

  const send = () => {
    deleteList.mutate(list.id, {
      onSuccess: () => {
        setLeaving(true);
        router.replace('/tasks');
      },
      onError: error => {
        if (error instanceof TaskApiError && error.code === TASK_LIST_CHANGED) {
          setRefusal('changed');
          // Disabling the pressed button while it was out dropped focus.
          requestAnimationFrame(() => confirmRef.current?.focus());
          return;
        }
        setRefusal(null);
        onOpenChange(false);
      },
    });
  };

  return (
    <AlertDialog open={open} onOpenChange={handleOpenChange}>
      <AlertDialogContent onCloseAutoFocus={returnFocus}>
        <AlertDialogHeader>
          <AlertDialogTitle className='min-w-0 wrap-anywhere'>
            Delete “{list.attributes.name}”?
          </AlertDialogTitle>
          <AlertDialogDescription>
            This can’t be undone. Its tasks, open and completed, are deleted
            with it — except any task that also has a creating and a due
            journal, which stays on those journals. To put the list away
            instead, archive it.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {refusal === 'changed' && (
          <p role='alert' className='text-destructive text-sm'>
            Someone else was changing this list, so nothing was deleted. Try
            again.
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel className={BUTTON_CLASS} disabled={locked}>
            Cancel
          </AlertDialogCancel>
          <Button
            ref={confirmRef}
            type='button'
            variant='destructive'
            className={BUTTON_CLASS}
            disabled={locked}
            onClick={send}
          >
            {refusal === 'changed' ? 'Try again' : 'Delete list'}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
