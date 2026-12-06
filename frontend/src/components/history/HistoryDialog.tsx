'use client';

import type { ReactNode } from 'react';
import { XIcon } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import { UI_TEXT } from '@/lib/constants';

interface HistoryDialogProps {
  /** What the history is of, named in the title: "History: {subject}". */
  readonly subject: string;
  /** Read by screen readers under the title. */
  readonly description: string;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  /** The button that opens the dialog, when it is not opened from a menu. */
  readonly trigger?: ReactNode;
  /** Where focus goes on close, without a `trigger`, once the opener is gone. */
  readonly returnFocusTo?: () => HTMLElement | null;
  /** A headerless feed: the dialog's title names it. */
  readonly children: ReactNode;
}

/**
 * The one frame a history opens in when it has no page of its own: a task's,
 * from its details panel, and a list's, from its header.
 *
 * The feed is the dialog's content, which Radix mounts only while the dialog
 * is open, so nothing is read until the history is asked for.
 */
export function HistoryDialog({
  subject,
  description,
  open,
  onOpenChange,
  trigger,
  returnFocusTo,
  children,
}: HistoryDialogProps) {
  const returnsFocusItself = !trigger;
  const returnFocus = useReturnFocus(open && returnsFocusItself, returnFocusTo);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {trigger && <DialogTrigger asChild>{trigger}</DialogTrigger>}
      <DialogContent
        showCloseButton={false}
        className='max-h-[90dvh] gap-4 overflow-y-auto'
        {...(returnsFocusItself ? { onCloseAutoFocus: returnFocus } : {})}
      >
        <div className='flex items-start justify-between gap-2'>
          <DialogTitle className='min-w-0 pt-1 wrap-anywhere'>
            History: {subject}
          </DialogTitle>
          <DialogClose asChild>
            <Button
              variant='ghost'
              size='icon'
              className='text-muted-foreground -mt-1 -mr-2 size-11 md:size-8'
            >
              <XIcon aria-hidden='true' />
              <span className='sr-only'>{UI_TEXT.CLOSE}</span>
            </Button>
          </DialogClose>
        </div>
        <DialogDescription className='sr-only'>{description}</DialogDescription>
        {children}
      </DialogContent>
    </Dialog>
  );
}
