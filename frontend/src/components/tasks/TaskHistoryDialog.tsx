'use client';

import type { ComponentProps } from 'react';

import { HistoryDialog } from '@/components/history/HistoryDialog';
import { TaskActivityFeed } from '@/components/tasks/TaskActivityFeed';

type TaskHistoryDialogProps = Omit<
  ComponentProps<typeof HistoryDialog>,
  'subject' | 'description' | 'children'
> & {
  readonly taskId: string;
  readonly taskText: string;
};

/** A task's own history, opened over its details panel. */
export function TaskHistoryDialog({
  taskId,
  taskText,
  ...dialog
}: TaskHistoryDialogProps) {
  return (
    <HistoryDialog
      subject={taskText}
      description='Changes to this task, most recent first.'
      {...dialog}
    >
      <TaskActivityFeed taskId={taskId} title={null} />
    </HistoryDialog>
  );
}
