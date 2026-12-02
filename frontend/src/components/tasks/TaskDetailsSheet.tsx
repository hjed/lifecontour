'use client';

/**
 * The task details panel: a task's due, flag and icon, edited together and
 * saved as one `PATCH` naming only what changed (the canvas's *Task details*).
 *
 * It opens from a list task's row and from a journal task's row. A journal-only
 * task has no due here: its due journal moves by a retarget, which the journal
 * row offers.
 *
 * The form lives inside the sheet's content, which Radix unmounts on close, so
 * every opening starts from the task as it reads then, and a Save compares the
 * user's values with exactly those. While a write is out the panel cannot be
 * dismissed, so a refusal still finds the user's edits on screen.
 *
 * The content carries its task's `data-task-id`, as the row does, so a list's
 * focus hand-off treats focus in the panel as focus on the row: a row that
 * leaves the list with the panel open hands focus to the next row, not to the
 * page.
 */

import { useId, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { PanelRightOpen, XIcon } from 'lucide-react';
import { z } from 'zod';

import { ListTaskDueField } from '@/components/tasks/ListTaskDueField';
import { TaskFormShell } from '@/components/tasks/TaskFormShell';
import { TaskIconPicker } from '@/components/tasks/TaskIconPicker';
import { Button } from '@/components/ui/button';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
} from '@/components/ui/form';
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import { Switch } from '@/components/ui/switch';
import { useUpdateTask } from '@/lib/api/tasks';
import { listTaskDueSchema } from '@/lib/list-task-due';
import {
  detailsFormValues,
  taskDetailsChanges,
  type TaskDetailsValues,
} from '@/lib/task-details';
import { TASK_ICONS } from '@/types/task-icons';
import { TaskStatus, type TaskReadAttributes } from '@/types/tasks';

const taskDetailsSchema = z.object({
  list: z.discriminatedUnion('kind', [
    z.object({ kind: z.literal('existing'), listId: z.string() }),
    z.object({ kind: z.literal('none') }),
  ]),
  due: listTaskDueSchema,
  flagged: z.boolean(),
  icon: z.enum(TASK_ICONS).nullable(),
});

export interface TaskDetailsTask {
  readonly id: string;
  readonly attributes: TaskReadAttributes;
}

export interface TaskDetailsSheetProps {
  readonly task: TaskDetailsTask;
  /** Another write to the task is out: the panel cannot be opened. */
  readonly disabled: boolean;
}

export function TaskDetailsSheet({ task, disabled }: TaskDetailsSheetProps) {
  const [open, setOpen] = useState(false);
  const update = useUpdateTask();
  const busy = update.isPending;

  return (
    <Sheet
      open={open}
      onOpenChange={next => {
        if (next || !busy) setOpen(next);
      }}
    >
      <SheetTrigger asChild>
        <Button
          type='button'
          variant='ghost'
          size='icon-sm'
          aria-label={`Task details: ${task.attributes.text}`}
          disabled={disabled}
          data-testid='task-details-trigger'
          className='text-muted-foreground shrink-0 max-sm:size-11'
        >
          <PanelRightOpen aria-hidden='true' />
        </Button>
      </SheetTrigger>
      <SheetContent
        data-task-id={task.id}
        showCloseButton={false}
        className='w-full gap-0 overflow-y-auto sm:max-w-[480px]'
      >
        <TaskDetailsForm
          task={task}
          update={update}
          onDone={() => setOpen(false)}
        />
      </SheetContent>
    </Sheet>
  );
}

function TaskDetailsForm({
  task,
  update,
  onDone,
}: {
  readonly task: TaskDetailsTask;
  readonly update: ReturnType<typeof useUpdateTask>;
  readonly onDone: () => void;
}) {
  const dueInputId = useId();
  const { text, status, task_list_id, due_journal } = task.attributes;
  const onList = task_list_id !== null;
  const [opened] = useState(() => detailsFormValues(task.attributes));

  const form = useForm<TaskDetailsValues>({
    resolver: zodResolver(taskDetailsSchema),
    shouldFocusError: false,
    defaultValues: opened,
  });

  const busy = update.isPending;
  const focusDue = () => document.getElementById(dueInputId)?.focus();

  const onSubmit = (values: TaskDetailsValues) => {
    const changes = taskDetailsChanges(opened, values);
    if (!changes) {
      onDone();
      return;
    }
    update.mutate({ taskId: task.id, ...changes }, { onSuccess: onDone });
  };

  const cancelTask = (values: TaskDetailsValues) => {
    update.mutate(
      {
        taskId: task.id,
        ...taskDetailsChanges(opened, values),
        status: TaskStatus.CANCELLED,
      },
      { onSuccess: onDone }
    );
  };

  return (
    <>
      <div className='flex items-start gap-2 p-4 pb-0'>
        <SheetHeader className='min-w-0 flex-1 p-0'>
          <SheetTitle>Task</SheetTitle>
          <SheetDescription className='wrap-anywhere'>{text}</SheetDescription>
        </SheetHeader>
        <SheetClose asChild>
          <Button
            type='button'
            variant='ghost'
            size='icon-sm'
            disabled={busy}
            className='max-sm:size-11'
          >
            <XIcon aria-hidden='true' />
            <span className='sr-only'>Close</span>
          </Button>
        </SheetClose>
      </div>

      <div className='p-4'>
        <TaskFormShell
          form={form}
          onSubmit={onSubmit}
          onInvalid={focusDue}
          busy={busy}
        >
          {onList && (
            <FormField
              control={form.control}
              name='due'
              render={({ field }) => (
                <ListTaskDueField
                  inputId={dueInputId}
                  value={field.value}
                  onChange={field.onChange}
                  disabled={busy}
                  opened={opened.due}
                  {...(due_journal ? { currentDueJournal: due_journal } : {})}
                />
              )}
            />
          )}

          <FormField
            control={form.control}
            name='flagged'
            render={({ field }) => (
              <FormItem className='flex min-h-11 flex-row items-center justify-between gap-3'>
                <FormLabel>Flag</FormLabel>
                <FormControl>
                  <Switch
                    checked={field.value}
                    onCheckedChange={field.onChange}
                    disabled={busy}
                    className='after:-inset-y-3.5'
                  />
                </FormControl>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name='icon'
            render={({ field }) => (
              <FormItem>
                <TaskIconPicker
                  value={field.value}
                  onChange={field.onChange}
                  disabled={busy}
                />
              </FormItem>
            )}
          />

          <div className='flex flex-wrap items-center justify-end gap-2'>
            {status === TaskStatus.NOT_DONE && (
              <Button
                type='button'
                variant='ghost'
                onClick={form.handleSubmit(cancelTask, focusDue)}
                disabled={busy}
                className='max-sm:min-h-11'
              >
                Cancel task
              </Button>
            )}
            <Button type='submit' disabled={busy} className='max-sm:min-h-11'>
              Save
            </Button>
          </div>
        </TaskFormShell>
      </div>
    </>
  );
}
