/**
 * JournalSeriesBadge component for displaying and managing series memberships.
 *
 * Shows series badges (linking to the series page) with inline add/remove and
 * create-new-series functionality. Series group related journals — recurring
 * calendar events are grouped automatically, and users can group journals
 * manually (e.g. a series of medical appointments).
 */

'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Layers, X, Plus } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import type { JournalSeriesRef } from '@/types/journals';
import { SeriesPicker } from './SeriesPicker';

interface JournalSeriesBadgeProps {
  readonly series: JournalSeriesRef[];
  readonly onSeriesAdd?: (seriesId: string) => Promise<void>;
  readonly onSeriesRemove?: (seriesId: string) => Promise<void>;
  readonly onSeriesCreate?: (name: string) => Promise<void>;
  readonly disabled?: boolean;
  readonly className?: string;
}

/**
 * Series badge component with inline add/remove and create functionality.
 * Badges link to the series page listing all member journals.
 */
export function JournalSeriesBadge({
  series,
  onSeriesAdd,
  onSeriesRemove,
  onSeriesCreate,
  disabled = false,
  className,
}: JournalSeriesBadgeProps) {
  const [isRemoving, setIsRemoving] = useState(false);

  const handleRemoveSeries = async (seriesId: string) => {
    if (!onSeriesRemove) return;

    setIsRemoving(true);
    try {
      await onSeriesRemove(seriesId);
    } catch (error) {
      console.error('Failed to remove from series:', error);
    } finally {
      setIsRemoving(false);
    }
  };

  return (
    <div
      className={cn('flex flex-wrap items-center gap-2', className)}
      data-testid='series-badges'
    >
      {/* Existing Series Badges */}
      {series.map(item => (
        <Badge
          key={item.id}
          variant='outline'
          className='gap-1.5 pr-1 text-xs'
          data-testid={`series-badge-${item.id}`}
        >
          <Link
            href={`/journals/series/${item.id}`}
            className='flex items-center gap-1.5 hover:underline'
          >
            <Layers className='h-3 w-3' />
            <span>{item.name}</span>
          </Link>
          {onSeriesRemove && (
            <button
              type='button'
              onClick={() => handleRemoveSeries(item.id)}
              disabled={disabled || isRemoving}
              className='hover:bg-muted ml-1 rounded-sm p-0.5 transition-colors'
              aria-label={`Remove from series ${item.name}`}
              data-testid={`remove-series-${item.id}`}
            >
              <X className='h-3 w-3' />
            </button>
          )}
        </Badge>
      ))}

      {!disabled && onSeriesAdd && (
        <SeriesPicker
          title='Add to series'
          triggerLabel='Add to series'
          triggerContent={
            <>
              <Plus className='h-3 w-3' />
              Add to Series
            </>
          }
          testId='series-picker'
          disabled={isRemoving}
          excludeSeriesIds={series.map(item => item.id)}
          excludedMessage='Already in this series'
          onSelect={chosen => onSeriesAdd(chosen.id)}
          onCreate={onSeriesCreate}
        />
      )}
    </div>
  );
}
