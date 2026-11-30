import type { LucideIcon } from 'lucide-react';

import { cn } from '@/lib/utils';

export interface SegmentedSwitchOption<T extends string> {
  readonly value: T;
  readonly label: string;
  readonly icon?: LucideIcon;
  /** The id of the panel this option shows, for `aria-controls`. */
  readonly controls?: string;
}

/** The group's accessible name: a string, or the id of a visible label. */
type SegmentedSwitchName =
  | { readonly label: string; readonly labelledBy?: never }
  | { readonly labelledBy: string; readonly label?: never };

export type SegmentedSwitchProps<T extends string> = SegmentedSwitchName & {
  readonly options: readonly SegmentedSwitchOption<T>[];
  readonly value: T;
  readonly onChange: (value: T) => void;
  /** Holds the pressed option: the others refuse a press, as while saving. */
  readonly locked?: boolean;
  readonly className?: string;
};

/**
 * A row of mutually exclusive `aria-pressed` buttons on a muted track: one
 * choice of a few, each shown at once. Targets are 44px on phones.
 */
export function SegmentedSwitch<T extends string>({
  label,
  labelledBy,
  options,
  value,
  onChange,
  locked = false,
  className,
}: SegmentedSwitchProps<T>) {
  return (
    <div
      role='group'
      aria-label={label}
      aria-labelledby={labelledBy}
      className={cn(
        'bg-muted grid auto-cols-fr grid-flow-col gap-1 rounded-lg p-1',
        className
      )}
    >
      {options.map(
        ({ value: optionValue, label: optionLabel, icon: Icon, controls }) => {
          const pressed = optionValue === value;
          return (
            <button
              key={optionValue}
              type='button'
              aria-pressed={pressed}
              aria-controls={controls}
              disabled={locked && !pressed}
              onClick={() => onChange(optionValue)}
              className={cn(
                'focus-visible:ring-ring inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-3 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50 md:min-h-9',
                pressed
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              )}
            >
              {Icon && <Icon aria-hidden='true' className='size-4' />}
              {optionLabel}
            </button>
          );
        }
      )}
    </div>
  );
}
