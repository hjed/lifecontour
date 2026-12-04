/**
 * How a task's history entry reads, on each of the two feeds it can appear on.
 *
 * Pure functions rather than logic inside `ActivityItem`, for the reason
 * `lib/task-display.ts` gives about the lapse wording: what an entry *says* is
 * a product rule — the specification's *Where tasks appear* turns on the
 * contact entry reading as a record rather than an offer — and a pure function
 * is what lets a test assert it without rendering a component.
 *
 * Two properties are load-bearing.
 *
 * **It is gated on `entity_type`, not on the field name.** The marker
 * vocabulary is shared across domains: a journal writes `__created__`, and a
 * contact records its own creation as `field_name="status"` carrying
 * `"created"`. Wording by field name alone would relabel another domain's rows
 * — the contact one silently, because `status` is a name a task uses too.
 *
 * **The same row reads differently depending on which feed it is in.** A task's
 * contact membership is projected once, onto the task
 * (`entity_type='task'`, `field_name='contact:{id}'`), and it is read from both
 * ends: on the task's own history the interesting party is the person, and on
 * the person's history it is the task. Neither wording names the other by id,
 * because the only id on the row is the *contact's* — meaningless on their own
 * page, and no use on the task's.
 */

import { TaskStatus } from '@/types/tasks';
import { formatIsoDate } from '@/lib/date-utils';
import { statusWording } from '@/lib/task-display';
import {
  TASK_ICON_DISPLAY,
  type TaskIconDisplay,
} from '@/lib/task-icon-display';

/** The entity whose history is being displayed. */
export type HistoryEntity = 'contact' | 'journal' | 'task' | 'task_list';

/** What an entry's icon says happened: a value appeared, changed or went. */
export type ActivityKind = 'created' | 'updated' | 'deleted';

/** The parts of a history row the wording depends on. */
export interface HistoryRowSubject {
  readonly entity_type: string;
  readonly field_name: string;
  readonly old_value: string | null;
  readonly new_value: string | null;
  /** The task's name, supplied by the read when the row cannot carry it. */
  readonly entity_label?: string | null;
}

const TASK_ENTITY_TYPE = 'task';
const CREATED_MARKER = '__created__';
const DELETED_MARKER = '__deleted__';
const CONTACT_FIELD_PREFIX = 'contact:';
const JOURNAL_FIELD_PREFIX = 'journal:';

/** Word a task status value the way every other task surface words it. */
function status(value: string | null): string {
  return value ? statusWording(value as TaskStatus) : 'unknown';
}

/**
 * Describe a task history row, or `null` to leave it to the generic wording.
 *
 * `null` is returned for every row this function has nothing better to say
 * about — another domain's row, and a task's own `text` change, which
 * `formatActivityDescription` already renders as
 * *Changed Text from "…" to "…"*.
 */
