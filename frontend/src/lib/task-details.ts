/**
 * What the task details panel edits, and the one `PATCH` a Save sends.
 *
 * The panel opens on a task's due, flag and icon and compares what the user
 * leaves in the form with **what it opened on**, not with the task as it reads
 * now: a refetch landing while the panel is open must not turn a field the user
 * never touched into a change that reverts someone else's.
 */

import type { FutureJournalOption } from '@/lib/future-journals';
import type { ListTaskDue } from '@/lib/list-task-due';
import type { TaskIcon } from '@/types/task-icons';
import type {
  TaskChangeSet,
  TaskJournalRef,
  TaskReadAttributes,
} from '@/types/tasks';

export interface TaskDetailsValues {
  readonly due: ListTaskDue;
  readonly flagged: boolean;
  readonly icon: TaskIcon | null;
}

type DueChange =
  | { readonly due_date: string | null }
  | { readonly due_journal_id: number | null };

/**
 * A task's due journal as the journal picker's option. A read carries the
 * journal's day but not its start instant, so the day orders it.
 */
export function dueJournalOption(journal: TaskJournalRef): FutureJournalOption {
  return {
    id: String(journal.id),
    title: journal.title,
    date: journal.date,
    startsAt: journal.date,
    cancelled: journal.cancelled,
  };
}

function openedDue(attributes: TaskReadAttributes): ListTaskDue {
  if (attributes.task_list_id === null) return { kind: 'none' };
  if (attributes.due_date !== null) {
    return { kind: 'date', day: attributes.due_date };
  }
  if (attributes.due_journal !== null) {
    return {
      kind: 'journal',
      journal: dueJournalOption(attributes.due_journal),
    };
  }
  return { kind: 'none' };
}

/** The values the panel opens on. A journal-only task has no due to edit here. */
export function detailsFormValues(
  attributes: TaskReadAttributes
): TaskDetailsValues {
  return {
    due: openedDue(attributes),
    flagged: attributes.flagged,
    icon: attributes.icon,
  };
}

function sameDue(opened: ListTaskDue, due: ListTaskDue): boolean {
  switch (due.kind) {
    case 'none':
      return opened.kind === 'none';
    case 'date':
      return opened.kind === 'date' && opened.day === due.day;
    case 'journal':
      return (
        opened.kind === 'journal' && opened.journal?.id === due.journal?.id
      );
  }
}

/**
 * The one field that moves the due. Setting a day or a journal replaces the
 * other on the server, so only clearing needs to name the kind it clears.
 */
function dueChange(opened: ListTaskDue, due: ListTaskDue): DueChange | null {
  if (sameDue(opened, due)) return null;
  switch (due.kind) {
    case 'none':
      return opened.kind === 'journal'
        ? { due_journal_id: null }
        : { due_date: null };
    case 'date':
      return { due_date: due.day };
    case 'journal':
      return due.journal ? { due_journal_id: Number(due.journal.id) } : null;
  }
}

/**
 * Only what the user changed since the panel opened, or `null` when nothing
 * did. A journal-only task (`onList` false) never names a due: its due journal
 * is moved by a retarget, which the panel does not offer.
 */
export function taskDetailsChanges(
  opened: TaskDetailsValues,
  values: TaskDetailsValues,
  onList: boolean
): TaskChangeSet | null {
  const due = onList ? dueChange(opened.due, values.due) : null;
  const iconChanged = values.icon !== opened.icon;
  const icon = iconChanged ? { icon: values.icon } : {};

  if (values.flagged !== opened.flagged) {
    return { ...due, ...icon, flagged: values.flagged };
  }
  if (iconChanged) return { ...due, icon: values.icon };
  return due;
}
