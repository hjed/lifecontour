'use client';

import { useId, useRef, useState } from 'react';
import { Filter, Search, XIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import type { JournalFilters as JournalFiltersType } from '@/types/journals';
import { JournalFilters } from './JournalFilters';

interface JournalFiltersSheetProps {
  readonly searchQuery: string;
  readonly onSearchChange: (query: string) => void;
  readonly filters: JournalFiltersType;
  readonly onFiltersChange: (filters: JournalFiltersType) => void;
  /** How many things narrow the list (`countActiveJournalFilters`). */
  readonly activeCount: number;
  /** The journals matching, or `undefined` while they load. */
  readonly resultCount: number | undefined;
  /** Whether Clear all has anything to clear, a jumped-to date included. */
  readonly canClear: boolean;
  readonly onClearAll: () => void;
}

function showLabel(resultCount: number | undefined): string {
  if (resultCount === undefined) return 'Show results';
  return `Show ${resultCount} journal${resultCount === 1 ? '' : 's'}`;
}

/**
 * The journals page's search and filters on a phone: a Filters chip, with
 * its count, that opens them in a bottom sheet.
 */
export function JournalFiltersSheet({
  searchQuery,
  onSearchChange,
  filters,
  onFiltersChange,
  activeCount,
  resultCount,
  canClear,
  onClearAll,
}: JournalFiltersSheetProps) {
  const [open, setOpen] = useState(false);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const searchId = useId();

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant='outline'
          className='min-h-11 gap-2'
          aria-label={
            activeCount > 0 ? `Filters, ${activeCount} active` : 'Filters'
          }
          data-testid='journal-filters-trigger'
        >
          <Filter aria-hidden='true' />
          Filters
          {activeCount > 0 && <Badge variant='secondary'>{activeCount}</Badge>}
        </Button>
      </SheetTrigger>
      <SheetContent
        side='bottom'
        showCloseButton={false}
        onOpenAutoFocus={event => {
          event.preventDefault();
          titleRef.current?.focus();
        }}
        className='max-h-[85dvh] gap-3 rounded-t-2xl pt-2 pr-[max(1rem,env(safe-area-inset-right))] pb-[max(1rem,env(safe-area-inset-bottom))] pl-[max(1rem,env(safe-area-inset-left))]'
      >
        <div className='flex items-center gap-2'>
          <SheetTitle
            ref={titleRef}
            tabIndex={-1}
            className='min-w-0 flex-1 text-lg font-semibold outline-none'
          >
            Filters
          </SheetTitle>
          <SheetDescription className='sr-only'>
            Search and narrow the journals list.
          </SheetDescription>
          <SheetClose asChild>
            <Button variant='ghost' size='icon' className='size-11 shrink-0'>
              <XIcon aria-hidden='true' />
              <span className='sr-only'>Close</span>
            </Button>
          </SheetClose>
        </div>

        <div className='flex min-h-0 flex-col gap-4 overflow-y-auto'>
          <div className='flex flex-col gap-2'>
            <Label htmlFor={searchId}>Search journals</Label>
            <div className='relative'>
              <Search
                className='text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2'
                aria-hidden='true'
              />
              <Input
                id={searchId}
                type='search'
                placeholder='Search journals...'
                value={searchQuery}
                onChange={event => onSearchChange(event.target.value)}
                className='h-11 pl-10 text-base'
                data-testid='search-input-sheet'
              />
            </div>
          </div>
          <JournalFilters
            filters={filters}
            onFiltersChange={onFiltersChange}
            surface='sheet'
          />
        </div>

        <div className='flex gap-2 border-t pt-3'>
          <Button
            variant='outline'
            className='min-h-11 flex-1'
            disabled={!canClear}
            onClick={onClearAll}
            data-testid='clear-filters-sheet'
          >
            Clear all
          </Button>
          <Button
            className='min-h-11 flex-1'
            onClick={() => setOpen(false)}
            data-testid='journal-filters-show'
          >
            {showLabel(resultCount)}
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
