'use client';

import { useEffect, useId, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { Link2 } from 'lucide-react';
import { ListSelectField } from '@/components/tasks/TaskListChoiceField';
import { useFocusWhenIdle } from '@/components/tasks/use-focus-when-idle';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Form, FormDescription, FormField } from '@/components/ui/form';
import {
  TASK_LIST_JOURNAL_NOT_FOUND,
  useTaskLists,
  useUpdateTaskList,
} from '@/lib/api/task-lists';
import { TaskApiError } from '@/lib/api/tasks';
import { journalRefWording } from '@/lib/task-display';
import { taskListOptions } from '@/lib/task-list-options';

const PHONE_TARGET = 'max-sm:h-11';

interface LinkTaskListDialogProps {
  /** The journal being viewed, which the chosen list is linked to. */
  readonly journalId: string;
}

/** Links one of the user's active lists to a journal, from the journal's page. */
export function LinkTaskListDialog({ journalId }: LinkTaskListDialogProps) {
  const [open, setOpen] = useState(false);
  const link = useUpdateTaskList();

  return (
    <Dialog
      open={open}
      onOpenChange={next => {
        if (next || !link.isPending) setOpen(next);
      }}
    >
      <DialogTrigger asChild>
        <Button
          type='button'
          variant='outline'
          size='sm'
          className='max-sm:min-h-11'
        >
          <Link2 aria-hidden='true' />
          Link a list
        </Button>
      </DialogTrigger>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>Link a list</DialogTitle>
          <DialogDescription>
            The list shows here with its open tasks, which keep their own dates.
          </DialogDescription>
        </DialogHeader>
        <LinkTaskListForm
          journalId={journalId}
          link={link}
          onDone={() => setOpen(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function LinkTaskListForm({
  journalId,
  link,
  onDone,
}: LinkTaskListDialogProps & {
  readonly link: ReturnType<typeof useUpdateTaskList>;
  readonly onDone: () => void;
}) {
  const inputId = `${useId()}-list`;
  const form = useForm<{ listId: string }>({ defaultValues: { listId: '' } });
  const listing = useTaskLists({ include_next_copies: true });
  const offered = listing.data?.data.filter(
    list => list.attributes.associated_journal_id !== Number(journalId)
  );
  const lists = offered ?? (listing.isError ? [] : undefined);

  // Read against what is offered now: a refused link re-reads the lists, which
  // can drop the one that was chosen.
  const listId = useWatch({ control: form.control, name: 'listId' });
  const chosen = offered?.find(list => list.id === listId);
  const elsewhere = chosen?.attributes.associated_journal;

  let situation = 'Any of your active lists not already linked here.';
  if (offered?.length === 0) {
    situation = 'You have no other active lists to link.';
  } else if (elsewhere) {
    situation = `Now linked to ${journalRefWording(elsewhere)}. Linking it here removes it from there.`;
  }

  const busy = link.isPending;
  const focusWhenIdle = useFocusWhenIdle(busy || lists === undefined);
  useEffect(() => focusWhenIdle(inputId), [focusWhenIdle, inputId]);

  const onSubmit = () => {
    if (!chosen) return;
    link.mutate(
      { listId: chosen.id, associated_journal_id: Number(journalId) },
      {
        onSuccess: onDone,
        onError: error => {
          if (
            error instanceof TaskApiError &&
            error.code === TASK_LIST_JOURNAL_NOT_FOUND
          ) {
            form.setError('listId', {
              type: 'server',
              message: 'This journal no longer exists.',
            });
          }
          focusWhenIdle(inputId);
        },
      }
    );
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
          name='listId'
          render={({ field }) => (
            <ListSelectField
              inputId={inputId}
              lists={lists && taskListOptions(lists)}
              selected={chosen?.id ?? ''}
              onSelect={field.onChange}
              disabled={busy}
              placeholder='Choose a list'
              {...(listing.isError && !listing.data
                ? {
                    onRetryLoad: () =>
                      void listing.refetch().then(() => focusWhenIdle(inputId)),
                  }
                : {})}
            >
              <FormDescription className='wrap-anywhere'>
                {situation}
              </FormDescription>
            </ListSelectField>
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
            disabled={busy || !chosen}
            aria-busy={busy}
            className={PHONE_TARGET}
          >
            Link list
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}
