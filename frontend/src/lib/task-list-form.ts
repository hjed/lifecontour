/**
 * The rules of the list form: what a name may be, and which change a submit
 * makes.
 *
 * The name limit mirrors `MAX_TASK_LIST_NAME_LENGTH` in
 * `core_shared/core_shared/models/tasks/task_list.py`, which Python's `len()`
 * counts in code points. Counting UTF-16 units here would refuse names the API
 * accepts, leaving a list named over MCP uneditable in the browser.
 */

import { z } from 'zod';

import { VALIDATION_MESSAGES } from '@/lib/constants';
import { TASK_ICONS, type TaskIcon } from '@/types/task-icons';
import type { TaskListUpdateInput } from '@/types/task-lists';

export const MAX_TASK_LIST_NAME_LENGTH = 200;

const codePoints = (value: string) => [...value].length;

export const taskListFormSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, 'Name is required')
    .refine(
      name => codePoints(name) <= MAX_TASK_LIST_NAME_LENGTH,
      VALIDATION_MESSAGES.MAX_LENGTH(MAX_TASK_LIST_NAME_LENGTH)
    ),
  icon: z.enum(TASK_ICONS).nullable(),
});

export type TaskListFormValues = z.infer<typeof taskListFormSchema>;

/** The name and icon a list holds before the form changes them. */
export interface TaskListFormStart {
  readonly name: string;
  readonly icon: TaskIcon | null;
}

/**
 * The update a submit asks for, naming only what moved, or `null` when nothing
 * did — the backend refuses a patch that names no change.
 *
 * The stored name is compared trimmed, because the form always trims: a name
 * created with spaces over the API is not rewritten by an unchanged save.
 */
export function listChanges(
  listId: string,
  before: TaskListFormStart,
  values: TaskListFormValues
): TaskListUpdateInput | null {
  const renamed = values.name !== before.name.trim();
  const iconChanged = values.icon !== before.icon;

  if (renamed && iconChanged) {
    return { listId, name: values.name, icon: values.icon };
  }
  if (renamed) return { listId, name: values.name };
  if (iconChanged) return { listId, icon: values.icon };
  return null;
}
