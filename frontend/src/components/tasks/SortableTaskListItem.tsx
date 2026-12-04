'use client';

import type { ReactNode } from 'react';
import { SortableItem } from '@/components/ui/sortable';
import type { TaskListSummaryResource } from '@/types/task-lists';
import { DragHandle } from './DragHandle';

interface SortableTaskListItemProps {
  readonly list: TaskListSummaryResource;
  /** False while there is nothing to reorder it against. */
  readonly reorderable: boolean;
  readonly children: ReactNode;
}

/**
 * One list on the Tasks overview, moved by its handle. The item keeps its
 * list semantics: only the handle is a control.
 */
export function SortableTaskListItem({
  list,
  reorderable,
  children,
}: SortableTaskListItemProps) {
  return (
    <SortableItem value={list.id} asChild>
      <li
        data-testid={`task-list-item-${list.id}`}
        className='flex min-w-0 items-start gap-1 data-dragging:relative data-dragging:z-10 data-dragging:rounded-xl data-dragging:shadow-lg max-sm:items-center'
      >
        {reorderable && (
          <DragHandle
            label={`Reorder ${list.attributes.name}`}
            className='sm:mt-2'
          />
        )}
        <div className='h-full min-w-0 flex-1'>{children}</div>
      </li>
    </SortableItem>
  );
}
