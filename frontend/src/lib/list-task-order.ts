import { moveAfter, moveToIndex } from '@/lib/api/cached-order';
import { TaskStatus } from '@/types/tasks';

/** A row on a list page: its id and whether it is still open. */
interface OrderedRow {
  readonly id: string;
  readonly attributes: { readonly status: TaskStatus };
}

function openTaskAbove(
  rows: readonly OrderedRow[],
  taskId: string
): string | null {
  const above = rows.slice(
    0,
    rows.findIndex(row => row.id === taskId)
  );
  const open = above.filter(
    row => row.attributes.status === TaskStatus.NOT_DONE
  );
  return open[open.length - 1]?.id ?? null;
}

/**
 * The open task a reorder places `taskId` after once it is dropped at
 * `overIndex`, or `null` for the top.
 *
 * A row ticked done stays on the page until the list is re-read, and the
 * server places a task only after an open one, so such rows are passed over.
 */
export function reorderAnchor(
  rows: readonly OrderedRow[],
  taskId: string,
  overIndex: number
): string | null {
  return openTaskAbove(moveToIndex(rows, taskId, overIndex), taskId);
}

/** The open task `taskId` sits after now, or `null` when none is above it. */
export function currentAnchor(
  rows: readonly OrderedRow[],
  taskId: string
): string | null {
  return openTaskAbove(rows, taskId);
}

/** What a drop does: whether it moves the task, after which task, and the order then shown. */
export interface TaskDrop {
  readonly moves: boolean;
  readonly afterTaskId: string | null;
  readonly order: readonly string[];
}

/**
 * Where a task dropped at `overIndex` lands. It moves only when that changes
 * the open task it follows; it is then shown directly after that task, as the
 * server places it, which is above any ticked rows the drop passed.
 */
export function planTaskDrop(
  rows: readonly OrderedRow[],
  taskId: string,
  overIndex: number
): TaskDrop {
  const afterTaskId = reorderAnchor(rows, taskId, overIndex);
  const moves = afterTaskId !== currentAnchor(rows, taskId);
  const shown = moves ? moveAfter(rows, taskId, afterTaskId) : rows;
  return { moves, afterTaskId, order: shown.map(row => row.id) };
}
