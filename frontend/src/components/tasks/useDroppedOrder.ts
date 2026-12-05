import { useState } from 'react';

function sameOrder(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index]);
}

/**
 * The rows in the order the last drop left them, until the rows themselves
 * show that order or the move is released: a move's cache patch lands only
 * after its in-flight reads are cancelled, and without this the dropped row
 * would spring back for a frame. Rows that have come or gone since the drop
 * are shown as they are.
 */
export function useDroppedOrder<T extends { readonly id: string }>(
  rows: readonly T[]
) {
  const [dropped, setDropped] = useState<readonly string[] | null>(null);
  const ids = rows.map(row => row.id);

  if (dropped !== null && sameOrder(dropped, ids)) setDropped(null);

  const byId = new Map(rows.map(row => [row.id, row]));
  const shown =
    dropped !== null &&
    dropped.length === ids.length &&
    dropped.every(id => byId.has(id))
      ? dropped.flatMap(id => byId.get(id) ?? [])
      : rows;

  return {
    shown,
    hold: (order: readonly string[]) => setDropped(order),
    /**
     * Lets go of `order`, or of whatever is held. A drop's release names its
     * own order, so it leaves a newer drop's in place.
     */
    release: (order?: readonly string[]) =>
      setDropped(held => (order === undefined || held === order ? null : held)),
  };
}
