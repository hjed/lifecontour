import type { Active, Announcements, Over } from '@dnd-kit/core';
import { planTaskDrop } from '@/lib/list-task-order';
import type { ListTaskReadResource } from '@/types/tasks';

const KEYS =
  'Use the up and down arrow keys to move it, Space or Enter to drop it, or Escape to cancel.';

function sortableIndex(entry: Active | Over | null): number | undefined {
  const index: unknown = entry?.data.current?.sortable?.index;
  return typeof index === 'number' ? index : undefined;
}

/**
 * What a screen reader hears while a task is moved on the list page. A drop
 * says where the task really lands, which can differ from where it was let go:
 * past only ticked rows it stays put, and under a ticked row it goes above it.
 */
export function taskReorderAnnouncements(
  rows: readonly ListTaskReadResource[]
): Announcements {
  const total = rows.length;
  const textOf = (id: Active['id']) =>
    rows.find(row => row.id === String(id))?.attributes.text ?? String(id);
  const placeOf = (active: Active) => (sortableIndex(active) ?? 0) + 1;
  let lastOverIndex: number | undefined;

  return {
    onDragStart({ active }) {
      lastOverIndex = sortableIndex(active);
      return `Grabbed ${textOf(active.id)}, position ${placeOf(active)} of ${total}. ${KEYS}`;
    },
    onDragOver({ active, over }) {
      const overIndex = sortableIndex(over);
      if (overIndex === lastOverIndex) return undefined;
      lastOverIndex = overIndex;
      if (overIndex === undefined) {
        return `${textOf(active.id)} is outside the list.`;
      }
      return `${textOf(active.id)}, position ${overIndex + 1} of ${total}.`;
    },
    onDragEnd({ active, over }) {
      const overIndex = sortableIndex(over);
      const taskId = String(active.id);
      const drop =
        overIndex === undefined
          ? undefined
          : planTaskDrop(rows, taskId, overIndex);
      if (!drop?.moves) {
        return `Dropped ${textOf(active.id)}. It stays at position ${placeOf(active)} of ${total}.`;
      }
      return `Dropped ${textOf(active.id)} at position ${drop.order.indexOf(taskId) + 1} of ${total}.`;
    },
    onDragCancel({ active }) {
      return `Cancelled. ${textOf(active.id)} is back at position ${placeOf(active)} of ${total}.`;
    },
  };
}
