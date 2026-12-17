/**
 * Ticks a task off from inside a surfaced list's row on the Tasks card.
 *
 * The checkbox counterpart of `DashboardTaskActions`' Done button, on the same
 * `useUpdateTask` write: a dashboard task is always not done, so it only ever
 * ticks forward, and the hook's optimistic removal takes it off the card.
 * `onTicked` fires as it does, so the card can place focus before this
 * unmounts.
 */

'use client';

import { Checkbox } from '@/components/ui/checkbox';
import { useTaskWriteInFlight, useUpdateTask } from '@/lib/api/tasks';
import { MARK_DONE } from '@/lib/task-display';

interface DashboardTaskCheckboxProps {
  readonly taskId: number;
  readonly text: string;
  readonly onTicked: () => void;
}

export function DashboardTaskCheckbox({
  taskId,
  text,
  onTicked,
}: DashboardTaskCheckboxProps) {
  const update = useUpdateTask();
  const id = String(taskId);
  const writing = useTaskWriteInFlight(id);

  return (
    <Checkbox
      checked={false}
      onCheckedChange={checked => {
        if (checked !== true || writing) return;
        onTicked();
        update.mutate({ taskId: id, status: MARK_DONE.target });
      }}
      aria-label={`Done: ${text}`}
      aria-busy={writing}
      aria-disabled={writing || undefined}
      className='after:-inset-[15px]'
    />
  );
}
