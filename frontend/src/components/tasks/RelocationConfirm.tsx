'use client';

import type { ReactNode } from 'react';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { useReturnFocus } from '@/hooks/useReturnFocus';

export interface RelocationConfirmProps {
  readonly open: boolean;
  /** The task being relocated, so a list's focus hand-off reads the dialog as its row. */
  readonly taskId: string;
  readonly title: string;
  readonly description: ReactNode;
  /** The button that goes ahead. */
  readonly action: string;
  /** The button that keeps the task where it is. */
  readonly keep: string;
  readonly onConfirm: () => void;
  readonly onKeep: () => void;
}

/**
 * Asks before the task details panel changes where a task lives in a way the
 * user must be told about first, such as taking it off its list.
 */
export function RelocationConfirm({
  open,
  taskId,
  title,
  description,
  action,
  keep,
  onConfirm,
  onKeep,
}: RelocationConfirmProps) {
  const returnFocus = useReturnFocus(open);
  return (
    <AlertDialog
      open={open}
      onOpenChange={next => {
        if (!next) onKeep();
      }}
    >
      <AlertDialogContent data-task-id={taskId} onCloseAutoFocus={returnFocus}>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className='space-y-2'>{description}</div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel className='max-sm:min-h-11'>
            {keep}
          </AlertDialogCancel>
          <AlertDialogAction
            variant='destructive'
            onClick={onConfirm}
            className='max-sm:min-h-11'
          >
            {action}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
