import { useLayoutEffect, useRef } from 'react';

/**
 * The `onCloseAutoFocus` handler for a controlled Dialog, Sheet or AlertDialog
 * that has no trigger, which Radix would otherwise leave focus on `<body>` for.
 *
 * The element focused as the panel opens is its opener. On close, focus goes
 * back to the opener, or to `fallback` when the opener has left the page (a
 * menu item that closed with its menu) or cannot take focus (hidden or
 * disabled). Focus the user has moved since the close, by a click or by Tab
 * during the exit animation, is left where it is.
 */
export function useReturnFocus(
  open: boolean,
  fallback?: () => HTMLElement | null
): (event: Event) => void {
  const isOpen = useRef(open);
  const opener = useRef<HTMLElement | null>(null);
  const userMovedTo = useRef<Node[]>([]);
  const stopWatching = useRef<(() => void) | null>(null);

  const stopWatchingForLeave = () => {
    stopWatching.current?.();
    stopWatching.current = null;
  };

  useLayoutEffect(
    () => () => {
      isOpen.current = false;
      stopWatchingForLeave();
    },
    []
  );

  useLayoutEffect(() => {
    const closing = isOpen.current && !open;
    isOpen.current = open;
    stopWatchingForLeave();
    userMovedTo.current = [];
    if (open) {
      const active = document.activeElement;
      opener.current =
        active instanceof HTMLElement && active !== document.body
          ? active
          : null;
    }
    if (!closing) return;
    const recordLeave = (event: Event) => {
      if (event.target instanceof Node) userMovedTo.current.push(event.target);
    };
    document.addEventListener('pointerdown', recordLeave, true);
    document.addEventListener('focusin', recordLeave, true);
    stopWatching.current = () => {
      document.removeEventListener('pointerdown', recordLeave, true);
      document.removeEventListener('focusin', recordLeave, true);
    };
  }, [open]);

  return (event: Event) => {
    if (isOpen.current) {
      event.preventDefault();
      return;
    }
    stopWatchingForLeave();
    const userMoved =
      userMovedTo.current.some(node => node.isConnected) ||
      (document.activeElement !== null &&
        document.activeElement !== document.body);
    userMovedTo.current = [];
    if (userMoved) {
      event.preventDefault();
      return;
    }
    const returned = [opener.current, fallback?.()].some(
      target => target?.isConnected && takesFocus(target)
    );
    if (returned) event.preventDefault();
  };
}

function takesFocus(target: HTMLElement): boolean {
  target.focus();
  return document.activeElement === target;
}
