'use client';

/**
 * Whether the user is typing into the page itself: a text-entry element has
 * focus, which is what raises a phone's on-screen keyboard. Typing inside a
 * modal dialog or sheet does not count, because the modal already covers the
 * bar and its trigger (More) must stay focusable to take focus back on close.
 * A popover is not modal and covers nothing, so typing in one does count.
 *
 * Removing a focused element (Escape closing the journal editor, Enter ending
 * a task's inline edit) fires no `focusout` in some browsers, so while the
 * user is typing the DOM is watched as well.
 *
 * Typing ends the moment a press moves focus to a button, but the bar only
 * returns once that press is over: shown mid-press, it would sit under the
 * finger and take the click meant for the button. A mouse moves focus at
 * pointer-down; a touch only at the compatibility mousedown sent after
 * pointer-up, so both kinds of press are tracked.
 */

import { useSyncExternalStore } from 'react';

import { isTextEntryElement } from './text-entry';

const MODAL_SURFACE = [
  '[data-slot="dialog-content"]',
  '[data-slot="sheet-content"]',
  '[data-slot="alert-dialog-content"]',
].join(', ');

const PRESS_STARTS = ['pointerdown', 'mousedown'] as const;
const PRESS_ENDS = ['pointerup', 'pointercancel', 'mouseup'] as const;

let typingOnPage = false;

function focusIsInPageTextEntry(): boolean {
  const focused = document.activeElement;
  return (
    isTextEntryElement(focused) && focused?.closest(MODAL_SURFACE) === null
  );
}

function getSnapshot(): boolean {
  return typingOnPage;
}

function getServerSnapshot(): boolean {
  return false;
}

function subscribe(notify: () => void): () => void {
  let pressing = false;

  const publish = (typing: boolean) => {
    if (typing === typingOnPage) return;
    typingOnPage = typing;
    removals.disconnect();
    if (typing) {
      removals.observe(document.body, { childList: true, subtree: true });
    }
    notify();
  };
  const refresh = () => {
    const typing = focusIsInPageTextEntry();
    if (typing || !pressing) publish(typing);
  };
  const removals = new MutationObserver(refresh);

  const onPressStart = () => {
    pressing = true;
  };
  // The click follows the press's end in the same task, so it lands first.
  const onPressEnd = () => {
    pressing = false;
    setTimeout(refresh, 0);
  };

  document.addEventListener('focusin', refresh);
  document.addEventListener('focusout', refresh);
  for (const type of PRESS_STARTS) {
    document.addEventListener(type, onPressStart, true);
  }
  for (const type of PRESS_ENDS) {
    document.addEventListener(type, onPressEnd, true);
  }
  typingOnPage = false;
  refresh();

  return () => {
    document.removeEventListener('focusin', refresh);
    document.removeEventListener('focusout', refresh);
    for (const type of PRESS_STARTS) {
      document.removeEventListener(type, onPressStart, true);
    }
    for (const type of PRESS_ENDS) {
      document.removeEventListener(type, onPressEnd, true);
    }
    removals.disconnect();
  };
}

export function useTypingOnPage(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
