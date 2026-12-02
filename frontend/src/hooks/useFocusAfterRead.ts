'use client';

import { useLayoutEffect, useRef, type RefObject } from 'react';
import {
  focusableInRow,
  TASK_ROW_FOCUS,
  type FocusRow,
  type RowFocus,
} from './useRowFocusHandOff';

interface FocusRequest {
  /** The row the read follows on from; `null` reads from the start. */
  readonly afterRowId: string | null;
}

/**
 * *Show more* and *Try again* can each leave with the read they start — the
 * last page needs no button, a recovered list no alert — so once that read
 * settles focus goes on from where the button stood rather than dropping to
 * the document body: to the first row the read brought, else the last row
 * before it, else `fallback` (also when that row's control is disabled).
 *
 * The request is forgotten as soon as its read settles — answered, failed or
 * cancelled — so a later refetch can never move focus on its account. It is
 * forgotten, too, once focus or a pointer goes anywhere but the button:
 * whoever moved away meant to.
 *
 * Returns the call a button makes as it starts its read.
 */
export function useFocusAfterRead(
  rows: readonly FocusRow[],
  isReading: boolean,
  list: RefObject<HTMLElement | null>,
  fallback: RefObject<HTMLElement | null>,
  focus: RowFocus = TASK_ROW_FOCUS
) {
  const request = useRef<FocusRequest | null>(null);
  const stopWatchingForLeave = useRef<(() => void) | null>(null);

  const forget = () => {
    request.current = null;
    stopWatchingForLeave.current?.();
    stopWatchingForLeave.current = null;
  };

  useLayoutEffect(() => forget, []);

  useLayoutEffect(() => {
    const pending = request.current;
    if (pending === null || isReading) return;
    forget();
    if (document.activeElement !== document.body) return;
    const at = rows.findIndex(row => row.id === pending.afterRowId);
    const row = rows[at + 1] ?? rows[at];
    const target = row ? focusableInRow(list.current, row.id, focus) : null;
    (target ?? fallback.current)?.focus();
  }, [rows, isReading, list, fallback, focus]);

  return (button: HTMLElement, afterRowId: string | null) => {
    forget();
    request.current = { afterRowId };
    const onLeave = (event: Event) => {
      if (!(event.target instanceof Node && button.contains(event.target))) {
        forget();
      }
    };
    document.addEventListener('pointerdown', onLeave, true);
    document.addEventListener('focusin', onLeave, true);
    stopWatchingForLeave.current = () => {
      document.removeEventListener('pointerdown', onLeave, true);
      document.removeEventListener('focusin', onLeave, true);
    };
  };
}
