/**
 * JournalParentSelector component for setting/changing/removing the parent journal.
 *
 * Displays the current parent journal (if any) with a link and remove button.
 * Sets or changes the parent through a JournalPicker.
 */

'use client';

import { useState } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { BookOpen, X, ArrowUpRight, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { ParentJournalSummary, JournalResource } from '@/types/journals';
import { JournalPicker } from './JournalPicker';

interface JournalParentSelectorProps {
  /** ID of the current journal (excluded from search results to prevent cycles) */
  readonly currentJournalId: string;
  /** The current parent journal, if any */
  readonly parent?: ParentJournalSummary | null;
  /** Callback when a new parent journal is selected */
  readonly onParentChange: (parentId: string) => Promise<void>;
  /** Callback when the parent is removed */
  readonly onParentRemove: () => Promise<void>;
  readonly disabled?: boolean;
  readonly className?: string;
}

/**
 * Parent journal selector with inline display, search, and remove.
 */
export function JournalParentSelector({
  currentJournalId,
  parent,
  onParentChange,
  onParentRemove,
  disabled = false,
  className,
}: JournalParentSelectorProps) {
  const [isRemoving, setIsRemoving] = useState(false);

  const handleSelect = (journal: JournalResource) => onParentChange(journal.id);

  const handleRemove = async () => {
    setIsRemoving(true);
    try {
      await onParentRemove();
    } catch (error) {
      console.error('Failed to remove parent:', error);
    } finally {
      setIsRemoving(false);
    }
  };

  return (
    <div
      className={cn('flex flex-wrap items-center gap-2', className)}
      data-testid='parent-selector'
    >
      {parent && (
        <div className='flex min-w-0 items-center gap-2'>
          <BookOpen className='text-muted-foreground h-4 w-4 flex-shrink-0' />
          <Link
            href={`/journals/${parent.id}` as Route}
            className='hover:text-primary text-sm font-medium break-words transition-colors'
          >
            {parent.title}
            <ArrowUpRight className='ml-1 inline h-3 w-3' />
          </Link>
        </div>
      )}

      <JournalPicker
        title='Choose parent journal'
        triggerLabel={parent ? 'Change parent journal' : 'Set parent journal'}
        triggerContent={
          parent ? (
            'Change Parent'
          ) : (
            <>
              <Plus className='h-3 w-3' />
              Set Parent
            </>
          )
        }
        excludeJournalId={currentJournalId}
        testId='parent-picker'
        disabled={disabled || isRemoving}
        onSelect={handleSelect}
      />

      {parent && (
        <Button
          title='Removing a parent is temporarily disabled until backend explicitly supports null updates'
          variant='ghost'
          size='sm'
          onClick={handleRemove}
          disabled={true}
          className='h-6 w-6 p-0'
          aria-label='Remove parent journal'
        >
          <X className='h-3 w-3' />
        </Button>
      )}
    </div>
  );
}
