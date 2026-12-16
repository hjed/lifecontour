/**
 * JournalSearchCombobox component for searching and selecting parent journals.
 *
 * Provides a searchable combobox interface for selecting parent journals with
 * debounced search, keyboard navigation, and proper accessibility.
 */

'use client';

import { useState, useEffect, useId, useRef, type Ref } from 'react';
import { Search, Book } from 'lucide-react';
import { format, parseISO } from 'date-fns';
import { cn } from '@/lib/utils';
import { Input } from '@/components/ui/input';
import { Card, CardContent } from '@/components/ui/card';
import { JournalResource } from '@/types/journals';
import { useJournalSearch } from '@/lib/api/journals';

// Delay to prevent dropdown from closing before click events are processed
const BLUR_DELAY_MS = 200;

interface JournalSearchComboboxProps {
  readonly onSelect: (journal: JournalResource) => void;
  readonly onClear?: () => void;
  readonly onSearchChange?: (query: string) => void;
  readonly placeholder?: string;
  readonly inputId?: string;
  readonly excludeJournalId?: string;
  readonly value?: string; // Currently selected title (optional)
  readonly className?: string;
  readonly disabled?: boolean;
  /** Mark the input invalid, for a form field holding a refusal. */
  readonly invalid?: boolean;
  /** Ids of the elements describing the input (a field's description, message). */
  readonly describedById?: string;
  /**
   * The input element, for a form library that focuses a field it rejects
   * (react-hook-form's `field.ref`).
   */
  readonly inputRef?: Ref<HTMLInputElement>;
  /** Words a result's date from its `event_date_range.start`; "Nov 20, 2026" by default. */
  readonly formatDate?: (start: string) => string;
}

function defaultFormatDate(start: string): string {
  return format(parseISO(start), 'MMM d, yyyy');
}

export function JournalSearchCombobox({
  onSelect,
  onClear,
  onSearchChange,
  placeholder = 'Search journals...',
  inputId,
  excludeJournalId,
  value = '',
  className,
  disabled = false,
  invalid = false,
  describedById,
  inputRef,
  formatDate = defaultFormatDate,
}: JournalSearchComboboxProps) {
  // Per instance: the New dialog mounts more than one of these at once.
  const listboxId = `${useId()}-journal-search-results`;
  const [searchQuery, setSearchQuery] = useState(value);
  const [prevValue, setPrevValue] = useState(value);
  const [showResults, setShowResults] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(-1);
  const blurTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Sync searchQuery when the value prop changes externally (e.g., edit flow)
  if (value !== prevValue) {
    setPrevValue(value);
    setSearchQuery(value);
  }

  const {
    journals: filteredJournals,
    hasQuery,
    isLoading,
    isError,
  } = useJournalSearch(searchQuery, { excludeJournalId });
  // A refetch can shrink the list under the highlight.
  const highlighted: JournalResource | undefined =
    selectedIndex >= 0 ? filteredJournals[selectedIndex] : undefined;

  // Cleanup timeout on unmount
  useEffect(() => {
    return () => {
      if (blurTimeoutRef.current) {
        clearTimeout(blurTimeoutRef.current);
      }
    };
  }, []);

  const handleSelect = (journal: JournalResource) => {
    onSelect(journal);
    setSearchQuery(journal.attributes.title);
    setShowResults(false);
    setSelectedIndex(-1);
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value;
    setSearchQuery(value);
    setShowResults(value.length > 0);
    setSelectedIndex(-1);
    // Notify consumer of user-initiated input changes
    onSearchChange?.(value);
    // If the user clears the input, notify the parent so it can reset
    // its stored selection (e.g. parentId) to stay in sync.
    if (!value && onClear) {
      onClear();
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      setShowResults(false);
      setSelectedIndex(-1);
      return;
    }

    if (!showResults || filteredJournals.length === 0) {
      return;
    }

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex(prev =>
        prev < filteredJournals.length - 1 ? prev + 1 : 0
      );
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex(prev =>
        prev > 0 ? prev - 1 : filteredJournals.length - 1
      );
    } else if (e.key === 'Enter' && highlighted) {
      e.preventDefault();
      handleSelect(highlighted);
    }
  };

  return (
    <div className={cn('relative w-full', className)}>
      <div className='relative'>
        <Search className='text-muted-foreground absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2' />
        <Input
          ref={inputRef}
          id={inputId}
          type='text'
          placeholder={placeholder}
          value={searchQuery}
          onChange={handleInputChange}
          onKeyDown={handleKeyDown}
          onFocus={() => searchQuery && setShowResults(true)}
          onBlur={() => {
            // Clear any existing timeout
            if (blurTimeoutRef.current) {
              clearTimeout(blurTimeoutRef.current);
            }
            // Set new timeout
            blurTimeoutRef.current = setTimeout(
              () => setShowResults(false),
              BLUR_DELAY_MS
            );
          }}
          className='pl-10'
          disabled={disabled}
          autoComplete='off'
          role='combobox'
          aria-expanded={showResults}
          aria-haspopup='listbox'
          aria-controls={showResults ? listboxId : undefined}
          aria-invalid={invalid || undefined}
          aria-describedby={describedById || undefined}
        />
      </div>

      {showResults && (hasQuery || isLoading) && (
        <Card className='absolute top-full right-0 left-0 z-50 mt-1 max-h-60 overflow-auto'>
          <CardContent className='p-0'>
            {isLoading && (
              <div className='flex items-center gap-2 p-3'>
                <div className='border-primary h-4 w-4 animate-spin rounded-full border-2 border-t-transparent' />
                <span>Searching...</span>
              </div>
            )}

            {isError && (
              <div className='text-destructive p-3'>
                <span>Error searching journals</span>
              </div>
            )}

            {!isLoading &&
              !isError &&
              filteredJournals.length === 0 &&
              hasQuery && (
                <div className='text-muted-foreground p-3'>
                  <span>No journals found</span>
                </div>
              )}

            {!isLoading && !isError && filteredJournals.length > 0 && (
              <ul id={listboxId} role='listbox' className='m-0 list-none p-0'>
                {filteredJournals.map(
                  (journal: JournalResource, index: number) => {
                    const isSelected = index === selectedIndex;
                    return (
                      <li
                        key={journal.id}
                        role='option'
                        aria-selected={isSelected}
                      >
                        <button
                          type='button'
                          className={cn(
                            'hover:bg-muted flex w-full flex-col items-start gap-1 p-3 text-left',
                            isSelected && 'bg-muted'
                          )}
                          onMouseDown={e => {
                            // Prevent input blur so click event can fire reliably on mobile/desktop
                            e.preventDefault();
                          }}
                          onClick={() => handleSelect(journal)}
                        >
                          <div className='flex w-full items-center gap-2'>
                            <Book className='text-muted-foreground h-4 w-4 shrink-0' />
                            <span className='flex-1 truncate font-medium'>
                              {journal.attributes.title}
                            </span>
                            <span className='text-muted-foreground shrink-0 text-xs'>
                              {formatDate(
                                journal.attributes.event_date_range.start
                              )}
                            </span>
                          </div>
                        </button>
                      </li>
                    );
                  }
                )}
              </ul>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
