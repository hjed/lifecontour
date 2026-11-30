/**
 * Creates a task at the bottom of one of the user's lists, in no journal.
 *
 * The New dialog's *On a list* destination. The specification asks for "an
 * existing list or a new one named inline, with optional due date or due
 * journal, flag, icon and contacts", and each is one field:
 * `TaskListChoiceField`, `ListTaskDueField`, `TaskFlagIconFields` and
 * `TaskContactsField`. The flag and icon travel on the create itself, so a
 * task is never left without what the user chose by a second write failing.
 *
 * "None" is the absence of a field in the request, as on the journal create:
 * the attributes forbid extras, and the backend's defaults are no due, not
 * flagged, no icon and no contacts.
 *
 * **A new list is created first, then the task on it**, in one mutation that
 * finishes even if the form closes between them. If the task create fails,
 * the choice has already moved to the created list, so a retry makes no
 * second list.
 *
 * **Busy is reported before the request leaves**, and idle again when the form
 * unmounts, for the reason `CreateTaskForm` gives.
 */

'use client';

import { useId, useState } from 'react';
import { useForm, useWatch, type SubmitErrorHandler } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';

import {
  ListTaskDueField,
  type ListTaskDue,
} from '@/components/tasks/ListTaskDueField';
import { TaskFlagIconFields } from '@/components/tasks/TaskFlagIconFields';
import {
  TaskContactsField,
  chosenContactSchema,
} from '@/components/tasks/TaskContactsField';
import {
  TaskListChoiceField,
  newListNameInputId,
  type ListChoice,
  type ListOption,
} from '@/components/tasks/TaskListChoiceField';
import { FormField } from '@/components/ui/form';
import { TaskFormFooter } from '@/components/tasks/TaskFormFooter';
import { TaskFormShell } from '@/components/tasks/TaskFormShell';
import { TaskTextField } from '@/components/tasks/TaskTextField';
import { useReportIdleOnLeave } from '@/components/tasks/use-report-idle-on-leave';
import {
  ListCreatedTaskRefusedError,
  useCreateListTask,
  useCreateListTaskOnNewList,
  type NewListTaskAttributes,
} from '@/lib/api/list-tasks';
import { useTaskLists } from '@/lib/api/task-lists';
import { taskListFormSchema } from '@/lib/task-list-form';
import { TASK_ICONS } from '@/types/task-icons';

const listChoiceSchema = z.custom<ListChoice>().superRefine((choice, ctx) => {
  if (choice === null) {
    ctx.addIssue({ code: 'custom', message: 'Choose a list.' });
    return;
  }
  if (choice.kind === 'new') {
    const name = taskListFormSchema.shape.name.safeParse(choice.name);
    if (!name.success) {
      ctx.addIssue({
        code: 'custom',
        message: name.error.issues[0]?.message ?? 'Name the new list.',
      });
    }
  }
});

const listTaskDueSchema = z.custom<ListTaskDue>().superRefine((due, ctx) => {
  if (due.kind === 'date' && due.day === '') {
    ctx.addIssue({
      code: 'custom',
      message: 'Choose the day this task is due.',
    });
  }
  if (due.kind === 'journal' && due.journal === null) {
    ctx.addIssue({
      code: 'custom',
      message: 'Choose the journal this task is due in.',
    });
  }
});

const createListTaskSchema = z.object({
  text: z.string().trim().min(1, 'Say what needs doing.'),
  list: listChoiceSchema,
  due: listTaskDueSchema,
  flagged: z.boolean(),
  icon: z.enum(TASK_ICONS).nullable(),
  contacts: z.array(chosenContactSchema),
});

type CreateListTaskFormValues = z.infer<typeof createListTaskSchema>;

/** The request's due fields: at most one, and none for no due. */
function dueAttributes(
  due: ListTaskDue
): { due_date: string } | { due_journal_id: number } | Record<never, never> {
  if (due.kind === 'date') return { due_date: due.day };
  if (due.kind === 'journal' && due.journal) {
    return { due_journal_id: Number(due.journal.id) };
  }
  return {};
}

/** The task's create attributes, naming only what the user set. */
function taskAttributes(
  values: CreateListTaskFormValues
): NewListTaskAttributes {
  return {
    text: values.text,
    ...dueAttributes(values.due),
    ...(values.flagged ? { flagged: true } : {}),
    ...(values.icon ? { icon: values.icon } : {}),
    ...(values.contacts.length
      ? { contact_ids: values.contacts.map(contact => Number(contact.id)) }
      : {}),
  };
}

export interface CreateListTaskFormProps {
  /** The task exists. Not called if the form has gone by the time it does. */
  readonly onCreated: () => void;
  /** The user abandoned the form. Nothing has been written. */
  readonly onCancel: () => void;
  /**
   * A save started (`true`) or settled (`false`). Reported before the request
   * leaves, and `false` again when the form unmounts.
   */
  readonly onBusyChange?: (busy: boolean) => void;
}

