import { GripVertical } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SortableItemHandle } from '@/components/ui/sortable';
import { cn } from '@/lib/utils';

interface DragHandleProps {
  /** What pressing it does, naming the item: "Reorder House". */
  readonly label: string;
  readonly className?: string;
}

/**
 * The one control that moves its sortable item, by mouse, keyboard or a
 * press-and-hold on touch. A swipe across it still scrolls the page. 44px
 * square on phones.
 */
export function DragHandle({ label, className }: DragHandleProps) {
  return (
    <SortableItemHandle asChild>
      <Button
        variant='ghost'
        size='icon-sm'
        aria-label={label}
        className={cn(
          'text-muted-foreground touch-manipulation max-sm:size-11',
          className
        )}
      >
        <GripVertical aria-hidden='true' />
      </Button>
    </SortableItemHandle>
  );
}
