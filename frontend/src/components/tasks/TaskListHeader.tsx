import type { ReactNode } from 'react';

import { openTasksSummary } from '@/lib/task-display';
import type { TaskListAttributes } from '@/types/task-lists';
import type { ListTaskReadResource, TaskJournalRef } from '@/types/tasks';
import { JournalRefLink } from './JournalRefLink';
import { TaskIconGlyph } from './TaskIconGlyph';

interface TaskListHeaderProps extends Pick<
  TaskListAttributes,
  'name' | 'icon'
> {
  readonly tasks: readonly ListTaskReadResource[];
  /** The list's associated journal, linked under its name; `null` for none. */
  readonly journal: TaskJournalRef | null;
  /** The list's actions, to the right of its name. */
  readonly actions?: ReactNode;
}

export function TaskListHeader({
  name,
  icon,
  tasks,
  journal,
  actions,
}: TaskListHeaderProps) {
  return (
    <div className='flex items-center gap-4'>
      {icon && (
        <span
          data-testid='task-list-icon'
          className='bg-muted text-foreground flex size-11 shrink-0 items-center justify-center rounded-lg'
        >
          <TaskIconGlyph icon={icon} className='size-5' />
        </span>
      )}
      <div className='min-w-0 flex-1'>
        <h1 className='text-2xl font-semibold wrap-anywhere'>{name}</h1>
        <p
          data-testid='task-list-summary'
          className='text-muted-foreground text-sm'
        >
          {openTasksSummary(tasks)}
        </p>
        {journal ? (
          <p className='text-sm'>
            <JournalRefLink journal={journal} testId='task-list-journal' />
          </p>
        ) : (
          <p className='text-muted-foreground text-sm max-sm:hidden'>
            Not linked to a journal
          </p>
        )}
      </div>
      {actions}
    </div>
  );
}
