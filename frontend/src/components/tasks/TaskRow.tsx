import { useId } from 'react';
import { ContactAvatarStack } from '@/components/contacts/ContactAvatarStack';
import { Badge } from '@/components/ui/badge';
import { formatIsoShortWeekdayDate } from '@/lib/date-utils';
import { useTaskWriteInFlight } from '@/lib/api/tasks';
import { overdueWording } from '@/lib/task-display';
import { TaskStatus, type ListTaskReadResource } from '@/types/tasks';
import { DragHandle } from './DragHandle';
import { JournalRefLink } from './JournalRefLink';
import { SortableTaskRowItem } from './SortableTaskRowItem';
import { TaskDetailsSheet } from './TaskDetailsSheet';
import { TaskFlagMarker } from './TaskFlagMarker';
import { TaskIconMarker } from './TaskIconMarker';
import { TaskRowPlainText, TaskRowText } from './TaskRowText';
import { TaskStatusCheckbox } from './TaskStatusCheckbox';

const CONTACT_NOUN = { one: 'contact', many: 'contacts' } as const;

interface TaskRowProps {
  readonly task: ListTaskReadResource;
  /** Shown but not actionable: the task's list is archived. */
  readonly readOnly?: boolean;
  /**
   * The row is one of the list page's sortable rows. `handle` says whether it
   * may be moved now; it is still registered when it may not, so the rows
   * dnd-kit lays out are the rows on the page.
   */
  readonly sortable?: { readonly handle: boolean };
}

export function TaskRow({ task, readOnly = false, sortable }: TaskRowProps) {
  const { status, icon, flagged, due_date, due_journal, overdue, contacts } =
    task.attributes;
  const cancelledId = useId();
  const writing = useTaskWriteInFlight(task.id);
  const cancelled = status === TaskStatus.CANCELLED;
  const overdueMarker =
    overdue && status === TaskStatus.NOT_DONE
      ? overdueWording(task.attributes)
      : null;
  const dueDate = overdueMarker ? null : due_date;

  const row = (
    <li
      data-testid={`task-row-${task.id}`}
      data-task-id={task.id}
      className='border-border data-dragging:bg-background flex min-h-14 items-center gap-3 border-b py-2 data-dragging:relative data-dragging:z-10 data-dragging:opacity-100 data-dragging:shadow-lg'
    >
      {sortable &&
        (sortable.handle && !writing ? (
          <DragHandle label={`Reorder ${task.attributes.text}`} />
        ) : (
          <span
            aria-hidden='true'
            data-testid='task-row-handle-space'
            className='size-8 shrink-0 max-sm:size-11'
          />
        ))}
      <span className='flex size-11 shrink-0 items-center justify-center'>
        <TaskStatusCheckbox
          task={task}
          disabled={readOnly}
          {...(cancelled ? { describedById: cancelledId } : {})}
        />
      </span>
      {icon && <TaskIconMarker icon={icon} testId='task-row-icon' />}
      <div className='min-w-0 flex-1'>
        {readOnly ? (
          <TaskRowPlainText task={task} />
        ) : (
          <TaskRowText task={task} />
        )}
        <div className='text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-1 text-xs empty:hidden'>
          {overdueMarker && (
            <Badge
              data-testid='task-row-overdue'
              variant='destructive'
              title={overdueMarker.description}
            >
              {overdueMarker.label}
            </Badge>
          )}
          {dueDate && (
            <Badge data-testid='task-row-due-date' variant='outline'>
              <time dateTime={dueDate}>
                {formatIsoShortWeekdayDate(dueDate)}
              </time>
            </Badge>
          )}
          {due_journal && (
            <JournalRefLink
              journal={due_journal}
              testId='task-row-due-journal'
            />
          )}
          {cancelled && (
            <Badge id={cancelledId} variant='secondary'>
              Cancelled
            </Badge>
          )}
        </div>
      </div>
      {flagged && <TaskFlagMarker />}
      <ContactAvatarStack
        people={contacts.map(contact => ({
          id: contact.id,
          name: contact.display_name,
          photoUrl: contact.photo_url ?? null,
        }))}
        label='Contacts'
        noun={CONTACT_NOUN}
        testId='task-row-contacts'
      />
      {!readOnly && <TaskDetailsSheet task={task} disabled={writing} />}
    </li>
  );

  return sortable ? (
    <SortableTaskRowItem taskId={task.id}>{row}</SortableTaskRowItem>
  ) : (
    row
  );
}
