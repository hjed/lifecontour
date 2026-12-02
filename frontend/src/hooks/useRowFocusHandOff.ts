'use client';

import {
  useLayoutEffect,
  useRef,
  type FocusEvent,
  type RefObject,
} from 'react';
import type { ListTaskReadResource } from '@/types/tasks';

function rowTaskId(target: EventTarget | null): string | null {
  if (!(target instanceof Element)) return null;
  return target.closest<HTMLElement>('[data-task-id]')?.dataset.taskId ?? null;
}

/**
 * Keeps a keyboard user's place when the task they ticked or unticked leaves its list.
 *
 * The refetch after a tick unmounts the focused row, which drops focus to the
 * document body. Focus moves instead to the first row after it that is still
 * there, else the new last row, else `fallback` — the section's
 * heading or toggle, which also takes it when the row's checkbox is disabled. It moves only if focus was lost, never away from somewhere
 * the user has since gone: a blur from a row still on the page (a click on
 * blank space, or a move out of the list) forgets it, while the blur of a row
 * being removed, already detached, does not.
 */
export function useRowFocusHandOff(
  tasks: readonly ListTaskReadResource[],
  list: RefObject<HTMLUListElement | null>,
  fallback: RefObject<HTMLElement | null>
) {
  const idsKey = tasks.map(task => task.id).join(' ');
  const focusedTaskId = useRef<string | null>(null);
  const previousTaskIds = useRef<readonly string[]>([]);

  useLayoutEffect(() => {
    const taskIds = idsKey === '' ? [] : idsKey.split(' ');
    const previous = previousTaskIds.current;
    previousTaskIds.current = taskIds;
    const left = focusedTaskId.current;
    if (left === null || taskIds.includes(left)) return;
    focusedTaskId.current = null;

    const active = document.activeElement;
    if (active !== null && active !== document.body) return;

    const successor =
      previous
        .slice(previous.indexOf(left) + 1)
        .find(id => taskIds.includes(id)) ?? taskIds[taskIds.length - 1];
    if (successor === undefined) {
      fallback.current?.focus();
      return;
    }
    const target = list.current?.querySelector<HTMLElement>(
      `[data-task-id="${successor}"] [role="checkbox"]:not(:disabled)`
    );
    (target ?? fallback.current)?.focus();
  }, [idsKey, list, fallback]);

  return {
    onFocus: (event: FocusEvent) => {
      focusedTaskId.current = rowTaskId(event.target);
    },
    onBlur: (event: FocusEvent<HTMLElement>) => {
      const next = event.relatedTarget;
      const leftTheList =
        next instanceof Node
          ? !event.currentTarget.contains(next)
          : event.target.isConnected;
      if (leftTheList) focusedTaskId.current = null;
    },
  };
}
