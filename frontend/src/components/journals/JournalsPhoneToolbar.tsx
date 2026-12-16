'use client';

import { useState, type ReactNode, type RefObject } from 'react';
import { CalendarIcon, Download, FileText, MoreHorizontal } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import type { CalendarViewMode } from './CalendarViewToggle';
import { JournalTagsSheet } from './JournalTagsSheet';
import { JournalViewMenu } from './JournalViewMenu';
import { JumpToDate } from './JumpToDate';

interface JournalsPhoneToolbarProps {
  readonly viewMode: CalendarViewMode;
  readonly onViewModeChange: (mode: CalendarViewMode) => void;
  readonly anchorDate?: string;
  readonly onJumpToDate: (date: string) => void;
  readonly reviewQueueCount: number;
  readonly onOpenReviewQueue: () => void;
  readonly onOpenExport: () => void;
  /** Where the export dialog and review queue return focus on a phone. */
  readonly moreButtonRef: RefObject<HTMLButtonElement | null>;
  readonly filtersSheet: ReactNode;
}

/**
 * The journals page's one-row toolbar below `md`: the view, Tags, Filters,
 * and a More menu holding the actions the desktop toolbar shows as buttons.
 */
export function JournalsPhoneToolbar({
  viewMode,
  onViewModeChange,
  anchorDate,
  onJumpToDate,
  reviewQueueCount,
  onOpenReviewQueue,
  onOpenExport,
  moreButtonRef,
  filtersSheet,
}: JournalsPhoneToolbarProps) {
  const [jumpOpen, setJumpOpen] = useState(false);

  return (
    <div className='flex items-center gap-2 md:hidden'>
      <JournalViewMenu value={viewMode} onChange={onViewModeChange} />
      <JournalTagsSheet />
      {filtersSheet}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            ref={moreButtonRef}
            variant='outline'
            size='icon'
            className='relative ml-auto size-11 shrink-0'
            aria-label={
              reviewQueueCount > 0
                ? `More journal actions, ${reviewQueueCount} to review`
                : 'More journal actions'
            }
            data-testid='journal-more-actions'
          >
            <MoreHorizontal aria-hidden='true' />
            {reviewQueueCount > 0 && (
              <span
                aria-hidden='true'
                className='bg-destructive absolute top-2 right-2 size-2 rounded-full'
              />
            )}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align='end'>
          <DropdownMenuGroup>
            <DropdownMenuItem
              className='min-h-11'
              onSelect={() => setJumpOpen(true)}
            >
              <CalendarIcon aria-hidden='true' />
              Jump to date
            </DropdownMenuItem>
            <DropdownMenuItem className='min-h-11' onSelect={onOpenExport}>
              <Download aria-hidden='true' />
              Export logbook
            </DropdownMenuItem>
            {reviewQueueCount > 0 && (
              <DropdownMenuItem
                className='min-h-11'
                onSelect={onOpenReviewQueue}
              >
                <FileText aria-hidden='true' />
                Review queue ({reviewQueueCount})
              </DropdownMenuItem>
            )}
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <JumpToDate
        value={anchorDate}
        onChange={onJumpToDate}
        testIdPrefix='jump-date-sheet'
        trigger='none'
        open={jumpOpen}
        onOpenChange={setJumpOpen}
        returnFocusTo={() => moreButtonRef.current}
      />
    </div>
  );
}
