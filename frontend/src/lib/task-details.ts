/**
 * What the task details panel edits: the contact links and unlinks a Save
 * sends, the one `PATCH`, and the move or removal that follows it when the
 * task changes list.
 *
 * The panel opens on a task's list, due, flag, icon and contacts and compares what the user
 * leaves in the form with **what it opened on**, not with the task as it reads
 * now: a refetch landing while the panel is open must not turn a field the user
 * never touched into a change that reverts someone else's.
 */

import type { ChosenContact } from '@/components/tasks/TaskContactsField';
import type { FutureJournalOption } from '@/lib/future-journals';
import type { ListTaskDue } from '@/lib/list-task-due';
import type { TaskIcon } from '@/types/task-icons';
import {
  TaskStatus,
  type TaskChangeSet,
  type TaskJournalRef,
  type TaskReadAttributes,
} from '@/types/tasks';

/** The panel's "No list (journal task)". */
export interface NoListChoice {
  readonly kind: 'none';
}

/** Where the panel puts the task: on one of the user's lists, or on none. */
export type TaskPlacement =
  { readonly kind: 'existing'; readonly listId: string } | NoListChoice;

/** The write that follows a Save when the task changes list. */
export type TaskListRelocation =
  | { readonly kind: 'move'; readonly taskListId: string }
  | { readonly kind: 'remove' };

export interface TaskDetailsValues {
  readonly list: TaskPlacement;
  readonly due: ListTaskDue;
  readonly flagged: boolean;
  readonly icon: TaskIcon | null;
  readonly contacts: ChosenContact[];
}

/** The contacts a Save links and unlinks, one request each. */
export interface TaskContactChanges {
  readonly link: readonly ChosenContact[];
  readonly unlink: readonly ChosenContact[];
}

/** One contact write that has landed. */
export interface ContactWrite {
  readonly kind: 'link' | 'unlink';
  readonly contact: ChosenContact;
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

function openedPlacement(attributes: TaskReadAttributes): TaskPlacement {
  return attributes.task_list_id === null
    ? { kind: 'none' }
    : { kind: 'existing', listId: String(attributes.task_list_id) };
}

/** The values the panel opens on. A journal-only task has no due to edit here. */
export function detailsFormValues(
  attributes: TaskReadAttributes
): TaskDetailsValues {
  return {
    list: openedPlacement(attributes),
    due: openedDue(attributes),
    flagged: attributes.flagged,
    icon: attributes.icon,
    contacts: attributes.contacts.map(contact => ({
      id: String(contact.id),
      name: contact.display_name,
    })),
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
 * Whether a Save's `PATCH` may name the due: only for a task that opened on a
 * list and stays on one. A journal-only task's due journal is moved by a
 * retarget, which the panel does not offer, and a task leaving its list keeps
 * the due journal its removal needs.
 */
function sendsDue(opened: TaskDetailsValues, values: TaskDetailsValues) {
  return opened.list.kind === 'existing' && values.list.kind === 'existing';
}

/** Only what the user changed since the panel opened, or `null` when nothing did. */
export function taskDetailsChanges(
  opened: TaskDetailsValues,
  values: TaskDetailsValues
): TaskChangeSet | null {
  const due = sendsDue(opened, values)
    ? dueChange(opened.due, values.due)
    : null;
  const iconChanged = values.icon !== opened.icon;
  const icon = iconChanged ? { icon: values.icon } : {};

  if (values.flagged !== opened.flagged) {
    return { ...due, ...icon, flagged: values.flagged };
  }
  if (iconChanged) return { ...due, icon: values.icon };
  return due;
}

/**
 * What a retry compares against once a Save's `PATCH` has landed but its move
 * or removal was refused: the edits the `PATCH` sent, on the list the task is
 * still on, and the opened due wherever the `PATCH` could not send one.
 */
export function detailsAfterPatch(
  opened: TaskDetailsValues,
  saved: TaskDetailsValues
): TaskDetailsValues {
  const due = sendsDue(opened, saved) ? saved.due : opened.due;
  return { ...saved, list: opened.list, due, contacts: opened.contacts };
}

function without(
  contacts: readonly ChosenContact[],
  others: readonly ChosenContact[]
): ChosenContact[] {
  return contacts.filter(
    contact => !others.some(other => other.id === contact.id)
  );
}

/**
 * The contacts to link and unlink since the panel opened, or `null` when the
 * set is the same, whatever its order.
 */
export function taskContactChanges(
  opened: TaskDetailsValues,
  values: TaskDetailsValues
): TaskContactChanges | null {
  const link = without(values.contacts, opened.contacts);
  const unlink = without(opened.contacts, values.contacts);
  return link.length === 0 && unlink.length === 0 ? null : { link, unlink };
}

/**
 * What a retry compares against once one contact write has landed: the
 * opened values with that contact linked or unlinked, so the next Save sends
 * only what is still outstanding.
 */
export function detailsAfterContactWrite(
  opened: TaskDetailsValues,
  { kind, contact }: ContactWrite
): TaskDetailsValues {
  const others = without(opened.contacts, [contact]);
  return {
    ...opened,
    contacts: kind === 'link' ? [...others, contact] : others,
  };
}

/** The move or removal a Save sends after its `PATCH`, or `null` for none. */
export function taskListRelocation(
  opened: TaskDetailsValues,
  values: TaskDetailsValues
): TaskListRelocation | null {
  if (values.list.kind === 'none') {
    return opened.list.kind === 'none' ? null : { kind: 'remove' };
  }
  if (
    opened.list.kind === 'existing' &&
    opened.list.listId === values.list.listId
  ) {
    return null;
  }
  return { kind: 'move', taskListId: values.list.listId };
}

/**
 * Whether the task may leave its list: only a list task holding both a
 * creating and a due journal can become journal-only.
 */
export function canLeaveList(attributes: TaskReadAttributes): boolean {
  return (
    attributes.task_list_id !== null &&
    attributes.creating_journal !== null &&
    attributes.due_journal !== null
  );
}

/**
 * Whether a task leaving its list will be lapsed the moment it does, judged
 * on the status it will have then. A task that can leave is due in a journal,
 * so its `overdue` already says that journal has ended — the lapse rule's own
 * day test; a cancelled due journal leaves a list task undated, but lapses a
 * journal-only one.
 */
export function removalLeavesLapsed(
  attributes: TaskReadAttributes,
  finalStatus: TaskStatus
): boolean {
  return (
    finalStatus === TaskStatus.NOT_DONE &&
    (attributes.overdue || attributes.due_journal?.cancelled === true)
  );
}
