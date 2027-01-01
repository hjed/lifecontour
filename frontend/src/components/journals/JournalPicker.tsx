'use client';

import { useState } from 'react';
import { format, parseISO } from 'date-fns';
import { Book, Loader2 } from 'lucide-react';
import { CommandGroup } from '@/components/ui/command';
import { useJournalSearch } from '@/lib/api/journals';
import type { JournalResource } from '@/types/journals';
import {
  PickerCommand,
  PickerItem,
  PickerMessage,
  ResponsivePicker,
  type PickerTriggerProps,
} from './ResponsivePicker';

interface JournalPickerProps extends PickerTriggerProps {
  readonly excludeJournalId?: string;
  /** Resolves once the choice is saved; a rejection keeps the picker open. */
  readonly onSelect: (journal: JournalResource) => Promise<void>;
}

/** Searches the user's journals and hands back the one they choose. */
export function JournalPicker({
  excludeJournalId,
  onSelect,
  ...trigger
}: JournalPickerProps) {
  return (
    <ResponsivePicker
      {...trigger}
      sheetDescription='Search your journals and choose one.'
    >
      <JournalPickerCommand
        excludeJournalId={excludeJournalId}
        onSelect={onSelect}
      />
    </ResponsivePicker>
  );
}

interface JournalPickerCommandProps {
  readonly excludeJournalId?: string;
  readonly onSelect: (journal: JournalResource) => Promise<void>;
}

function JournalPickerCommand({
  excludeJournalId,
  onSelect,
}: JournalPickerCommandProps) {
  const [query, setQuery] = useState('');
  const { journals, searchedFor, isLoading, isError } = useJournalSearch(
    query,
    { excludeJournalId, recentWhenBlank: true }
  );

  return (
    <PickerCommand
      placeholder='Search journals…'
      query={query}
      onQueryChange={setQuery}
    >
      <PickerResults
        searchedFor={searchedFor}
        journals={journals}
        isLoading={isLoading}
        isError={isError}
        onSelect={onSelect}
      />
    </PickerCommand>
  );
}

interface PickerResultsProps {
  readonly searchedFor: string;
  readonly journals: JournalResource[];
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly onSelect: (journal: JournalResource) => Promise<void>;
}

function PickerResults({
  searchedFor,
  journals,
  isLoading,
  isError,
  onSelect,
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
        <PickerItem
          key={journal.id}
          value={journal.id}
          onChoose={() => onSelect(journal)}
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
        </PickerItem>
      ))}
    </CommandGroup>
  );
}
