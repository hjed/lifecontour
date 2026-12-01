/**
 * The inline status actions on a task row (**W24**).
 *
 * The wireframe draws one button — an `outline` `size="sm"` **Done** with a
 * check icon, top-right of the text row, wrapping under the text when the
 * column is narrow, and never navigating away. A journal shows tasks in every
 * status where the dashboard shows only live ones, so the same idiom carries
 * the way back from done and the ordinary cancel beside it.
 *
 * Two rules from the specification are built into what is offered:
 *
 * - **Cancel is the ordinary action and deletion is the exception** — "the UI
 *   should treat cancelling as the normal action and deletion as the
 *   exception". Delete is last, muted, icon-only, and behind a confirmation
 *   that says what cancelling would keep.
 * - **A cancelled journal-only task offers no status action.** The service
 *   gives it exactly one exit — retargeting onto a new future journal — and
 *   refuses both status calls out of it, so a button here could only draw a
 *   409. A task **on a list** is never refused a status change, so a done or
 *   cancelled one is reopened right here instead. The offer tables in
 *   `lib/task-display.ts` are where both rules live.
 *
 * That exit is `RetargetTaskDialog`, mounted here between the status actions
 * and the delete. It is not part of the status offer table — retargeting is
 * not a status transition, and it is offered in **every** status: on a live
 * task it extends a deadline, on a lapsed or cancelled one it is the
 * resurrection the specification names, and on a done one it is a reopen the
 * dialog confirms first. On a task on a list it is a plain reschedule that
 * keeps the status. It shares this group's in-flight guard, because it is a
 * write against the same task. It is withheld from a list task with no due
 * journal, and from a journal-only task missing either anchor (`canRetarget`).
 *
 * The remove-a-mention affordance is mounted here too, between the retarget
 * and the delete, and only on a row whose link role `linkRemovable` permits.
 * It sits inside this group rather than beside it so it shares the group's
 * `aria-busy` and the per-task in-flight lock — it is a write against the same
 * task as everything else here. It does **not** inherit the group's
 * `aria-describedby`: that names the commitment when the group is entered, and
 * a user tabbing straight to one button hears its name without the task, as
 * they already do for delete.
 *
 * The optimistic update and its rollback belong to `useUpdateTask`, not here:
 * the criterion pairs them with `invalidateAfterMutation`, which is the hook's
 * responsibility, and the retarget dialog and the dashboard reuse the same
 * hook.
 */

'use client';

import { TaskDetailsSheet } from '@/components/tasks/TaskDetailsSheet';
import { Ban, Check, RotateCcw, Trash2 } from 'lucide-react';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { DetachMentionButton } from '@/components/journals/DetachMentionButton';
import { RetargetTaskDialog } from '@/components/journals/RetargetTaskDialog';
import {
  useDeleteTask,
  useTaskWriteInFlight,
  useUpdateTask,
} from '@/lib/api/tasks';
import {
  canRetarget,
  deleteTaskDescription,
  linkRemovable,
  statusActions,
  type TaskStatusAction,
} from '@/lib/task-display';
import type { JournalTaskResource, TaskLinkRole } from '@/types/tasks';

interface JournalTaskActionsProps {
  /** The task these actions act on. */
  readonly task: JournalTaskResource;
  /** The journal being viewed — the other end of the link a remove breaks. */
  readonly journalId: string;
  /**
   * The role this row's link holds in this journal, which decides whether a
   * remove is offered.
   *
   * The row's group, not the task: a task can be due here *and* mentioned
   * here, in which case the listing renders it twice and only the mention is
   * removable.
   */
  readonly role: TaskLinkRole;
  /**
   * The id of the element carrying the task's text.
   *
   * Every row's buttons are named the same thing, so the group is *described*
   * by the commitment it belongs to rather than each button being given a
   * label long enough to identify it.
   */
  readonly describedById: string;
}

/** The glyph each action carries. W24 names the check; the rest follow it. */
const ACTION_ICONS: Record<TaskStatusAction['key'], typeof Check> = {
  done: Check,
  'not-done': RotateCcw,
  cancel: Ban,
};

export function JournalTaskActions({
  task,
  journalId,
  role,
  describedById,
}: JournalTaskActionsProps) {
  const update = useUpdateTask();
  const remove = useDeleteTask();

  // One write at a time per *task*, not per component instance. A task holding
  // two roles in this journal is rendered under both headings, so the same
  // commitment has two of these side by side; a guard reading only this
  // instance's `isPending` would leave the twin live, and its second click
  // would race the first write with the server's ordering deciding which move
  // survives. Two overlapping status calls decide against the same stale
  // reading, and the later one wins whatever the first was for.
  const writing = useTaskWriteInFlight(task.id);
  const onList = task.attributes.task_list_id !== null;
  const actions = statusActions(task.attributes.status, { onList });

  // The *group* carries the busy state, not the control that was pressed: the
  // optimistic patch flips the row to its new status before the request
  // settles, so the button that was clicked is gone by the time it does.
  return (
    <div
      role='group'
      aria-label='Task actions'
      aria-describedby={describedById}
      aria-busy={writing}
      // Every control here is at least 44px square on a phone, where the
      // row's compact buttons would otherwise be too small to tap reliably.
      // Set on the group's direct children so the retarget and detach
      // controls, which render their own buttons, are held to it too.
      className='flex flex-wrap items-center gap-1.5 max-sm:*:min-h-11 max-sm:*:min-w-11'
    >
      {actions.map(action => {
        const Icon = ACTION_ICONS[action.key];

        return (
          <Button
            key={action.key}
            type='button'
            variant='outline'
            size='sm'
            aria-label={action.accessibleName}
            disabled={writing}
            data-testid={`journal-task-action-${action.key}`}
            onClick={() => {
              update.mutate({ taskId: task.id, status: action.target });
            }}
          >
            <Icon aria-hidden='true' />
            {action.label}
          </Button>
        );
      })}

      {canRetarget(task.attributes) && (
        <RetargetTaskDialog task={task} disabled={writing} />
      )}

      {linkRemovable(role) && (
        <DetachMentionButton
          taskId={task.id}
          journalId={journalId}
          disabled={writing}
        />
      )}

      <TaskDetailsSheet task={task} disabled={writing} />

      <AlertDialog>
        <AlertDialogTrigger asChild>
          <Button
            type='button'
            variant='ghost'
            size='sm'
            aria-label='Delete task'
            disabled={writing}
            title='Delete task'
            data-testid='journal-task-action-delete'
            className='text-muted-foreground hover:text-destructive'
          >
            <Trash2 aria-hidden='true' />
          </Button>
        </AlertDialogTrigger>

        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this task?</AlertDialogTitle>
            <AlertDialogDescription>
              {deleteTaskDescription({ onList })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep task</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                remove.mutate(task.id);
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