export function CreateListTaskForm({
  onCreated,
  onCancel,
  onBusyChange,
}: CreateListTaskFormProps) {
  const fieldIdPrefix = useId();
  const textInputId = `${fieldIdPrefix}-text`;
  const listInputId = `${fieldIdPrefix}-list`;
  const dueInputId = `${fieldIdPrefix}-due`;
  const contactsInputId = `${fieldIdPrefix}-contacts`;

  const form = useForm<CreateListTaskFormValues>({
    resolver: zodResolver(createListTaskSchema),
    // Only the text field registers an element react-hook-form could focus;
    // `focusFirstInvalid` reaches every field by its id instead.
    shouldFocusError: false,
    defaultValues: {
      text: '',
      list: null,
      due: { kind: 'none' },
      flagged: false,
      icon: null,
      contacts: [],
    },
  });

  // `useWatch` rather than `form.watch`, which makes the React Compiler skip
  // the component.
  const flagged = useWatch({ control: form.control, name: 'flagged' });
  const icon = useWatch({ control: form.control, name: 'icon' });

  // A list created by a submit whose task create then failed, and when it was
  // recorded. It stands in only until a listing is fetched after that: until
  // then the Select would hold a value it has no option for, and from then on
  // the listing is the truth, so a list archived elsewhere drops out.
  const [createdLists, setCreatedLists] = useState<
    readonly (ListOption & { readonly recordedAt: number })[]
  >([]);
  const listing = useTaskLists();
  const standIns = createdLists
    .filter(created => listing.dataUpdatedAt < created.recordedAt)
    .map(({ id, name }) => ({ id, name }));
  // A listing that failed offers New list… alone, beside a retry, rather
  // than loading forever.
  const listed =
    listing.data?.data.map(list => ({
      id: list.id,
      name: list.attributes.name,
    })) ?? (listing.isError ? [] : undefined);
  // A listing with no data yet still offers the lists this form created: a
  // query that never succeeded goes back to pending when it refetches.
  const lists = listed
    ? [
        ...listed,
        ...standIns.filter(created => !listed.some(l => l.id === created.id)),
      ]
    : standIns.length > 0
      ? standIns
      : undefined;

  const createOnNewList = useCreateListTaskOnNewList();
  const create = useCreateListTask();
  const busy = create.isPending || createOnNewList.isPending;

  useReportIdleOnLeave(onBusyChange);

  // Focus moves to the first field the schema refused: `FormMessage` is not a
  // live region, so moving into the field is what announces its message.
  const focusFirstInvalid: SubmitErrorHandler<
    CreateListTaskFormValues
  > = errors => {
    const list = form.getValues('list');
    const fieldIds: [keyof CreateListTaskFormValues, string][] = [
      ['text', textInputId],
      [
        'list',
        list?.kind === 'new' ? newListNameInputId(listInputId) : listInputId,
      ],
      ['due', dueInputId],
    ];
    const first = fieldIds.find(([field]) => errors[field]);
    if (first) document.getElementById(first[1])?.focus();
  };

  const onSaved = {
    onSuccess: () => onCreated(),
    onSettled: () => onBusyChange?.(false),
  };

  const onSubmit = (values: CreateListTaskFormValues) => {
    const choice = values.list;
    if (choice === null) return;

    onBusyChange?.(true);
    if (choice.kind === 'existing') {
      create.mutate(
        { listId: choice.listId, ...taskAttributes(values) },
        onSaved
      );
      return;
    }
    // The list, then the task, in one mutation that finishes even if the form
    // closes between them. When only the task is refused, the choice moves to
    // the created list, so a retry makes no second list.
    createOnNewList.mutate(
      { listName: choice.name.trim(), task: taskAttributes(values) },
      {
        ...onSaved,
        onError: error => {
          if (!(error instanceof ListCreatedTaskRefusedError)) return;
          const { list } = error;
          setCreatedLists(previous => [
            ...previous,
            { id: list.id, name: list.attributes.name, recordedAt: Date.now() },
          ]);
          form.setValue(
            'list',
            { kind: 'existing', listId: list.id },
            { shouldTouch: true }
          );
        },
      }
    );
  };

  return (
    <TaskFormShell
      form={form}
      onSubmit={onSubmit}
      onInvalid={focusFirstInvalid}
      busy={busy}
    >
      <TaskTextField
        control={form.control}
        name='text'
        inputId={textInputId}
        placeholder='Pack the tent'
        disabled={busy}
        className='h-11 md:h-9'
      />

      <FormField
        control={form.control}
        name='list'
        render={({ field }) => (
          <TaskListChoiceField
            inputId={listInputId}
            lists={lists}
            {...(listing.isError && !listing.isFetching
              ? { onRetryLoad: () => void listing.refetch() }
              : {})}
            value={field.value}
            onChange={choice => {
              field.onChange(choice);
              // Touched is what keeps a late default off the user's choice.
              field.onBlur();
            }}
            disabled={busy}
          />
        )}
      />

      <FormField
        control={form.control}
        name='due'
        render={({ field }) => (
          <ListTaskDueField
            inputId={dueInputId}
            value={field.value}
            onChange={field.onChange}
            disabled={busy}
          />
        )}
      />

      <TaskContactsField
        control={form.control}
        name='contacts'
        inputId={contactsInputId}
        disabled={busy}
      />

      <TaskFlagIconFields
        flagged={flagged}
        onFlaggedChange={next => form.setValue('flagged', next)}
        icon={icon}
        onIconChange={next => form.setValue('icon', next)}
        disabled={busy}
      />

      <TaskFormFooter onCancel={onCancel} busy={busy} />
    </TaskFormShell>
  );
}
