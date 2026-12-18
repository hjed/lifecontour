/** What a journal's page says about its lists, and which tasks they account for. */

import { openTasksSummary } from '@/lib/task-display';
import type { JournalTaskListResource } from '@/types/task-lists';
import { TaskStatus } from '@/types/tasks';

/**
 * Every task shown through one of the active lists, whatever its cached
 * status: a task just ticked stays on its list until the lists are re-read.
 */
export function activeListTaskIds(
  lists: readonly JournalTaskListResource[]
): ReadonlySet<string> {
  return new Set(
    lists
      .filter(list => !list.attributes.archived)
      .flatMap(list => list.attributes.open_tasks.map(task => task.id))
  );
}

/** "12 open · 1 overdue · 6 done", where done takes in cancelled tasks too. */
export function journalListSummary({
  attributes: { open_tasks, completed_task_count },
}: JournalTaskListResource): string {
  const tickedSinceRead = open_tasks.filter(
    task => task.attributes.status !== TaskStatus.NOT_DONE
  ).length;
  return `${openTasksSummary(open_tasks)} · ${completed_task_count + tickedSinceRead} done`;
}

/** An archived list's line: "Read-only · all 5 tasks closed". */
export function readOnlyListNote({
  attributes: { open_tasks, completed_task_count: closed },
}: JournalTaskListResource): string {
  const open = open_tasks.length;
  if (open > 0) {
    const done = closed > 0 ? ` · ${closed} done` : '';
    return `Read-only · ${open} open${done}`;
  }
  if (closed === 0) return 'Read-only · no tasks';
  if (closed === 1) return 'Read-only · its only task is closed';
  return `Read-only · all ${closed} tasks closed`;
}
