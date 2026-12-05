'use client';

import type { ReactElement } from 'react';
import { SortableItem } from '@/components/ui/sortable';

interface SortableTaskRowItemProps {
  readonly taskId: string;
  /** The row's `<li>`, which stays a plain list item. */
  readonly children: ReactElement;
}

/**
 * Registers one task row with the list page's sortable. The row keeps its
 * list semantics; only its handle, when it has one, is a control.
 */
export function SortableTaskRowItem({
  taskId,
  children,
}: SortableTaskRowItemProps) {
  return (
    <SortableItem value={taskId} asChild>
      {children}
    </SortableItem>
  );
}
