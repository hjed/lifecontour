'use client';

import { useRef, useState, type ReactNode, type RefObject } from 'react';
import { format, parseISO } from 'date-fns';
import { Book, Loader2, XIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Command,
  CommandGroup,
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
import { useJournalSearch } from '@/lib/api/journals';
import { cn } from '@/lib/utils';
import { closingOnConflict } from '@/lib/write-conflicts';
import type { JournalResource } from '@/types/journals';

type PickerSurface = 'popover' | 'sheet';

interface JournalPickerProps {
  /** Names the search box, and heads the phone sheet. */
  readonly title: string;
  /** The accessible name of the trigger. */
  readonly triggerLabel: string;
  readonly triggerContent: ReactNode;
  readonly excludeJournalId?: string;
  /** `{testId}-trigger` (from `md` up) and `{testId}-sheet-trigger` (below). */
  readonly testId: string;
  readonly disabled?: boolean;
  readonly align?: 'start' | 'end';
  /** Resolves once the choice is saved; a rejection keeps the picker open. */
  readonly onSelect: (journal: JournalResource) => Promise<void>;
}

/**
 * Searches the user's journals and hands back the one they choose.
 *
 * From `md` up it is a popover under its trigger; below `md` it is a bottom
 * sheet. Both triggers render and CSS shows one, so there is no JavaScript
 * media query.
 */
export function JournalPicker({
  title,
  triggerLabel,
  triggerContent,
  excludeJournalId,
  testId,
  disabled = false,
  align = 'start',
  onSelect,
}: JournalPickerProps) {
  const [openOn, setOpenOn] = useState<PickerSurface | null>(null);
  const [isChoosing, setIsChoosing] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);

  const focusSearch = (event: Event) => {
    event.preventDefault();
    searchRef.current?.focus();
  };

  const openChangeFor = (surface: PickerSurface) => (open: boolean) =>
    setOpenOn(open ? surface : null);

  const choose = async (journal: JournalResource) => {
    setIsChoosing(true);
    const saved = await closingOnConflict(onSelect(journal)).then(
      () => true,
      () => false
    );
    setIsChoosing(false);
    if (saved) setOpenOn(null);
  };

  const commandProps = {
    title,
    excludeJournalId,
    isChoosing,
    searchRef,
    onChoose: choose,
  };

  return (
    <>
      <Popover
        open={openOn === 'popover'}
        onOpenChange={openChangeFor('popover')}
      >
        <PopoverTrigger asChild>
          <Button
            variant='outline'
            size='sm'
            className='hidden h-6 gap-1 text-xs md:inline-flex'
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
          {openOn === 'popover' && (
            <JournalPickerCommand {...commandProps} surface='popover' />
          )}
        </PopoverContent>
      </Popover>

      <Sheet open={openOn === 'sheet'} onOpenChange={openChangeFor('sheet')}>
        <SheetTrigger asChild>
          <Button
            variant='outline'
            className='min-h-11 gap-1 md:hidden'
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
              Search your journals and choose one.
            </SheetDescription>
            <SheetClose asChild>
              <Button variant='ghost' size='icon' className='size-11 shrink-0'>
                <XIcon aria-hidden='true' />
                <span className='sr-only'>Close</span>
              </Button>
            </SheetClose>
          </div>
          {openOn === 'sheet' && (
            <JournalPickerCommand {...commandProps} surface='sheet' />
          )}
        </SheetContent>
      </Sheet>
    </>
  );
}

interface JournalPickerCommandProps {
  readonly title: string;
  readonly excludeJournalId?: string;
  readonly isChoosing: boolean;
  readonly surface: PickerSurface;
  readonly searchRef: RefObject<HTMLInputElement | null>;
  readonly onChoose: (journal: JournalResource) => void;
}

function JournalPickerCommand({
  title,
  excludeJournalId,
  isChoosing,
  surface,
  searchRef,
  onChoose,
}: JournalPickerCommandProps) {
  const [query, setQuery] = useState('');
  const { journals, searchedFor, isLoading, isError } = useJournalSearch(
    query,
    { excludeJournalId, recentWhenBlank: true }
  );
  const inSheet = surface === 'sheet';

  return (
    <Command
      label={title}
      shouldFilter={false}
      className={cn(inSheet && 'min-h-0 flex-1 p-0')}
    >
      <CommandInput
        ref={searchRef}
        placeholder='Search journals…'
        value={query}
        onValueChange={setQuery}
        className={cn(inSheet && 'text-base')}
        groupClassName={cn(inSheet && 'h-11!')}
      />
      <CommandList className={cn(inSheet && 'max-h-none flex-1')}>
        <PickerResults
          searchedFor={searchedFor}
          journals={journals}
          isLoading={isLoading}
          isError={isError}
          isChoosing={isChoosing}
          inSheet={inSheet}
          onChoose={onChoose}
        />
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

interface PickerResultsProps {
  readonly searchedFor: string;
  readonly journals: JournalResource[];
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly isChoosing: boolean;
  readonly inSheet: boolean;
  readonly onChoose: (journal: JournalResource) => void;
}

function PickerResults({
  searchedFor,
  journals,
  isLoading,
  isError,
  isChoosing,
  inSheet,
  onChoose,
}: PickerResultsProps) {
  if (isError) {
    return (
      <PickerMessage tone='error'>
        Could not search journals. Try again.
      </PickerMessage>
    );
  }
  if (isLoading) {
    return (
      <PickerMessage>
        <Loader2 className='mr-2 inline size-4 animate-spin' aria-hidden />
        Searching…
      </PickerMessage>
    );
  }
  if (journals.length === 0) {
    return searchedFor ? (
      <PickerMessage>No journals match “{searchedFor}”.</PickerMessage>
    ) : (
      <PickerMessage>You have no journals yet.</PickerMessage>
    );
  }
  return (
    <CommandGroup heading={searchedFor ? 'Results' : 'Recent journals'}>
      {journals.map(journal => (
        <CommandItem
          key={journal.id}
          value={journal.id}
          disabled={isChoosing}
          onSelect={() => onChoose(journal)}
          className={cn(inSheet && 'min-h-11')}
        >
          <Book className='text-muted-foreground' aria-hidden />
          <span className='min-w-0 flex-1 truncate font-medium'>
            {journal.attributes.title}
          </span>
          <span className='text-muted-foreground shrink-0 text-xs'>
            {format(
              parseISO(journal.attributes.event_date_range.start),
              'd MMM yyyy'
            )}
          </span>
        </CommandItem>
      ))}
    </CommandGroup>
  );
}

function PickerMessage({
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
