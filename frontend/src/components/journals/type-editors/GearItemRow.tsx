import { useRef, type ReactNode, type RefObject } from 'react';
import { Wrench, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useRowFocusHandOff, type RowFocus } from '@/hooks/useRowFocusHandOff';

const GEAR_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-gear-item-id',
  target: 'button[data-testid="remove-gear-item"]',
};

interface GearItemListProps {
  readonly label: string;
  readonly gearItemIds: readonly string[];
  /** Takes focus when the last row is removed. */
  readonly fallbackFocus: RefObject<HTMLElement | null>;
  readonly children: ReactNode;
}

/** The gear an entry lists, one `GearItemRow` for each item. */
export function GearItemList({
  label,
  gearItemIds,
  fallbackFocus,
  children,
}: GearItemListProps) {
  const list = useRef<HTMLUListElement>(null);
  const handOff = useRowFocusHandOff(
    gearItemIds.map(id => ({ id })),
    list,
    fallbackFocus,
    GEAR_ROW_FOCUS
  );

  return (
    <ul ref={list} className='space-y-3' aria-label={label} {...handOff}>
      {children}
    </ul>
  );
}

interface GearItemRowProps {
  readonly gearItemId: string;
  readonly name: string;
  readonly disabled: boolean;
  readonly onRemove: () => void;
  readonly children?: ReactNode;
  readonly 'data-testid'?: string;
}

export function GearItemRow({
  gearItemId,
  name,
  disabled,
  onRemove,
  children,
  'data-testid': testId,
}: GearItemRowProps) {
  return (
    <li
      className='space-y-3 rounded-md border p-3'
      data-testid={testId}
      data-gear-item-id={gearItemId}
    >
      <div className='flex items-center justify-between gap-2'>
        <span className='flex items-center gap-2 text-sm font-medium'>
          <Wrench
            className='text-muted-foreground h-4 w-4'
            aria-hidden='true'
          />
          {name}
        </span>
        <Button
          type='button'
          variant='ghost'
          size='icon'
          aria-label={`Remove ${name}`}
          data-testid='remove-gear-item'
          disabled={disabled}
          onClick={onRemove}
        >
          <X className='h-4 w-4' aria-hidden='true' />
        </Button>
      </div>
      {children}
    </li>
  );
}
