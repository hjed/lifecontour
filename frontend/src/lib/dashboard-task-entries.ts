/**
 * What the Tasks card draws a row for.
 *
 * A list surfaced through its journal costs the card **one** row however many
 * undated tasks it holds (spec *Tasks card*), so the card draws entries rather
 * than tasks: a task on its own, or a list's surfaced tasks together, at the
 * place the first of them arrived. The server sends those adjacent and in the
 * list's own order; grouping by list id keeps a straggler in its row anyway.
 */

import type {
  HomeDashboardTask,
  HomeDashboardTaskJournal,
  SurfacedDashboardTask,
} from '@/lib/api/home-dashboard';
import type { TaskListRef } from '@/types/task-lists';

export type DashboardTaskEntry =
  | { readonly kind: 'task'; readonly task: HomeDashboardTask }
  | {
      readonly kind: 'surfaced-list';
      readonly tasks: readonly [
        SurfacedDashboardTask,
        ...SurfacedDashboardTask[],
      ];
    };

export type SurfacedListEntry = Extract<
  DashboardTaskEntry,
  { kind: 'surfaced-list' }
>;

export function isSurfacedTask(
  task: HomeDashboardTask
): task is SurfacedDashboardTask {
  return task.surfacing_journal != null && task.task_list !== null;
}

export function groupDashboardEntries(
  tasks: readonly HomeDashboardTask[]
): DashboardTaskEntry[] {
  const entries: DashboardTaskEntry[] = [];
  const rowOfList = new Map<number, SurfacedDashboardTask[]>();

  for (const task of tasks) {
    if (!isSurfacedTask(task)) {
      entries.push({ kind: 'task', task });
      continue;
    }
    const row = rowOfList.get(task.task_list.id);
    if (row) {
      row.push(task);
      continue;
    }
    const tasksOfList: [SurfacedDashboardTask, ...SurfacedDashboardTask[]] = [
      task,
    ];
    rowOfList.set(task.task_list.id, tasksOfList);
    entries.push({ kind: 'surfaced-list', tasks: tasksOfList });
  }

  return entries;
}

export interface SurfacedList {
  readonly list: TaskListRef;
  readonly journal: HomeDashboardTaskJournal;
  /** The day the server placed the list's tasks on; they all share it. */
  readonly daysAway: number;
  readonly openCount: number;
}

export function surfacedListOf(entry: SurfacedListEntry): SurfacedList {
  const [first] = entry.tasks;
  return {
    list: first.task_list,
    journal: first.surfacing_journal,
    daysAway: first.days_away,
    openCount: entry.tasks.length,
  };
}
