'use client';

import type { ReactNode, Ref } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { Download, FileText, Filter, Plus, Search } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import {
  CalendarViewToggle,
  type CalendarViewMode,
} from './CalendarViewToggle';
import { JournalTagsSheet } from './JournalTagsSheet';
import { JumpToDate } from './JumpToDate';

interface JournalsDesktopToolbarProps {
  readonly searchQuery: string;
  readonly onSearchChange: (query: string) => void;
  readonly viewMode: CalendarViewMode;
  readonly onViewModeChange: (mode: CalendarViewMode) => void;
  readonly anchorDate?: string;
  readonly onJumpToDate: (date: string) => void;
  /** Whether a search, filter, tag or jumped-to date is in force. */
  readonly canClear: boolean;
  readonly onClear: () => void;
  readonly reviewQueueCount: number;
  readonly onOpenReviewQueue: () => void;
  readonly exportButtonRef: Ref<HTMLButtonElement>;
  readonly onOpenExport: () => void;
  readonly showFilters: boolean;
  readonly onToggleFilters: () => void;
  /** Below `md`, where the search, Clear and filters panel are hidden. */
  readonly filtersSheet: ReactNode;
}

/** The journals page's search, view and action bar. */
export function JournalsDesktopToolbar({
  searchQuery,
  onSearchChange,
  viewMode,
  onViewModeChange,
  anchorDate,
  onJumpToDate,
  canClear,
  onClear,
  reviewQueueCount,
  onOpenReviewQueue,
  exportButtonRef,
  onOpenExport,
  showFilters,
  onToggleFilters,
  filtersSheet,
}: JournalsDesktopToolbarProps) {
  return (
    <Card>
      <CardContent className='pt-4 pb-4'>
        <div className='flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between'>
          <div className='flex flex-1 flex-wrap items-center gap-2'>
            <div className='relative hidden max-w-sm min-w-[200px] flex-1 md:block'>
              <Search className='text-muted-foreground absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2' />
              <Input
                placeholder='Search journals...'
                value={searchQuery}
                onChange={e => onSearchChange(e.target.value)}
                className='h-9 pl-10'
                data-testid='search-input'
              />
            </div>

            <CalendarViewToggle value={viewMode} onChange={onViewModeChange} />
            <JumpToDate
              value={anchorDate}
              onChange={onJumpToDate}
              testIdPrefix='jump-date-button'
              trigger='button'
            />

            {canClear && (
              <Button
                variant='outline'
                size='sm'
                className='hidden h-9 md:inline-flex'
                onClick={onClear}
                data-testid='clear-filters'
              >
                Clear
              </Button>
            )}
          </div>

          <div className='flex flex-wrap items-center gap-2'>
            {reviewQueueCount > 0 && (
              <Button
                variant='outline'
                size='sm'
                onClick={onOpenReviewQueue}
                className='text-destructive hover:text-destructive hover:bg-destructive/10 h-9 gap-2'
              >
                <FileText className='h-4 w-4' />
                Review Queue ({reviewQueueCount})
              </Button>
            )}
            <div className='md:hidden'>
              <JournalTagsSheet />
            </div>
            <div className='md:hidden'>{filtersSheet}</div>
            <Button
              ref={exportButtonRef}
              variant='outline'
              size='sm'
              onClick={onOpenExport}
              className='h-9 gap-2'
              data-testid='export-logbook'
            >
              <Download className='h-4 w-4' />
              Export Logbook
            </Button>
            <Button
              variant='outline'
              size='sm'
              onClick={onToggleFilters}
              className='hidden h-9 gap-2 md:inline-flex'
              data-testid='toggle-filters'
            >
              <Filter className='h-4 w-4' />
              {showFilters ? 'Hide' : 'Show'} Filters
            </Button>
            <Button
              asChild
              size='sm'
              className='h-9 gap-2'
              data-testid='new-journal'
            >
              <Link href={'/journals/new' as Route}>
                <Plus className='h-4 w-4' />
                New Journal
              </Link>
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
