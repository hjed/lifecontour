'use client';

import {
  useLayoutEffect,
  useRef,
  type FocusEvent,
  type RefObject,
} from 'react';

/** A row that can leave its list, known by its id. */
export interface FocusRow {
  readonly id: string;
}

/** How a list marks its rows and which control in a row takes focus. */
export interface RowFocus {
  /** The attribute on each row holding its id, e.g. `data-task-id`. */
  readonly idAttribute: string;
  /** The control inside the row to focus. */
  readonly target: string;
}

/** A task row: its checkbox. */
export const TASK_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-task-id',
  target: '[role="checkbox"]',
};

/**
 * The row's control that can take focus now, if any: a disabled one cannot,
 * so the caller falls back.
 */
export function focusableInRow(
  list: HTMLElement | null,
  rowId: string,
  { idAttribute, target }: RowFocus
): HTMLElement | null {
  return (
    list?.querySelector<HTMLElement>(
      `[${idAttribute}="${rowId}"] ${target}:not(:disabled)`
    ) ?? null
  );
}

function rowIdOf(
  target: EventTarget | null,
  { idAttribute }: RowFocus
): string | null {
  if (!(target instanceof Element)) return null;
  return (
    target
      .closest<HTMLElement>(`[${idAttribute}]`)
      ?.getAttribute(idAttribute) ?? null
  );
}

/**
 * Keeps a keyboard user's place when the row they acted on leaves its list —
 * a ticked task, an unarchived list.
 *
 * The refetch after the action unmounts the focused row, which drops focus to
 * the document body. Focus moves instead to the first row after it that is
 * still there, else the new last row, else `fallback` — the section's heading
 * or toggle, which also takes it when that row's control is disabled. It moves
 * only if focus was lost, never away from somewhere the user has since gone:
 * a blur from a row still on the page (a click on blank space, or a move out
 * of the list) forgets it, while the blur of a row being removed, already
 * detached, does not; nor does the window losing focus, after which the user
 * comes back to where they were.
 */
export function useRowFocusHandOff(
  rows: readonly FocusRow[],
  list: RefObject<HTMLElement | null>,
  fallback: RefObject<HTMLElement | null>,
  focus: RowFocus = TASK_ROW_FOCUS
) {
  const idsKey = rows.map(row => row.id).join(' ');
  const focusedRowId = useRef<string | null>(null);
  const previousRowIds = useRef<readonly string[]>([]);

  useLayoutEffect(() => {
    const rowIds = idsKey === '' ? [] : idsKey.split(' ');
    const previous = previousRowIds.current;
    previousRowIds.current = rowIds;
    const left = focusedRowId.current;
    if (left === null || rowIds.includes(left)) return;
    focusedRowId.current = null;

    const active = document.activeElement;
    if (active !== null && active !== document.body) return;

    const successor =
      previous
        .slice(previous.indexOf(left) + 1)
        .find(id => rowIds.includes(id)) ?? rowIds[rowIds.length - 1];
    const target =
      successor === undefined
        ? null
        : focusableInRow(list.current, successor, focus);
    (target ?? fallback.current)?.focus();
  }, [idsKey, list, fallback, focus]);

  return {
    onFocus: (event: FocusEvent) => {
      focusedRowId.current = rowIdOf(event.target, focus);
    },
    onBlur: (event: FocusEvent<HTMLElement>) => {
      const windowLostFocus = document.activeElement === event.target;
      if (windowLostFocus) return;
      const next = event.relatedTarget;
      const leftTheList =
        next instanceof Node
          ? !event.currentTarget.contains(next)
          : event.target.isConnected;
      if (leftTheList) focusedRowId.current = null;
    },
  };
}
