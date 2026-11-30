import { useTaskListOpenTasks } from '@/lib/api/list-tasks';
import { TASK_LIST_NOT_FOUND } from '@/lib/api/task-lists';
import { TaskApiError } from '@/lib/api/tasks';
import type { TaskListSummaryResource } from '@/types/task-lists';
import {
  isListTask,
  TaskStatus,
  type ListTaskReadResource,
} from '@/types/tasks';

/**
 * What a Tasks overview card knows about a list's open tasks.
 *
 * Until the rows arrive, or when they cannot be read, the count is the
 * listing's own. `gone` is a list deleted after the listing was read.
 */
export type TaskListCardRows =
  | { readonly state: 'loading' | 'failed'; readonly openCount: number }
  | {
      readonly state: 'ready';
      readonly rows: readonly ListTaskReadResource[];
      readonly openCount: number;
      readonly overdueCount: number;
    }
  | { readonly state: 'gone' };

export function useTaskListCardRows(
  list: TaskListSummaryResource
): TaskListCardRows {
  const { data, error } = useTaskListOpenTasks(list.id);

  if (error instanceof TaskApiError && error.code === TASK_LIST_NOT_FOUND) {
    return { state: 'gone' };
  }
  if (!data) {
    return {
      state: error ? 'failed' : 'loading',
      openCount: list.attributes.open_task_count,
    };
  }

  const rows = data.data.filter(isListTask);
  const open = rows.filter(
    task => task.attributes.status === TaskStatus.NOT_DONE
  );
  return {
    state: 'ready',
    rows,
    openCount: open.length,
    overdueCount: open.filter(task => task.attributes.overdue).length,
  };
}
