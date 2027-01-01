'use client';

import {
  createContext,
  useContext,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from 'react';
import { XIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Command,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import { cn } from '@/lib/utils';
import { closingOnConflict } from '@/lib/write-conflicts';

type PickerSurface = 'popover' | 'sheet';

interface PickerSession {
  readonly title: string;
  readonly inSheet: boolean;
  readonly isChoosing: boolean;
  readonly searchRef: RefObject<HTMLInputElement | null>;
  /** Saves a choice, then closes; a rejection keeps the picker open. */
  readonly choose: (save: () => Promise<void>) => void;
}

const PickerSessionContext = createContext<PickerSession | null>(null);

function usePickerSession(): PickerSession {
  const session = useContext(PickerSessionContext);
  if (!session) {
    throw new Error('A picker list must be inside a ResponsivePicker');
  }
  return session;
}

/** How a picker is opened, whatever it lists. */
export interface PickerTriggerProps {
  /** Names the search box, and heads the phone sheet. */
  readonly title: string;
  /** The accessible name of the trigger. */
  readonly triggerLabel: string;
  readonly triggerContent: ReactNode;
  /** `{testId}-trigger` (from `md` up) and `{testId}-sheet-trigger` (below). */
  readonly testId: string;
  readonly disabled?: boolean;
  readonly align?: 'start' | 'end';
  readonly triggerClassName?: string;
}

interface ResponsivePickerProps extends PickerTriggerProps {
  readonly sheetDescription: string;
  /** The list, mounted only while the picker is open. */
  readonly children: ReactNode;
}

/**
 * A searchable list behind a trigger.
 *
 * From `md` up it is a popover under its trigger; below `md` it is a bottom
 * sheet. Both triggers render and CSS shows one, so there is no JavaScript
 * media query.
 */
export function ResponsivePicker({
  title,
  triggerLabel,
  triggerContent,
  testId,
  disabled = false,
  align = 'start',
  triggerClassName,
  sheetDescription,
  children,
}: ResponsivePickerProps) {
  const [openOn, setOpenOn] = useState<PickerSurface | null>(null);
  const [isChoosing, setIsChoosing] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);

  const focusSearch = (event: Event) => {
    event.preventDefault();
    searchRef.current?.focus();
  };

  const openChangeFor = (surface: PickerSurface) => (open: boolean) =>
    setOpenOn(open ? surface : null);

  const choose = async (save: () => Promise<void>) => {
    setIsChoosing(true);
    const saved = await closingOnConflict(save()).then(
      () => true,
      () => false
    );
    setIsChoosing(false);
    if (saved) setOpenOn(null);
  };

  return (
    <PickerSessionContext.Provider
      value={{
        title,
        inSheet: openOn === 'sheet',
        isChoosing,
        searchRef,
        choose,
      }}
    >
      <Popover
        open={openOn === 'popover'}
        onOpenChange={openChangeFor('popover')}
      >
        <PopoverTrigger asChild>
          <Button
            variant='outline'
            size='sm'
            className={cn(
              'hidden h-6 gap-1 text-xs md:inline-flex',
              triggerClassName
            )}
            disabled={disabled || isChoosing}
            aria-label={triggerLabel}
            data-testid={`${testId}-trigger`}
          >
            {triggerContent}
          </Button>
        </PopoverTrigger>
        <PopoverContent
          className='w-96 p-0'
          align={align}
          aria-label={title}
          onOpenAutoFocus={focusSearch}
        >
          {openOn === 'popover' && children}
        </PopoverContent>
      </Popover>

      <Sheet open={openOn === 'sheet'} onOpenChange={openChangeFor('sheet')}>
        <SheetTrigger asChild>
          <Button
            variant='outline'
            className={cn('min-h-11 gap-1 md:hidden', triggerClassName)}
            disabled={disabled || isChoosing}
            aria-label={triggerLabel}
            data-testid={`${testId}-sheet-trigger`}
          >
            {triggerContent}
          </Button>
        </SheetTrigger>
        <SheetContent
          side='bottom'
          showCloseButton={false}
          onOpenAutoFocus={focusSearch}
          className='h-[85dvh] gap-2 rounded-t-2xl pt-2 pr-[max(1rem,env(safe-area-inset-right))] pb-[max(1rem,env(safe-area-inset-bottom))] pl-[max(1rem,env(safe-area-inset-left))]'
        >
          <div className='flex items-center gap-2'>
            <SheetTitle className='min-w-0 flex-1 text-lg font-semibold'>
              {title}
            </SheetTitle>
            <SheetDescription className='sr-only'>
              {sheetDescription}
            </SheetDescription>
            <SheetClose asChild>
              <Button variant='ghost' size='icon' className='size-11 shrink-0'>
                <XIcon aria-hidden='true' />
                <span className='sr-only'>Close</span>
              </Button>
            </SheetClose>
          </div>
          {openOn === 'sheet' && children}
        </SheetContent>
      </Sheet>
    </PickerSessionContext.Provider>
  );
}

interface PickerCommandProps {
  readonly placeholder: string;
  readonly query: string;
  readonly onQueryChange: (query: string) => void;
  readonly maxLength?: number;
  readonly children: ReactNode;
}

/** The search box above the results. The caller does the filtering. */
export function PickerCommand({
  placeholder,
  query,
  onQueryChange,
  maxLength,
  children,
}: PickerCommandProps) {
  const { title, inSheet, searchRef } = usePickerSession();
  return (
    <Command
      label={title}
      shouldFilter={false}
      className={cn(inSheet && 'min-h-0 flex-1 p-0')}
    >
      <CommandInput
        ref={searchRef}
        placeholder={placeholder}
        value={query}
        onValueChange={onQueryChange}
        maxLength={maxLength}
        className={cn(inSheet && 'text-base')}
        groupClassName={cn(inSheet && 'h-11!')}
      />
      <CommandList className={cn(inSheet && 'max-h-none flex-1')}>
        {children}
      </CommandList>
      {!inSheet && (
        <p className='text-muted-foreground flex gap-3 border-t px-3 py-2 text-xs'>
          <span>↑ ↓ to move</span>
          <span>Enter to choose</span>
          <span>Esc to close</span>
        </p>
      )}
    </Command>
  );
}

interface PickerItemProps {
  readonly value: string;
  /** Resolves once the choice is saved. */
  readonly onChoose: () => Promise<void>;
  readonly children: ReactNode;
}

export function PickerItem({ value, onChoose, children }: PickerItemProps) {
  const { inSheet, isChoosing, choose } = usePickerSession();
  return (
    <CommandItem
      value={value}
      disabled={isChoosing}
      onSelect={() => choose(onChoose)}
      className={cn(inSheet && 'min-h-11')}
    >
      {children}
    </CommandItem>
  );
}

export function PickerMessage({
  children,
  tone = 'muted',
}: {
  readonly children: ReactNode;
  readonly tone?: 'muted' | 'error';
}) {
  return (
    <p
      className={cn(
        'px-3 py-6 text-center text-sm',
        tone === 'error' ? 'text-destructive' : 'text-muted-foreground'
      )}
    >
      {children}
    </p>
  );
}
