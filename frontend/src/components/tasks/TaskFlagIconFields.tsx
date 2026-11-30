'use client';

import { Flag, Shapes } from 'lucide-react';

import { TaskIconGlyph } from '@/components/tasks/TaskIconGlyph';
import { TaskIconPicker } from '@/components/tasks/TaskIconPicker';
import { Button } from '@/components/ui/button';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import { Toggle } from '@/components/ui/toggle';
import { TASK_ICON_DISPLAY } from '@/lib/task-icon-display';
import type { TaskIcon } from '@/types/task-icons';

export interface TaskFlagIconFieldsProps {
  readonly flagged: boolean;
  readonly onFlaggedChange: (flagged: boolean) => void;
  readonly icon: TaskIcon | null;
  readonly onIconChange: (icon: TaskIcon | null) => void;
  readonly disabled: boolean;
}

/**
 * A task's Flag toggle and Icon button side by side. The icon is chosen in a
 * popover holding `TaskIconPicker`, which stays open while the user browses,
 * as its arrow keys change the choice on every move.
 */
export function TaskFlagIconFields({
  flagged,
  onFlaggedChange,
  icon,
  onIconChange,
  disabled,
}: TaskFlagIconFieldsProps) {
  return (
    <div className='flex flex-wrap gap-2'>
      <Toggle
        variant='outline'
        pressed={flagged}
        onPressedChange={onFlaggedChange}
        disabled={disabled}
        className='min-h-11 px-3 md:min-h-9'
      >
        <Flag aria-hidden='true' />
        Flag
      </Toggle>
      <Popover>
        <PopoverTrigger asChild>
          <Button
            type='button'
            variant='outline'
            disabled={disabled}
            aria-label={
              icon ? `Icon: ${TASK_ICON_DISPLAY[icon].label}` : undefined
            }
            className='min-h-11 md:min-h-9'
          >
            {icon ? (
              <TaskIconGlyph icon={icon} className='size-4' />
            ) : (
              <Shapes aria-hidden='true' />
            )}
            Icon
          </Button>
        </PopoverTrigger>
        <PopoverContent align='start' className='w-80 max-w-[calc(100vw-2rem)]'>
          <TaskIconPicker
            value={icon}
            onChange={onIconChange}
            disabled={disabled}
          />
        </PopoverContent>
      </Popover>
    </div>
  );
}
