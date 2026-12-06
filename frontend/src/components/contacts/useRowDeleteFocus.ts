import { useRef } from 'react';
import { useReturnFocus } from '@/hooks/useReturnFocus';

export function useRowDeleteFocus(deleteDialogOpen: boolean) {
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const titleRef = useRef<HTMLDivElement>(null);
  const returnFocusFromDelete = useReturnFocus(deleteDialogOpen, () =>
    addButtonRef.current?.disabled ? titleRef.current : addButtonRef.current
  );
  return { addButtonRef, titleRef, returnFocusFromDelete };
}
