import type { ReactNode } from 'react';
import { Wrench, X } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface GearItemRowProps {
  readonly name: string;
  readonly disabled: boolean;
  readonly onRemove: () => void;
  readonly children?: ReactNode;
  readonly 'data-testid'?: string;
}

export function GearItemRow({
  name,
  disabled,
  onRemove,
  children,
  'data-testid': testId,
}: GearItemRowProps) {
  return (
    <li className='space-y-3 rounded-md border p-3' data-testid={testId}>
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
