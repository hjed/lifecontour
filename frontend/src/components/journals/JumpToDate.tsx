'use client';

import { useState, type ComponentProps } from 'react';
import { format, parseISO } from 'date-fns';
import { CalendarIcon, ChevronDown, XIcon } from 'lucide-react';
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
  SheetTrigger,
} from '@/components/ui/sheet';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import { cn } from '@/lib/utils';

/** Finds the title triggers, so a view can focus whichever one CSS shows. */
export const JUMP_TITLE_SELECTOR = '[data-jump-title]';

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
      /** A heading-like trigger: a popover from `md` up, a sheet below. */
      readonly trigger: 'title';
      /** The date as the title shows it. */
      readonly label: string;
    }
  | {
      readonly trigger: 'none';
      readonly open: boolean;
      readonly onOpenChange: (open: boolean) => void;
      readonly returnFocusTo: () => HTMLElement | null;
    }
);

/**
 * Moves the journals views to a day: a button opening a popover, a title
 * opening a popover or (below `md`) a bottom sheet, or a bottom sheet with no
 * trigger, opened by its owner.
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

  if (props.trigger === 'title') {
    return (
      <>
        <JumpToDatePopover
          value={value}
          onChange={onChange}
          testId={testIdPrefix}
          title={props.label}
        />
        <TitleSheet
          value={value}
          onChange={onChange}
          testId={`${testIdPrefix}-sheet`}
          title={props.label}
        />
      </>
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

interface TitledSurfaceProps extends SurfaceProps {
  /** Shown as a title on the trigger in place of the toolbar button. */
  readonly title?: string;
}

function JumpToDatePopover({
  value,
  onChange,
  testId,
  title,
}: TitledSurfaceProps) {
  const [open, setOpen] = useState(false);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {title ? (
          <TitleTrigger
            title={title}
            testId={testId}
            className='hidden md:flex'
          />
        ) : (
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
        )}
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

function TitleSheet({
  value,
  onChange,
  testId,
  title,
}: SurfaceProps & { readonly title: string }) {
  const [open, setOpen] = useState(false);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <TitleTrigger title={title} testId={testId} className='md:hidden' />
      </SheetTrigger>
      <JumpSheetContent
        value={value}
        onPick={date => {
          onChange(date);
          setOpen(false);
        }}
      />
    </Sheet>
  );
}

interface TitleTriggerProps extends ComponentProps<typeof Button> {
  readonly title: string;
  readonly testId: string;
}

function TitleTrigger({
  title,
  testId,
  className,
  ...triggerProps
}: TitleTriggerProps) {
  return (
    <Button
      variant='ghost'
      className={cn(
        'h-11 min-w-0 flex-1 gap-1.5 text-base font-semibold',
        className
      )}
      aria-label={`${title}, jump to date`}
      data-testid={testId}
      data-jump-title=''
      {...triggerProps}
    >
      <span className='truncate'>{title}</span>
      <ChevronDown aria-hidden='true' />
    </Button>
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
