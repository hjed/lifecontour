import {
  TaskStatus,
  type ListTaskReadAttributes,
  type ListTaskReadResource,
  type TaskReadAttributes,
  type TaskReadResource,
} from '@/types/tasks';
import type {
  ArchivedTaskListSummaryAttributes,
  ArchivedTaskListSummaryResource,
  JournalTaskListAttributes,
  JournalTaskListResource,
  TaskListAttributes,
  TaskListRef,
  TaskListResource,
  TaskListSummaryAttributes,
  TaskListSummaryResource,
} from '@/types/task-lists';

type ResourceOverrides<A> = Partial<A> & { id?: string };

/**
 * A task as a read surface returns it: not done, on no list, in no journal,
 * with no contacts. Each test states only the attributes it is about.
 */
export function createMockTaskRead(
  partial?: ResourceOverrides<TaskReadAttributes>
): TaskReadResource {
  const { id = '1', ...attributes } = partial ?? {};

  return {
    type: 'tasks',
    id,
    attributes: {
      text: 'Print the permit',
      status: TaskStatus.NOT_DONE,
      creating_journal_id: null,
      due_journal_id: null,
      intermediate_journal_ids: [],
      task_list_id: null,
      due_date: null,
      flagged: false,
      icon: null,
      creating_journal: null,
      due_journal: null,
      intermediate_journals: [],
      task_list: null,
      contacts: [],
      lapsed: false,
      lapse_reason: null,
      overdue: false,
      ...attributes,
    },
  };
}

export const PACKING_LIST = {
  id: 7,
  name: 'Packing',
  icon: null,
  archived: false,
} as const satisfies TaskListRef;

/** An undated open task on list 7, "Packing", in no journal. */
export function createMockListTaskRead(
  partial?: ResourceOverrides<ListTaskReadAttributes>
): ListTaskReadResource {
  const task_list = partial?.task_list ?? PACKING_LIST;
  const task_list_id = partial?.task_list_id ?? task_list.id;
  const { id, attributes } = createMockTaskRead(partial);

  return {
    type: 'tasks',
    id,
    attributes: { ...attributes, task_list, task_list_id },
  };
}

/** List 7, "Packing", active, with no icon, as a read or a write answers it. */
export function createMockTaskList(
  partial?: ResourceOverrides<TaskListAttributes>
): TaskListResource {
  const { id = '7', ...attributes } = partial ?? {};

  return {
    type: 'task-lists',
    id,
    attributes: {
      name: 'Packing',
      icon: null,
      position: 0,
      archived: false,
      archived_at: null,
      associated_journal_id: null,
      associated_journal: null,
      created_at: '2026-11-20T00:00:00Z',
      updated_at: '2026-11-20T00:00:00Z',
      ...attributes,
    },
  };
}

/** List 7, "Packing", as the listing answers it: active, no icon, nothing open. */
export function createMockTaskListSummary(
  partial?: ResourceOverrides<TaskListSummaryAttributes>
): TaskListSummaryResource {
  const { open_task_count = 0, ...rest } = partial ?? {};
  const { attributes, ...list } = createMockTaskList(rest);

  return { ...list, attributes: { ...attributes, open_task_count } };
}

/**
 * List 7, "Packing", as the archived listing answers it: archived on
 * 2 Oct 2026 at 03:00 UTC, with nothing open.
 */
export function createMockArchivedTaskList(
  partial?: ResourceOverrides<ArchivedTaskListSummaryAttributes>
): ArchivedTaskListSummaryResource {
  const { archived_at = '2026-10-02T03:00:00Z', ...rest } = partial ?? {};
  const { attributes, ...list } = createMockTaskListSummary(rest);

  return {
    ...list,
    attributes: { ...attributes, archived: true, archived_at },
  };
}

/** List 7, "Packing", as its journal's page reads it: active, with no tasks. */
export function createMockJournalTaskList(
  partial?: ResourceOverrides<
    Omit<JournalTaskListAttributes, 'open_task_count'>
  >
): JournalTaskListResource {
  const { open_tasks = [], completed_task_count = 0, ...rest } = partial ?? {};
  const { attributes, ...list } = createMockTaskListSummary({
    ...rest,
    open_task_count: open_tasks.length,
  });

  return {
    ...list,
    attributes: { ...attributes, completed_task_count, open_tasks },
  };
}
