'use client';

import { useId } from 'react';
import { ChevronDown } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import type { CalendarViewMode } from './CalendarViewToggle';

const VIEW_LABELS: Record<CalendarViewMode, string> = {
  list: 'List',
  month: 'Month',
  week: 'Week',
  day: 'Day',
  agenda: 'Agenda',
};

const VIEW_ORDER: readonly CalendarViewMode[] = [
  'list',
  'month',
  'week',
  'day',
  'agenda',
];

interface JournalViewMenuProps {
  readonly value: CalendarViewMode;
  readonly onChange: (mode: CalendarViewMode) => void;
}

/** The phone's view switch: the current view, with the others in a menu. */
export function JournalViewMenu({ value, onChange }: JournalViewMenuProps) {
  const label = VIEW_LABELS[value];
  const labelId = useId();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant='outline'
          className='min-h-11 min-w-0 shrink gap-1'
          aria-label={`View: ${label}`}
          data-testid='journal-view-menu'
        >
          <span className='truncate'>{label}</span>
          <ChevronDown aria-hidden='true' />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align='start'>
        <DropdownMenuLabel id={labelId}>View</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          aria-labelledby={labelId}
          value={value}
          onValueChange={next => {
            const mode = VIEW_ORDER.find(view => view === next);
            if (mode) onChange(mode);
          }}
        >
          {VIEW_ORDER.map(mode => (
            <DropdownMenuRadioItem key={mode} value={mode} className='min-h-11'>
              {VIEW_LABELS[mode]}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
