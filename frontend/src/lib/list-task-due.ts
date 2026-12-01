import { z } from 'zod';

import type { FutureJournalOption } from '@/lib/future-journals';

/**
 * When a task on a list is due: never, on a day, or in a future journal —
 * never two at once, which the backend refuses. `day` is empty and `journal`
 * null until the user has given one.
 */
export type ListTaskDue =
  | { readonly kind: 'none' }
  | { readonly kind: 'date'; readonly day: string }
  | { readonly kind: 'journal'; readonly journal: FutureJournalOption | null };

/** A due the user has finished giving: a day or a journal once one is chosen. */
export const listTaskDueSchema = z
  .custom<ListTaskDue>()
  .superRefine((due, ctx) => {
    if (due.kind === 'date' && due.day === '') {
      ctx.addIssue({
        code: 'custom',
        message: 'Choose the day this task is due.',
      });
    }
    if (due.kind === 'journal' && due.journal === null) {
      ctx.addIssue({
        code: 'custom',
        message: 'Choose the journal this task is due in.',
      });
    }
  });
