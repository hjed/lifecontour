import { useState } from 'react';
import type { TaskListSummaryResource } from '@/types/task-lists';

function sameOrder(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index]);
}

/**
 * The listing in the order the last drop left it, until the listing itself
 * shows that order or the move is released: the move's cache patch lands
 * only after its in-flight reads are cancelled, and without this the dropped
 * list would spring back for a frame. A listing whose lists have changed
 * since the drop is shown as it is.
 */
export function useDroppedOrder(lists: readonly TaskListSummaryResource[]) {
  const [dropped, setDropped] = useState<readonly string[] | null>(null);
  const ids = lists.map(list => list.id);

  if (dropped !== null && sameOrder(dropped, ids)) setDropped(null);

  const byId = new Map(lists.map(list => [list.id, list]));
  const shown =
    dropped !== null &&
    dropped.length === ids.length &&
    dropped.every(id => byId.has(id))
      ? dropped.flatMap(id => byId.get(id) ?? [])
      : lists;

  return {
    shown,
    hold: (order: readonly string[]) => setDropped(order),
    release: () => setDropped(null),
  };
}
