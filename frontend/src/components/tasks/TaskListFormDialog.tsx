'use client';

/**
 * The list form: one dialog that creates a list, or renames one and sets or
 * clears its icon.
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
import { useReturnFocus } from '@/hooks/useReturnFocus';
import {
  useCreateJournalTaskList,
  useCreateTaskList,
  useUpdateTaskList,
} from '@/lib/api/task-lists';
import { UI_TEXT } from '@/lib/constants';
import {
  listChanges,
  taskListFormSchema,
  type TaskListFormStart,
  type TaskListFormValues,
} from '@/lib/task-list-form';
import type { TaskListResource } from '@/types/task-lists';

export type TaskListFormSubject =
  | {
      readonly kind: 'create';
      readonly onCreated: (list: TaskListResource) => void;
    }
  | {
      /** Creates the list linked to a journal, from that journal's page. */
      readonly kind: 'create';
      readonly journalId: string;
    }
  | {
      readonly kind: 'edit';
      readonly list: {
        readonly id: string;
        readonly attributes: TaskListFormStart;
      };
    };

/** Where focus starts: the header's Rename and Change icon open on each. */
export type TaskListFormFocus = 'name' | 'icon';

interface TaskListFormDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly subject: TaskListFormSubject;
  readonly initialFocus?: TaskListFormFocus | undefined;
  /** Where focus goes when the form closes and its opener is gone. */
  readonly returnFocusTo?: (() => HTMLElement | null) | undefined;
}

const COPY = {
  create: {
    title: 'New list',
    description: 'Name the list and, if you like, pick an icon.',
    submit: 'Create list',
    submitting: 'Creating…',
  },
  edit: {
    title: 'Edit list',
    description: "Change the list's name or icon.",
    submit: 'Save',
    submitting: 'Saving…',
  },
} as const;

/** The radio "No icon" included: the picker always has one checked. */
const CHOSEN_ICON = '[role="radio"][aria-checked="true"]';

/** Every target here is 44px on a phone. */
const PHONE_TARGET = 'max-sm:h-11';

export function TaskListFormDialog({
  open,
  onOpenChange,
  subject,
  initialFocus = 'name',
  returnFocusTo,
}: TaskListFormDialogProps) {
  const savingRef = useRef(false);
  const [saving, setSaving] = useState(false);
  const contentRef = useRef<HTMLDivElement>(null);
  const returnFocus = useReturnFocus(open, returnFocusTo);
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
          focusOnOpen(contentRef.current, initialFocus);
        }}
        onCloseAutoFocus={returnFocus}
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

function focusOnOpen(
  content: HTMLElement | null,
  initialFocus: TaskListFormFocus
): void {
  if (initialFocus === 'icon') {
    const chosen = content?.querySelector(CHOSEN_ICON);
    if (chosen instanceof HTMLElement) chosen.focus();
    return;
  }
  const name = content?.querySelector('input[name="name"]');
  if (name instanceof HTMLInputElement) {
    name.focus();
    name.select();
  }
}

/**
 * Saves the form for its subject: a create, or an update naming only what
 * moved since the form opened (`start`). An unchanged edit is saved by
 * sending nothing.
 */
function useSaveList(subject: TaskListFormSubject, start: TaskListFormValues) {
  const createList = useCreateTaskList();
  const createJournalList = useCreateJournalTaskList();
  const updateList = useUpdateTaskList();

  const save = (
    { name, icon }: TaskListFormValues,
    settled: { onSaved: () => void; onFailed: () => void }
  ) => {
    if (subject.kind === 'create') {
      const input = icon ? { name, icon } : { name };
      if ('journalId' in subject) {
        createJournalList.mutate(
          { ...input, journalId: subject.journalId },
          { onSuccess: settled.onSaved, onError: settled.onFailed }
        );
        return;
      }
      createList.mutate(input, {
        onSuccess: answer => {
          subject.onCreated(answer.data);
          settled.onSaved();
        },
        onError: settled.onFailed,
      });
      return;
    }

    const changes = listChanges(subject.list.id, start, {
      name,
      icon,
    });
    if (!changes) {
      settled.onSaved();
      return;
    }
    updateList.mutate(changes, {
      onSuccess: settled.onSaved,
      onError: settled.onFailed,
    });
  };

  return {
    save,
    isPending:
      createList.isPending ||
      createJournalList.isPending ||
      updateList.isPending,
  };
}

function startingValues(subject: TaskListFormSubject): TaskListFormValues {
  if (subject.kind === 'create') return { name: '', icon: null };
  const { name, icon } = subject.list.attributes;
  return { name, icon };
}

function TaskListForm({ subject, onSavingChange, onDone }: TaskListFormProps) {
  // Fixed for the opening: a refetch of the list while the form is open must
  // not turn the user's untouched name or icon into a change.
  const [start] = useState(() => startingValues(subject));
  const form = useForm<TaskListFormValues>({
    resolver: zodResolver(taskListFormSchema),
    defaultValues: start,
  });
  const { save, isPending } = useSaveList(subject, start);
  const copy = COPY[subject.kind];

  const onSubmit = (values: TaskListFormValues) => {
    onSavingChange(true);
    save(values, {
      onSaved: () => {
        onSavingChange(false);
        onDone();
      },
      onFailed: () => onSavingChange(false),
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
                  disabled={isPending}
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
              disabled={isPending}
            />
          )}
        />
        <DialogFooter>
          <DialogClose asChild>
            <Button
              type='button'
              variant='outline'
              disabled={isPending}
              className={PHONE_TARGET}
            >
              Cancel
            </Button>
          </DialogClose>
          <Button type='submit' disabled={isPending} className={PHONE_TARGET}>
            {isPending ? copy.submitting : copy.submit}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}
