'use client';

import { useState } from 'react';
import { format, parseISO } from 'date-fns';
import { CalendarIcon, XIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Calendar } from '@/components/ui/calendar';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetClose,
} from '@/components/ui/sheet';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import { cn } from '@/lib/utils';

type JumpToDateProps = {
  /** The date jumped to, as `yyyy-MM-dd`. */
  readonly value?: string;
  /** Receives the picked day as `yyyy-MM-dd`. */
  readonly onChange: (date: string) => void;
  /** The trigger's test id; with no trigger, the sheet itself carries it. */
  readonly testIdPrefix: string;
} & (
  | { readonly trigger: 'button' }
  | {
      readonly trigger: 'none';
      readonly open: boolean;
      readonly onOpenChange: (open: boolean) => void;
      readonly returnFocusTo: () => HTMLElement | null;
    }
);

/**
 * Moves the journals views to a day: a button opening a popover, or a bottom
 * sheet with no trigger, opened by its owner.
 */
export function JumpToDate(props: JumpToDateProps) {
  const { value, onChange, testIdPrefix } = props;

  if (props.trigger === 'none') {
    return (
      <MenuOpenedSheet
        value={value}
        onChange={onChange}
        testId={testIdPrefix}
        open={props.open}
        onOpenChange={props.onOpenChange}
        returnFocusTo={props.returnFocusTo}
      />
    );
  }

  return (
    <JumpToDatePopover
      value={value}
      onChange={onChange}
      testId={testIdPrefix}
    />
  );
}

interface SurfaceProps {
  readonly value: string | undefined;
  readonly onChange: (date: string) => void;
  readonly testId: string;
}

function JumpToDatePopover({ value, onChange, testId }: SurfaceProps) {
  const [open, setOpen] = useState(false);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant='outline'
          size='sm'
          className={cn(
            'h-9 justify-start text-left font-normal',
            !value && 'text-muted-foreground'
          )}
          data-testid={testId}
        >
          <CalendarIcon className='mr-2 h-4 w-4' />
          <TriggerLabel value={value} />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        className='w-auto p-0'
        align='start'
        onOpenAutoFocus={focusShownDay}
      >
        <JumpCalendar
          value={value}
          onPick={date => {
            onChange(date);
            setOpen(false);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}

interface MenuOpenedSheetProps extends SurfaceProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly returnFocusTo: () => HTMLElement | null;
}

function MenuOpenedSheet({
  value,
  onChange,
  testId,
  open,
  onOpenChange,
  returnFocusTo,
}: MenuOpenedSheetProps) {
  const returnFocus = useReturnFocus(open, returnFocusTo);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <JumpSheetContent
        value={value}
        testId={testId}
        onCloseAutoFocus={returnFocus}
        onPick={date => {
          onChange(date);
          onOpenChange(false);
        }}
      />
    </Sheet>
  );
}

interface JumpSheetContentProps {
  readonly value: string | undefined;
  readonly onPick: (date: string) => void;
  readonly testId?: string;
  readonly onCloseAutoFocus?: (event: Event) => void;
}

function JumpSheetContent({
  value,
  onPick,
  testId,
  onCloseAutoFocus,
}: JumpSheetContentProps) {
  return (
    <SheetContent
      side='bottom'
      showCloseButton={false}
      className='max-h-[85dvh] gap-0 overflow-y-auto rounded-t-2xl pt-2 pr-[max(1rem,env(safe-area-inset-right))] pb-[max(1rem,env(safe-area-inset-bottom))] pl-[max(1rem,env(safe-area-inset-left))]'
      onOpenAutoFocus={focusShownDay}
      onCloseAutoFocus={onCloseAutoFocus}
      data-testid={testId}
    >
      <div className='flex items-center gap-2'>
        <SheetTitle className='min-w-0 flex-1 text-lg font-semibold'>
          Jump to date
        </SheetTitle>
        <SheetDescription className='sr-only'>
          Pick a day to show in the journals.
        </SheetDescription>
        <SheetClose asChild>
          <Button variant='ghost' size='icon' className='size-11 shrink-0'>
            <XIcon aria-hidden='true' />
            <span className='sr-only'>Close</span>
          </Button>
        </SheetClose>
      </div>
      <div className='flex justify-center'>
        <JumpCalendar
          value={value}
          onPick={onPick}
          className='p-0 [--cell-size:min(--spacing(11),calc((100vw-2rem)/7))]'
        />
      </div>
    </SheetContent>
  );
}

interface JumpCalendarProps {
  readonly value: string | undefined;
  readonly onPick: (date: string) => void;
  readonly className?: string;
}

function JumpCalendar({ value, onPick, className }: JumpCalendarProps) {
  const selected = value ? parseISO(value) : undefined;
  return (
    <Calendar
      mode='single'
      selected={selected}
      defaultMonth={selected}
      className={className}
      onSelect={day => {
        if (day) onPick(format(day, 'yyyy-MM-dd'));
      }}
    />
  );
}

/**
 * Opens the calendar on the day jumped to, or on today, rather than on the
 * month's previous-month button, Radix's first focusable.
 */
function focusShownDay(event: Event) {
  if (!(event.target instanceof HTMLElement)) return;
  const day =
    event.target.querySelector<HTMLElement>('[data-selected="true"] button') ??
    event.target.querySelector<HTMLElement>('[data-today="true"] button');
  if (!day) return;
  event.preventDefault();
  day.focus();
}

function TriggerLabel({ value }: { readonly value: string | undefined }) {
  return value ? (
    <>{format(parseISO(value), 'PPP')}</>
  ) : (
    <span>Jump to date...</span>
  );
}
