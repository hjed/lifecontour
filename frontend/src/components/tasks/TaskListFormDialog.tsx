'use client';

/**
 * The list form: one dialog that creates a list, with its name and an
 * optional icon.
 *
 * It follows the task dialogs' rules (`RetargetTaskDialog`, `CreateTaskDialog`):
 *
 * - **Every opening starts fresh.** The content is keyed per opening, so a
 *   reopen while the last one is still animating out mounts a new form and a
 *   new focus scope, which takes focus again; keying only the form would leave
 *   the old scope, whose open focus has already run.
 * - **Nothing closes over a write.** While a save is in flight Cancel and
 *   Close are disabled and Escape is refused; the guard reads a ref set before
 *   the request leaves, because state would arrive a render late.
 * - **`onCreated` fires only while the form is mounted**, so a host that
 *   navigates from it never does so after the user has left.
 *
 * A failed save keeps the dialog open with what was typed; the mutation's toast
 * says why.
 */

import { useEffect, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { XIcon } from 'lucide-react';

import { TaskIconPicker } from '@/components/tasks/TaskIconPicker';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { useCreateTaskList } from '@/lib/api/task-lists';
import { UI_TEXT } from '@/lib/constants';
import {
  taskListFormSchema,
  type TaskListFormValues,
} from '@/lib/task-list-form';
import type { TaskListResource } from '@/types/task-lists';

export type TaskListFormSubject = {
  readonly kind: 'create';
  readonly onCreated: (list: TaskListResource) => void;
};

interface TaskListFormDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly subject: TaskListFormSubject;
}

const COPY = {
  create: {
    title: 'New list',
    description: 'Name the list and, if you like, pick an icon.',
    submit: 'Create list',
    submitting: 'Creating…',
  },
} as const;

/** Every target here is 44px on a phone. */
const PHONE_TARGET = 'max-sm:h-11';

export function TaskListFormDialog({
  open,
  onOpenChange,
  subject,
}: TaskListFormDialogProps) {
  const savingRef = useRef(false);
  const [saving, setSaving] = useState(false);
  const contentRef = useRef<HTMLDivElement>(null);
  // The dialog has no `DialogTrigger`, so Radix has nothing to return focus
  // to on close; the element focused as it opened is kept instead.
  const openerRef = useRef<HTMLElement | null>(null);
  const [opening, setOpening] = useState({ count: 0, open });
  if (open !== opening.open) {
    setOpening({ count: opening.count + (open ? 1 : 0), open });
    if (open) setSaving(false);
  }

  // A host may close the form mid-save; that form's callbacks never run, so
  // each opening starts unlocked.
  useEffect(() => {
    if (open) savingRef.current = false;
  }, [open]);

  const reportSaving = (next: boolean) => {
    savingRef.current = next;
    setSaving(next);
  };

  const requestOpenChange = (next: boolean) => {
    if (!next && savingRef.current) return;
    onOpenChange(next);
  };

  const copy = COPY[subject.kind];

  return (
    <Dialog open={open} onOpenChange={requestOpenChange}>
      <DialogContent
        key={opening.count}
        ref={contentRef}
        showCloseButton={false}
        onOpenAutoFocus={event => {
          event.preventDefault();
          openerRef.current =
            document.activeElement instanceof HTMLElement
              ? document.activeElement
              : null;
          const name = contentRef.current?.querySelector('input[name="name"]');
          if (name instanceof HTMLInputElement) {
            name.focus();
            name.select();
          }
        }}
        onCloseAutoFocus={event => {
          event.preventDefault();
          if (openerRef.current?.isConnected) openerRef.current.focus();
        }}
        className='max-h-[90dvh] gap-4 overflow-y-auto'
      >
        <div className='flex items-start justify-between gap-2'>
          <DialogTitle className='pt-1'>{copy.title}</DialogTitle>
          <DialogClose asChild>
            <Button
              variant='ghost'
              size='icon'
              disabled={saving}
              className='text-muted-foreground -mt-1 -mr-2 size-11 md:size-8'
            >
              <XIcon aria-hidden='true' />
              <span className='sr-only'>{UI_TEXT.CLOSE}</span>
            </Button>
          </DialogClose>
        </div>
        <DialogDescription>{copy.description}</DialogDescription>
        <TaskListForm
          subject={subject}
          onSavingChange={reportSaving}
          onDone={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

interface TaskListFormProps {
  readonly subject: TaskListFormSubject;
  /** Reported before the request leaves, so a close is refused in time. */
  readonly onSavingChange: (saving: boolean) => void;
  readonly onDone: () => void;
}

function TaskListForm({ subject, onSavingChange, onDone }: TaskListFormProps) {
  const form = useForm<TaskListFormValues>({
    resolver: zodResolver(taskListFormSchema),
    defaultValues: { name: '', icon: null },
  });
  const createList = useCreateTaskList();
  const copy = COPY[subject.kind];

  const settle = () => onSavingChange(false);

  const onSubmit = ({ name, icon }: TaskListFormValues) => {
    onSavingChange(true);
    createList.mutate(icon ? { name, icon } : { name }, {
      onSuccess: answer => {
        settle();
        subject.onCreated(answer.data);
        onDone();
      },
      onError: settle,
    });
  };

  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit(onSubmit)}
        className='min-w-0 space-y-4'
        noValidate
      >
        <FormField
          control={form.control}
          name='name'
          render={({ field }) => (
            <FormItem>
              <FormLabel>Name</FormLabel>
              <FormControl>
                <Input
                  {...field}
                  autoComplete='off'
                  placeholder='e.g. Groceries'
                  disabled={createList.isPending}
                  className={PHONE_TARGET}
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name='icon'
          render={({ field }) => (
            <TaskIconPicker
              value={field.value}
              onChange={field.onChange}
              disabled={createList.isPending}
            />
          )}
        />
        <DialogFooter>
          <DialogClose asChild>
            <Button
              type='button'
              variant='outline'
              disabled={createList.isPending}
              className={PHONE_TARGET}
            >
              Cancel
            </Button>
          </DialogClose>
          <Button
            type='submit'
            disabled={createList.isPending}
            className={PHONE_TARGET}
          >
            {createList.isPending ? copy.submitting : copy.submit}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}
