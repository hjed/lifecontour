'use client';

/**
 * The task details panel: a task's list, due, flag, icon and contacts, edited
 * together (the canvas's *Task details*). A Save links and unlinks the
 * contacts that changed, then sends one `PATCH` naming only the fields that
 * changed, then, when the list changed, the move or the removal. A removal is
 * confirmed first, saying when it will leave the task lapsed.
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
import { useForm, useWatch } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { PanelRightOpen, XIcon } from 'lucide-react';
import { z } from 'zod';

import { ListTaskDueField } from '@/components/tasks/ListTaskDueField';
import {
  TaskPlacementField,
  type ListOption,
} from '@/components/tasks/TaskListChoiceField';
import {
  chosenContactSchema,
  TaskContactsField,
} from '@/components/tasks/TaskContactsField';
import { TaskFormShell } from '@/components/tasks/TaskFormShell';
import { TaskHistoryDialog } from '@/components/tasks/TaskHistoryDialog';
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
import { RelocationConfirm } from '@/components/tasks/RelocationConfirm';
import { useMoveTaskToList, useRemoveTaskFromList } from '@/lib/api/list-tasks';
import { useTaskLists } from '@/lib/api/task-lists';
import {
  useLinkTaskContact,
  useUnlinkTaskContact,
  useUpdateTask,
} from '@/lib/api/tasks';
import { listTaskDueSchema, type ListTaskDue } from '@/lib/list-task-due';
import {
  canLeaveList,
  detailsAfterContactWrite,
  detailsAfterPatch,
  detailsFormValues,
  removalLeavesLapsed,
  taskContactChanges,
  taskDetailsChanges,
  taskListRelocation,
  type TaskDetailsValues,
} from '@/lib/task-details';
import { TASK_ICONS } from '@/types/task-icons';
import { TaskStatus, type TaskReadAttributes } from '@/types/tasks';
import type { TaskListRef } from '@/types/task-lists';

/** The due is hidden and never sent while No list is chosen, so only a task staying on a list must finish giving one. */
const taskDetailsSchema = z
  .object({
    list: z.discriminatedUnion('kind', [
      z.object({ kind: z.literal('existing'), listId: z.string() }),
      z.object({ kind: z.literal('none') }),
    ]),
    due: z.custom<ListTaskDue>(),
    flagged: z.boolean(),
    icon: z.enum(TASK_ICONS).nullable(),
    contacts: z.array(chosenContactSchema),
  })
  .superRefine(({ list, due }, ctx) => {
    if (list.kind === 'none') return;
    for (const issue of listTaskDueSchema.safeParse(due).error?.issues ?? []) {
      ctx.addIssue({ code: 'custom', message: issue.message, path: ['due'] });
    }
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

/**
 * The writes a Save can send, and whether any of them is out.
 *
 * `sending` holds the panel from a Save's first write to its last: between two
 * awaited writes no hook is pending for a render, and the panel must not
 * offer Save or Close in that gap.
 */
function useTaskDetailsWrites() {
  const update = useUpdateTask();
  const move = useMoveTaskToList();
  const remove = useRemoveTaskFromList();
  const link = useLinkTaskContact();
  const unlink = useUnlinkTaskContact();
  const [sending, setSending] = useState(false);
  return {
    update,
    move,
    remove,
    link,
    unlink,
    setSending,
    busy:
      sending ||
      update.isPending ||
      move.isPending ||
      remove.isPending ||
      link.isPending ||
      unlink.isPending,
  };
}

type TaskDetailsWrites = ReturnType<typeof useTaskDetailsWrites>;

export function TaskDetailsSheet({ task, disabled }: TaskDetailsSheetProps) {
  const [open, setOpen] = useState(false);
  const writes = useTaskDetailsWrites();
  const { busy } = writes;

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
          writes={writes}
          onDone={() => setOpen(false)}
        />
      </SheetContent>
    </Sheet>
  );
}

/**
 * The lists the task can go on: the user's active lists in their order, and
 * the task's own list even when the listing lacks it, so the Select always
 * has an option for the value it opened on.
 */
function listOptions(
  listed: readonly ListOption[] | undefined,
  own: TaskListRef | null
): readonly ListOption[] | undefined {
  if (!listed || !own || listed.some(list => list.id === String(own.id))) {
    return listed;
  }
  return [...listed, { id: String(own.id), name: own.name }];
}

/** A Save held while the user confirms it, with the status it closes on. */
interface PendingSave {
  readonly values: TaskDetailsValues;
  readonly closing?: TaskStatus;
}

const LEAVE_HINT =
  'Only a task with both a creating and a due journal can leave its list.';

function TaskDetailsForm({
  task,
  writes,
  onDone,
}: {
  readonly task: TaskDetailsTask;
  readonly writes: TaskDetailsWrites;
  readonly onDone: () => void;
}) {
  const dueInputId = useId();
  const listInputId = useId();
  const contactsInputId = useId();
  const { text, status, task_list, due_journal } = task.attributes;
  const [opened, setOpened] = useState(() =>
    detailsFormValues(task.attributes)
  );
  const onList = opened.list.kind === 'existing';
  const canLeave = canLeaveList(task.attributes);

  const form = useForm<TaskDetailsValues>({
    resolver: zodResolver(taskDetailsSchema),
    shouldFocusError: false,
    defaultValues: opened,
  });
  // `useWatch` rather than `form.watch`, which makes the React Compiler skip
  // the component.
  const list = useWatch({ control: form.control, name: 'list' });
  const showDue = onList && list.kind === 'existing';

  const listing = useTaskLists();
  const lists = listOptions(
    listing.data?.data.map(listed => ({
      id: listed.id,
      name: listed.attributes.name,
    })) ?? (listing.isError ? [] : undefined),
    task_list
  );

  const { busy } = writes;
  const focusDue = () => document.getElementById(dueInputId)?.focus();

  /**
   * The contact unlinks and links, then the `PATCH`, then the move, each
   * awaited. A write that makes the row leave its group (Cancel task, a move)
   * unmounts the panel, so the contacts go first, while a refusal can still
   * find the panel; an awaited `mutateAsync` still sends the next write where
   * a `mutate` callback would be dropped. A refusal is the hook's to report;
   * the panel stays open on it, and each write that landed is its baseline.
   */
  const send = async ({ values, closing }: PendingSave) => {
    const changes = taskDetailsChanges(opened, values);
    const patch = closing ? { ...changes, status: closing } : changes;
    const relocation = taskListRelocation(opened, values);
    const contacts = taskContactChanges(opened, values);
    let baseline = opened;
    const landed = (next: TaskDetailsValues) => {
      baseline = next;
      setOpened(next);
    };
    writes.setSending(true);
    try {
      for (const contact of contacts?.unlink ?? []) {
        await writes.unlink.mutateAsync({
          taskId: task.id,
          contactId: contact.id,
        });
        landed(detailsAfterContactWrite(baseline, { kind: 'unlink', contact }));
      }
      for (const contact of contacts?.link ?? []) {
        await writes.link.mutateAsync({
          taskId: task.id,
          contactId: contact.id,
        });
        landed(detailsAfterContactWrite(baseline, { kind: 'link', contact }));
      }
      if (patch) {
        await writes.update.mutateAsync({ taskId: task.id, ...patch });
        landed(detailsAfterPatch(baseline, values));
      }
      if (relocation?.kind === 'move') {
        await writes.move.mutateAsync({
          taskId: task.id,
          taskListId: relocation.taskListId,
        });
      }
      if (relocation?.kind === 'remove') {
        await writes.remove.mutateAsync(task.id);
      }
    } catch {
      return;
    } finally {
      writes.setSending(false);
    }
    onDone();
  };

  const [confirming, setConfirming] = useState<PendingSave | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const save = (pending: PendingSave) => {
    if (taskListRelocation(opened, pending.values)?.kind === 'remove') {
      setConfirming(pending);
      return;
    }
    void send(pending);
  };

  const onSubmit = (values: TaskDetailsValues) => save({ values });
  const cancelTask = (values: TaskDetailsValues) =>
    save({ values, closing: TaskStatus.CANCELLED });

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
          <FormField
            control={form.control}
            name='list'
            render={({ field }) => (
              <TaskPlacementField
                inputId={listInputId}
                lists={lists}
                value={field.value}
                onChange={field.onChange}
                disabled={busy}
                canLeave={canLeave}
                {...(onList && !canLeave ? { leaveHint: LEAVE_HINT } : {})}
                {...(listing.isError
                  ? { onRetryLoad: () => void listing.refetch() }
                  : {})}
              />
            )}
          />

          {showDue && (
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

          <TaskContactsField
            control={form.control}
            name='contacts'
            inputId={contactsInputId}
            disabled={busy}
          />

          <div className='flex flex-wrap items-center justify-end gap-2'>
            <TaskHistoryDialog
              taskId={task.id}
              taskText={text}
              open={historyOpen}
              onOpenChange={setHistoryOpen}
              trigger={
                <Button
                  type='button'
                  variant='link'
                  disabled={busy}
                  className='mr-auto px-0 max-sm:min-h-11'
                >
                  History
                </Button>
              }
            />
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

      <RelocationConfirm
        open={confirming !== null}
        taskId={task.id}
        title='Remove from its list?'
        description={
          <>
            <p>It becomes a journal task, due in {due_journal?.title}.</p>
            {confirming &&
              removalLeavesLapsed(
                task.attributes,
                confirming.closing ?? status
              ) && <p>It will be lapsed as soon as it leaves the list.</p>}
          </>
        }
        action='Remove from list'
        keep='Keep on list'
        onConfirm={() => {
          if (confirming) void send(confirming);
          setConfirming(null);
        }}
        onKeep={() => setConfirming(null)}
      />
    </>
  );
}
