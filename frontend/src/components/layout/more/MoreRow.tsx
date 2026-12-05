'use client';

import type { ComponentProps } from 'react';
import Link from 'next/link';
import { ChevronRight, type LucideIcon } from 'lucide-react';
import type { MoreDestination } from './types';

const ROW_CLASS =
  'text-foreground hover:bg-accent/50 focus-visible:ring-ring/50 flex h-13 w-full min-w-0 items-center gap-3 text-left outline-none focus-visible:ring-3';

function RowContent({
  icon: Icon,
  label,
}: {
  readonly icon: LucideIcon;
  readonly label: string;
}) {
  return (
    <>
      <Icon
        className='text-muted-foreground size-[18px] shrink-0'
        aria-hidden='true'
      />
      <span className='min-w-0 flex-1 truncate'>{label}</span>
      <ChevronRight
        className='text-muted-foreground size-4 shrink-0'
        aria-hidden='true'
      />
    </>
  );
}

interface SheetRowButtonProps extends ComponentProps<'button'> {
  readonly icon: LucideIcon;
  readonly label: string;
}

function SheetRowButton({ icon, label, ...props }: SheetRowButtonProps) {
  return (
    <button type='button' className={ROW_CLASS} {...props}>
      <RowContent icon={icon} label={label} />
    </button>
  );
}

export function MoreRow({
  destination,
}: {
  readonly destination: MoreDestination;
}) {
  switch (destination.kind) {
    case 'link':
      return (
        <Link href={destination.href} className={ROW_CLASS}>
          <RowContent icon={destination.icon} label={destination.label} />
        </Link>
      );
    case 'sheet': {
      const { Sheet } = destination;
      return (
        <Sheet
          trigger={
            <SheetRowButton icon={destination.icon} label={destination.label} />
          }
        />
      );
    }
  }
}
