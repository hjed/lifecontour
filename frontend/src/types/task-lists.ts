/**
 * Task-list types matching `backend/app/api/tasks/task_list_schemas.py`.
 *
 * A list is a user's named home for tasks. Its resource type is `task-lists`.
 * Two resource shapes exist because only the **listing** counts a list's open
 * tasks: reading one list, and every write answer, return the list alone, so a
 * single read is never stored where a listing entry is expected.
 */

import type { JsonApiLinks } from './api';
import type { HistoryPaginationMeta } from './history';
import type { TaskIcon } from './task-icons';
import type { TaskJournalRef, TaskReadResource } from './tasks';

/** Which of a user's lists the listing answers. Values must match the backend `TaskListArchiveFilter`. */
export type TaskListArchiveFilter = 'active' | 'archived' | 'all';

/** A list as one read, a create, an update, an archive or an unarchive answers it. */
export interface TaskListAttributes {
  name: string;
  icon: TaskIcon | null;
  /**
   * The list's place among **all** the user's lists, archived ones included.
   * Not the index a move takes, which counts only the active lists.
   */
  position: number;
  archived: boolean;
  /** When it was first archived (ISO instant); `null` while active. */
  archived_at: string | null;
  /** The one journal the list is associated with; `null` when it has none. */
  associated_journal_id: number | null;
  /**
   * That journal as the list shows it — title, first day in the user's
   * timezone, cancelled — or `null`. A surface reads this, never the id: a
   * journal deleted between the server's two reads leaves the id set and this
   * `null`.
   */
  associated_journal: TaskJournalRef | null;
  created_at: string | null;
  updated_at: string | null;
}

/** A list as the listing answers it: the list, plus its not-done task count. */
export interface TaskListSummaryAttributes extends TaskListAttributes {
  open_task_count: number;
}

export interface TaskListResource {
  type: 'task-lists';
  id: string;
  attributes: TaskListAttributes;
  links?: JsonApiLinks | null;
}

export interface TaskListSummaryResource {
  type: 'task-lists';
  id: string;
  attributes: TaskListSummaryAttributes;
  links?: JsonApiLinks | null;
}

/** What one read and every list write answer with. */
export interface TaskListResponse {
  data: TaskListResource;
}

/** What `GET /api/task-lists` answers with when no page is asked for: every matching list. */
export interface TaskListsResponse {
  data: TaskListSummaryResource[];
}

/**
 * One page of `GET /api/task-lists`, asked for with `page` and `limit`. Page
 * by number from `meta`: the backend's `links` are absolute, built from its
 * own base URL.
 */
export interface TaskListsPageResponse {
  data: TaskListSummaryResource[];
  meta: HistoryPaginationMeta;
  links?: JsonApiLinks | null;
}

/**
 * A list as the **archived** listing answers it. The listing's archived filter
 * is "archived at some instant", so the instant is always there.
 */
export interface ArchivedTaskListSummaryAttributes extends TaskListSummaryAttributes {
  archived: true;
  archived_at: string;
}

export interface ArchivedTaskListSummaryResource {
  type: 'task-lists';
  id: string;
  attributes: ArchivedTaskListSummaryAttributes;
  links?: JsonApiLinks | null;
}

/** One page of the archived listing: `GET /api/task-lists?archived=archived&page=…`. */
export interface ArchivedTaskListsPageResponse {
  data: ArchivedTaskListSummaryResource[];
  meta: HistoryPaginationMeta;
  links?: JsonApiLinks | null;
}

/** A list as its journal's page reads it: the list, its counts and its open tasks. */
export interface JournalTaskListAttributes extends TaskListSummaryAttributes {
  /** Done and cancelled tasks together. */
  completed_task_count: number;
  /** Every open task, in the user's order. */
  open_tasks: TaskReadResource[];
}

export interface JournalTaskListResource {
  type: 'task-lists';
  id: string;
  attributes: JournalTaskListAttributes;
  links?: JsonApiLinks | null;
}

/**
 * What `GET /api/journals/{id}/task-lists` answers with: the active lists,
 * then the archived ones, each in the user's order. Unpaged.
 */
export interface JournalTaskListsResponse {
  data: JournalTaskListResource[];
  meta: { total: number };
}

/**
 * What a list move answers with: the user's **active** lists in their new
 * order, without counts — one move renumbers several lists.
 */
export interface TaskListMoveResponse {
  data: TaskListResource[];
}

/**
 * The list a task is on, as a task read embeds it.
 *
 * `id` is a number here, as on the wire, where a resource id is a string.
 */
export interface TaskListRef {
  id: number;
  name: string;
  icon: TaskIcon | null;
  archived: boolean;
}

/** Creating a list. It always joins the bottom of the active lists. */
export interface TaskListCreateInput {
  name: string;
  icon?: TaskIcon;
}

/**
 * Renaming a list, setting or clearing its icon, associating it with a
 * journal or removing that, or any of these together.
 *
 * A union so that a body naming no change — which the backend refuses — does
 * not compile. `icon: null` clears the icon; an absent `icon` keeps it. A list
 * must have a name, so `name` is never nullable; `associated_journal_id: null`
 * removes the journal.
 */
export type TaskListUpdateInput = {
  listId: string;
  name?: string;
  icon?: TaskIcon | null;
  /** The journal to associate; `null` removes the association. */
  associated_journal_id?: number | null;
} & (
  | { name: string }
  | { icon: TaskIcon | null }
  | { associated_journal_id: number | null }
);

/**
 * Moving a list among the **active** lists. `index` 0 is the top; an index
 * past the end puts it at the bottom.
 */
export interface TaskListMoveInput {
  listId: string;
  index: number;
}
