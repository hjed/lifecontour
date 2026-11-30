import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Focuses an element by id once the form is no longer busy.
 *
 * A refusal can arrive while the save still has the form's controls disabled,
 * and `focus()` on a disabled control does nothing. The request is held and
 * carried out on the first render where `busy` is false, so the refused field
 * takes focus, and moving into it announces its message. Each request is
 * carried out once, so a later save settling does not move focus back.
 */
export function useFocusWhenIdle(busy: boolean): (id: string) => void {
  const [request, setRequest] = useState<{ readonly id: string } | null>(null);
  const done = useRef<{ readonly id: string } | null>(null);

  useEffect(() => {
    if (busy || request === null || done.current === request) return;
    document.getElementById(request.id)?.focus();
    done.current = request;
  }, [busy, request]);

  return useCallback((id: string) => setRequest({ id }), []);
}
