'use client';

import type { ComponentProps } from 'react';

import { ActivityFeed } from '@/components/history/ActivityFeed';
import { HistoryDialog } from '@/components/history/HistoryDialog';
import { useTaskListHistory } from '@/lib/api/task-lists';

type TaskListHistoryDialogProps = Omit<
  ComponentProps<typeof HistoryDialog>,
  'subject' | 'description' | 'children' | 'trigger'
> & {
  readonly listId: string;
  readonly listName: string;
};

/** A list's own history: created, renamed, icon, archived, journal link. */
export function TaskListHistoryDialog({
  listId,
  listName,
  ...dialog
}: TaskListHistoryDialogProps) {
  return (
    <HistoryDialog
      subject={listName}
      description='Changes to this list, most recent first.'
      {...dialog}
    >
      <ActivityFeed
        entity='task_list'
        entityId={listId}
        useHistory={useTaskListHistory}
        title={null}
      />
    </HistoryDialog>
  );
}
