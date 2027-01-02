import { journalRefWording } from '@/lib/task-display';
import type { TaskListRef, TaskListResource } from '@/types/task-lists';

/** A list a picker offers. */
export interface ListOption {
  readonly id: string;
  readonly name: string;
}

/** What a list is told apart by, when another shares its name. */
interface Candidate extends ListOption {
  readonly distinction?: string;
}

/**
 * The lists a picker offers, in the order given, each told apart from any other
 * with its name by its journal: copies of one template are all named after it.
 *
 * `own` is the list a task is on. It is added last when the listing lacks it,
 * so a Select always has an option for the value it opened on.
 */
export function taskListOptions(
  listed: readonly {
    readonly id: string;
    readonly attributes: Pick<
      TaskListResource['attributes'],
      'name' | 'associated_journal'
    >;
  }[],
  own: TaskListRef | null = null
): readonly ListOption[] {
  const candidates: Candidate[] = listed.map(({ id, attributes }) => ({
    id,
    name: attributes.name,
    ...(attributes.associated_journal
      ? { distinction: journalRefWording(attributes.associated_journal) }
      : {}),
  }));
  if (own && !listed.some(list => list.id === String(own.id))) {
    candidates.push({
      id: String(own.id),
      name: own.name,
      distinction: 'current list',
    });
  }

  const timesUsed = new Map<string, number>();
  for (const { name } of candidates) {
    timesUsed.set(name, (timesUsed.get(name) ?? 0) + 1);
  }
  return candidates.map(({ id, name, distinction }) => ({
    id,
    name:
      distinction && (timesUsed.get(name) ?? 0) > 1
        ? `${name} — ${distinction}`
        : name,
  }));
}