export function taskEntryDescription(
  row: HistoryRowSubject,
  surface: HistoryEntity
): string | null {
  if (row.entity_type !== TASK_ENTITY_TYPE) return null;

  const { field_name, old_value, new_value } = row;

  /**
   * Append the task's name when the read supplied one.
   *
   * A task has no route, so this is the only thing that turns "Linked to a
   * task" into a record of something. The label is absent while projection
   * catches up, and the unnamed wording is the honest answer then — a
   * placeholder would claim the task has no name rather than that we do not
   * know it yet.
   */
  function named(description: string): string {
    return row.entity_label
      ? `${description}: “${row.entity_label}”`
      : description;
  }

  if (field_name === CREATED_MARKER) {
    return new_value ? `Task created: “${new_value}”` : 'Task created';
  }

  if (field_name === DELETED_MARKER) return named('Task deleted');

  if (field_name === 'status') {
    return `Status changed from ${status(old_value)} to ${status(new_value)}`;
  }

  // The values are journal ids, which name nothing a reader can use: the
  // journal the task moved to is on the row itself, not in its history. A
  // list task's due journal can be set or cleared, so the line says which.
  if (field_name === 'due_journal_id') {
    if (old_value === null) return 'Due journal set';
    if (new_value === null) return 'Due journal cleared';
    return 'Due journal changed';
  }

  // Only a journal merge produces this row. The creating journal is set once
  // and never changed by any task operation, so a merge absorbing it is the
  // sole way the value moves — and a change to the one field the specification
  // calls immutable is exactly what a history exists to record.
  if (field_name === 'creating_journal_id') return 'Creating journal changed';

  // The flag is stored as the backend's `str(bool)`, so "True" is the flagged
  // side. Named on a contact's feed, where the reader needs to know which task.
  if (field_name === 'flagged') {
    const description = new_value === 'True' ? 'Flagged' : 'Unflagged';
    return surface === 'contact' ? named(description) : description;
  }

  // Icon keys are stable identifiers, not wording, so the line says what
  // happened rather than quoting the key.
  if (field_name === 'icon') {
    let description = 'Icon changed';
    if (old_value === null) description = 'Icon set';
    else if (new_value === null) description = 'Icon cleared';
    return surface === 'contact' ? named(description) : description;
  }

  // A list task's due date is stored as its ISO day and formatted as a
  // calendar day, so it reads as the day the user chose in any timezone.
  if (field_name === 'due_date') {
    let description: string;
    if (old_value === null && new_value !== null) {
      description = `Due date set to ${formatIsoDate(new_value)}`;
    } else if (old_value !== null && new_value !== null) {
      description = `Due date changed from ${formatIsoDate(old_value)} to ${formatIsoDate(new_value)}`;
    } else {
      description = 'Due date cleared';
    }
    return surface === 'contact' ? named(description) : description;
  }

  // The values are list ids, which name nothing a reader can use; the list the
  // task is on now is on the task itself. Named on a contact's feed, as above.
  if (field_name === 'task_list_id') {
    let description = 'Moved to another list';
    if (old_value === null) description = 'Added to a list';
    else if (new_value === null) description = 'Removed from its list';
    return surface === 'contact' ? named(description) : description;
  }

  if (field_name.startsWith(JOURNAL_FIELD_PREFIX)) {
    return new_value ? 'Linked to a journal' : 'Unlinked from a journal';
  }

  if (field_name.startsWith(CONTACT_FIELD_PREFIX)) {
    if (surface === 'contact') {
      return named(new_value ? 'Linked to a task' : 'Unlinked from a task');
    }
    // Not named on the task's own feed: the reader is looking at the task.
    return new_value ? 'Linked a contact' : 'Unlinked a contact';
  }

  return null;
}

/** A list history row's wording, and the icon it is drawn with. */
export interface TaskListEntry {
  readonly description: string;
  readonly kind: ActivityKind;
}

const TASK_LIST_ENTITY_TYPE = 'task_list';

/** The name a person knows an icon by, or its stored key if it is not ours. */
function iconName(key: string): string {
  const displays: Readonly<Record<string, TaskIconDisplay | undefined>> =
    TASK_ICON_DISPLAY;
  return (
    (Object.prototype.hasOwnProperty.call(displays, key) &&
      displays[key]?.label) ||
    key
  );
}

/** Word one side of a change by which of its values are present. */
function bySide(
  { old_value, new_value }: HistoryRowSubject,
  wording: { set: string; changed: string; cleared: string }
): string {
  if (old_value === null) return wording.set;
  if (new_value === null) return wording.cleared;
  return wording.changed;
}

/**
 * Describe a task list's own history row, or `null` to leave it to the
 * generic wording.
 *
 * The rows keep the event's field names, and the generic path judges a row by
 * which side is empty: an archive is a value appearing, so it would read and
 * be drawn as a creation, and an unarchive as a deletion. Every change to a
 * list after its creation is drawn as a change. Journal ids are not shown, as
 * on a task's own journal rows: they name nothing a reader can use.
 */
export function taskListEntry(row: HistoryRowSubject): TaskListEntry | null {
  if (row.entity_type !== TASK_LIST_ENTITY_TYPE) return null;
  const { field_name, old_value, new_value } = row;

  const updated = (description: string): TaskListEntry => ({
    description,
    kind: 'updated',
  });

  switch (field_name) {
    case CREATED_MARKER:
      return {
        description: `List created: “${new_value ?? ''}”`,
        kind: 'created',
      };
    case 'name':
      return updated(`Renamed from “${old_value}” to “${new_value}”`);
    case 'icon':
      return updated(
        bySide(row, {
          set: `Icon set to ${iconName(new_value ?? '')}`,
          changed: `Icon changed from ${iconName(old_value ?? '')} to ${iconName(new_value ?? '')}`,
          cleared: 'Icon cleared',
        })
      );
    case 'archived_at':
      return updated(new_value === null ? 'Unarchived' : 'Archived');
    case 'associated_journal_id':
      return updated(
        bySide(row, {
          set: 'Linked to a journal',
          changed: 'Linked to a different journal',
          cleared: 'Unlinked from its journal',
        })
      );
    default:
      return null;
  }
}
