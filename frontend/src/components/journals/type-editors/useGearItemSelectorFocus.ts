import { useRef } from 'react';
import { useReturnFocus } from '@/hooks/useReturnFocus';

export function useGearItemSelectorFocus(createDialogOpen: boolean) {
  const selectorRef = useRef<HTMLButtonElement>(null);
  const returnFocusFromCreate = useReturnFocus(
    createDialogOpen,
    () => selectorRef.current
  );
  return { selectorRef, returnFocusFromCreate };
}
