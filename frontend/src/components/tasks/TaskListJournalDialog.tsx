'use client';

/**
 * Links a list to a journal, changes it, or removes it: one confirmed form
 * over `PATCH /api/task-lists/{id}`. Any of the user's journals can be linked,
 * past, future or cancelled, so the picker is the all-journals search.
 *
 * Opened by the header's actions with no trigger of its own, so focus goes
 * back to the opener on close, or to `returnFocusTo` once the opener has gone.
 */

import { useId } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Form,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import { useUserTimezone } from '@/lib/api/settings';
import {
  TASK_LIST_ARCHIVED,
  TASK_LIST_JOURNAL_NOT_FOUND,
  useUpdateTaskList,
} from '@/lib/api/task-lists';
import { TaskApiError } from '@/lib/api/tasks';
import { formatIsoShortWeekdayDate, localDateIn } from '@/lib/date-utils';
import type { TaskJournalRef } from '@/types/tasks';
import { CreatingJournalField } from './CreatingJournalField';
import { JournalRefLink } from './JournalRefLink';
import { useFocusWhenIdle } from './use-focus-when-idle';

const PHONE_TARGET = 'max-sm:h-11';

const JOURNAL_GONE = 'That journal no longer exists. Choose another.';

const journalSchema = z.object({
  journal: z
    .object({ id: z.string(), title: z.string() })
    .nullable()
    .superRefine((journal, ctx) => {
      if (journal === null) {
        ctx.addIssue({ code: 'custom', message: 'Choose a journal to link.' });
      }
    }),
});

type JournalFormValues = z.infer<typeof journalSchema>;

type UpdateTaskList = ReturnType<typeof useUpdateTaskList>;

interface ListToLink {
  readonly id: string;
  readonly attributes: {
    readonly name: string;
    readonly associated_journal: TaskJournalRef | null;
  };
}

interface TaskListJournalDialogProps {
  readonly list: ListToLink;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly returnFocusTo?: () => HTMLElement | null;
}

export function TaskListJournalDialog({
  list,
  open,
  onOpenChange,
  returnFocusTo,
}: TaskListJournalDialogProps) {
  const update = useUpdateTaskList();
  const returnFocus = useReturnFocus(open, returnFocusTo);
  const inputId = `${useId()}-journal`;

  const requestOpenChange = (next: boolean) => {
    if (!next && update.isPending) return;
    onOpenChange(next);
  };

  const searchIsOpen = () => {
    const results = document
      .getElementById(inputId)
      ?.getAttribute('aria-controls');
    return results != null && document.getElementById(results) !== null;
  };

  return (
    <Dialog open={open} onOpenChange={requestOpenChange}>
      <DialogContent
        showCloseButton={false}
        onOpenAutoFocus={event => {
          event.preventDefault();
          document.getElementById(inputId)?.focus();
        }}
        onCloseAutoFocus={returnFocus}
        onEscapeKeyDown={event => {
          if (searchIsOpen()) event.preventDefault();
        }}
      >
        <DialogHeader>
          <DialogTitle className='min-w-0 wrap-anywhere'>
            Link “{list.attributes.name}” to a journal
          </DialogTitle>
          <DialogDescription>
            The list shows its journal. Its tasks keep their own dates.
          </DialogDescription>
        </DialogHeader>
        <JournalForm
          list={list}
          inputId={inputId}
          update={update}
          onDone={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function JournalForm({
  list,
  inputId,
  update,
  onDone,
}: {
  readonly list: ListToLink;
  readonly inputId: string;
  readonly update: UpdateTaskList;
  readonly onDone: () => void;
}) {
  const timezone = useUserTimezone();
  const current = list.attributes.associated_journal;
  const form = useForm<JournalFormValues>({
    resolver: zodResolver(journalSchema),
    defaultValues: { journal: null },
  });
  const chosen = useWatch({ control: form.control, name: 'journal' });
  const busy = update.isPending;
  const focusWhenIdle = useFocusWhenIdle(busy);

  const send = (associatedJournalId: number | null) => {
    update.mutate(
      { listId: list.id, associated_journal_id: associatedJournalId },
      {
        onSuccess: onDone,
        onError: error => {
          const code = error instanceof TaskApiError ? error.code : undefined;
          if (code === TASK_LIST_JOURNAL_NOT_FOUND) {
            form.setError('journal', { type: 'server', message: JOURNAL_GONE });
            focusWhenIdle(inputId);
          } else if (code === TASK_LIST_ARCHIVED) {
            onDone();
          } else {
            focusWhenIdle(inputId);
          }
        },
      }
    );
  };

  const onSubmit = ({ journal }: JournalFormValues) => {
    if (journal) send(Number(journal.id));
  };

  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit(onSubmit)}
        className='space-y-4'
        noValidate
      >
        {current && (
          <div className='flex flex-wrap items-center justify-between gap-2'>
            <div className='min-w-0 text-sm'>
              <p className='text-muted-foreground'>Currently linked to</p>
              <JournalRefLink
                journal={current}
                testId='task-list-journal-current'
              />
            </div>
            <Button
              type='button'
              variant='outline'
              disabled={busy}
              className={PHONE_TARGET}
              onClick={() => send(null)}
            >
              Remove link
            </Button>
          </div>
        )}
        <FormField
          control={form.control}
          name='journal'
          render={({ field }) => (
            <FormItem>
              <FormLabel htmlFor={inputId}>Journal</FormLabel>
              <div className='max-sm:[&_input]:h-11'>
                <CreatingJournalField
                  inputId={inputId}
                  inputRef={field.ref}
                  value={field.value}
                  onChange={field.onChange}
                  disabled={busy}
                  excludeJournalId={current ? String(current.id) : undefined}
                  formatDate={start =>
                    formatIsoShortWeekdayDate(localDateIn(timezone, start))
                  }
                />
              </div>
              <FormDescription>
                Any of your journals: past, upcoming or cancelled.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        <DialogFooter>
          <Button
            type='button'
            variant='outline'
            disabled={busy}
            className={PHONE_TARGET}
            onClick={onDone}
          >
            Cancel
          </Button>
          <Button
            type='submit'
            disabled={busy || chosen === null}
            aria-busy={busy}
            className={PHONE_TARGET}
          >
            Link journal
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}
