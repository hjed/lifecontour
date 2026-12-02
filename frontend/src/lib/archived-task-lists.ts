/**
 * The archived lists page's wording and its grouping by the month each list
 * was archived, in the user's timezone.
 */

import { format, parseISO } from 'date-fns';
import { enAU } from 'date-fns/locale';
import { formatIsoDayMonth, localDateIn } from '@/lib/date-utils';
import type { ArchivedTaskListSummaryResource } from '@/types/task-lists';

export interface ArchivedMonthGroup {
  /** `YYYY-MM`, the month in the user's timezone. */
  readonly key: string;
  /** "November 2026". */
  readonly title: string;
  readonly lists: readonly ArchivedTaskListSummaryResource[];
}

const archivedDay = (list: ArchivedTaskListSummaryResource, timeZone: string) =>
  localDateIn(timeZone, list.attributes.archived_at);

/**
 * The lists in runs of the same month, in the order given: the listing's
 * newest first, so each month appears once.
 */
export function groupByArchivedMonth(
  lists: readonly ArchivedTaskListSummaryResource[],
  timeZone: string
): ArchivedMonthGroup[] {
  const groups: { key: string; lists: ArchivedTaskListSummaryResource[] }[] =
    [];
  for (const list of lists) {
    const key = archivedDay(list, timeZone).slice(0, 7);
    const current = groups[groups.length - 1];
    if (current?.key === key) current.lists.push(list);
    else groups.push({ key, lists: [list] });
  }
  return groups.map(({ key, lists: inMonth }) => ({
    key,
    title: format(parseISO(`${key}-01`), 'MMMM yyyy', { locale: enAU }),
    lists: inMonth,
  }));
}

function openTasksNote(count: number): string {
  if (count === 0) return 'no open tasks';
  return `${count} ${count === 1 ? 'task' : 'tasks'} still open`;
}

/** "Archived 2 Oct · 2 tasks still open". */
export function archivedListNote(
  list: ArchivedTaskListSummaryResource,
  timeZone: string
): string {
  const day = formatIsoDayMonth(archivedDay(list, timeZone));
  return `Archived ${day} · ${openTasksNote(list.attributes.open_task_count)}`;
}

/** "38 lists, newest first." or, filtered, "3 lists match." */
export function archivedListsSummary(total: number, filtered: boolean): string {
  const lists = `${total} ${total === 1 ? 'list' : 'lists'}`;
  if (filtered) return `${lists} ${total === 1 ? 'matches' : 'match'}.`;
  return `${lists}, newest first.`;
}
