/**
 * The caches holding a journal's title, first day and cancelled flag as an
 * embedded ref: a task's due, creating and intermediate journals, and a list's
 * `associated_journal`. A write that changes any of those — or the timezone the
 * day is resolved in — spreads these into its one `invalidateAfterMutation`
 * call, so every key set is still cancelled before any is invalidated.
 *
 * A function rather than a constant: `tasks.ts` and `journals.ts` import each
 * other through the component tree, so `taskKeys` may not exist yet while
 * this module loads.
 */

import type { InvalidateQueryFilters } from '@tanstack/react-query';
import { taskListKeys } from './task-list-keys';
import { taskKeys } from './tasks';

export function journalRefReaders(): InvalidateQueryFilters[] {
  return [{ queryKey: taskKeys.all }, { queryKey: taskListKeys.all }];
}
