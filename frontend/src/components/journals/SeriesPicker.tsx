'use client';

import { useState } from 'react';
import { CalendarClock, CalendarOff, Loader2, Plus } from 'lucide-react';
import { CommandGroup } from '@/components/ui/command';
import { useJournalSeries } from '@/lib/api/journals';
import {
  MAX_SERIES_NAME_LENGTH,
  type JournalSeriesListItem,
} from '@/types/journals';
import {
  PickerCommand,
  PickerItem,
  PickerMessage,
  ResponsivePicker,
  type PickerTriggerProps,
} from './ResponsivePicker';

interface SeriesChoiceProps {
  readonly excludeSeriesIds: readonly string[];
  /** Shown when the typed name belongs to an excluded series. */
  readonly excludedMessage: string;
  /** Resolves once the choice is saved; a rejection keeps the picker open. */
  readonly onSelect: (series: JournalSeriesListItem) => Promise<void>;
  /** Offers to create a series the user typed a new name for. */
  readonly onCreate?: (name: string) => Promise<void>;
}

/** Lists the user's series, active ones first, and hands back the chosen one. */
export function SeriesPicker({
  excludeSeriesIds,
  excludedMessage,
  onSelect,
  onCreate,
  ...trigger
}: PickerTriggerProps & SeriesChoiceProps) {
  return (
    <ResponsivePicker
      {...trigger}
      sheetDescription='Search your series and choose one.'
    >
      <SeriesPickerCommand
        excludeSeriesIds={excludeSeriesIds}
        excludedMessage={excludedMessage}
        onSelect={onSelect}
        onCreate={onCreate}
      />
    </ResponsivePicker>
  );
}

function SeriesPickerCommand(choice: SeriesChoiceProps) {
  const [query, setQuery] = useState('');
  const { data, isError } = useJournalSeries();

  return (
    <PickerCommand
      placeholder='Search series…'
      query={query}
      onQueryChange={setQuery}
      maxLength={MAX_SERIES_NAME_LENGTH}
    >
      {data ? (
        <SeriesResults
          {...choice}
          allSeries={data.data}
          typedName={query.trim()}
        />
      ) : (
        <SeriesUnavailable isError={isError} />
      )}
    </PickerCommand>
  );
}

function SeriesUnavailable({ isError }: { readonly isError: boolean }) {
  return isError ? (
    <PickerMessage tone='error'>
      Could not load your series. Try again.
    </PickerMessage>
  ) : (
    <PickerMessage>
      <Loader2 className='mr-2 inline size-4 animate-spin' aria-hidden />
      Loading series…
    </PickerMessage>
  );
}

function hasEveryWord(name: string, typed: string): boolean {
  const lowerName = name.toLowerCase();
  return typed
    .toLowerCase()
    .split(/\s+/)
    .every(word => lowerName.includes(word));
}

interface SeriesResultsProps extends SeriesChoiceProps {
  readonly allSeries: readonly JournalSeriesListItem[];
  readonly typedName: string;
}

function SeriesResults({
  allSeries,
  typedName,
  excludeSeriesIds,
  excludedMessage,
  onSelect,
  onCreate,
}: SeriesResultsProps) {
  const isExcluded = (series: JournalSeriesListItem) =>
    excludeSeriesIds.includes(series.id);
  const matches = allSeries.filter(
    series => !isExcluded(series) && hasEveryWord(series.name, typedName)
  );
  const sameName = allSeries.filter(
    series => series.name.trim().toLowerCase() === typedName.toLowerCase()
  );
  const nameIsExcluded = sameName.length > 0 && sameName.every(isExcluded);
  const canCreate = onCreate && typedName && sameName.length === 0;

  if (matches.length === 0 && !canCreate) {
    return (
      <PickerMessage>
        {noMatchText({
          typedName,
          hasSeries: allSeries.length > 0,
          excludedMessage: nameIsExcluded ? excludedMessage : undefined,
        })}
      </PickerMessage>
    );
  }

  return (
    <>
      <SeriesGroup
        heading='Active'
        series={matches.filter(series => series.is_active)}
        onSelect={onSelect}
      />
      <SeriesGroup
        heading='Inactive'
        series={matches.filter(series => !series.is_active)}
        onSelect={onSelect}
      />
      {nameIsExcluded && <PickerMessage>{excludedMessage}</PickerMessage>}
      {canCreate && (
        <CommandGroup>
          <PickerItem value='create' onChoose={() => onCreate(typedName)}>
            <Plus className='text-muted-foreground' aria-hidden />
            <span className='min-w-0 flex-1 truncate'>
              Create “{typedName}”
            </span>
          </PickerItem>
        </CommandGroup>
      )}
    </>
  );
}

function noMatchText({
  typedName,
  hasSeries,
  excludedMessage,
}: {
  readonly typedName: string;
  readonly hasSeries: boolean;
  readonly excludedMessage?: string;
}): string {
  if (!typedName) {
    return hasSeries ? 'No other series to choose.' : 'You have no series yet.';
  }
  return excludedMessage ?? `No series match “${typedName}”.`;
}

function SeriesGroup({
  heading,
  series,
  onSelect,
}: {
  readonly heading: 'Active' | 'Inactive';
  readonly series: readonly JournalSeriesListItem[];
  readonly onSelect: (series: JournalSeriesListItem) => Promise<void>;
}) {
  if (series.length === 0) return null;
  const ActivityIcon = heading === 'Active' ? CalendarClock : CalendarOff;
  return (
    <CommandGroup heading={heading}>
      {series.map(item => (
        <PickerItem
          key={item.id}
          value={item.id}
          onChoose={() => onSelect(item)}
        >
          <ActivityIcon
            className={
              heading === 'Active' ? 'text-primary' : 'text-muted-foreground'
            }
            aria-hidden
          />
          <span className='min-w-0 flex-1 truncate font-medium'>
            {item.name}
          </span>
          <span className='text-muted-foreground shrink-0 text-xs'>
            {heading}
          </span>
        </PickerItem>
      ))}
    </CommandGroup>
  );
}
