import { useEffect, useEffectEvent } from 'react';

/**
 * Reports idle when the form unmounts, so a host is never left locked by a
 * form it no longer shows. An effect event, so a host passing a fresh
 * callback each render is not told "idle" on every one of them.
 */
export function useReportIdleOnLeave(
  onBusyChange: ((busy: boolean) => void) | undefined
): void {
  const reportIdle = useEffectEvent(() => onBusyChange?.(false));
  useEffect(() => () => reportIdle(), []);
}
