'use client';

import { useState } from 'react';
import { format, parseISO } from 'date-fns';
import { CalendarIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Calendar } from '@/components/ui/calendar';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import { cn } from '@/lib/utils';

interface JumpToDateProps {
  /** The date jumped to, as `yyyy-MM-dd`. */
  readonly value?: string;
  /** Receives the picked day as `yyyy-MM-dd`. */
  readonly onChange: (date: string) => void;
  /** The trigger's test id, and the prefix of any other surface's ids. */
  readonly testIdPrefix: string;
}

/** A button that opens a calendar for moving the journals views to a day. */
export function JumpToDate({ value, onChange, testIdPrefix }: JumpToDateProps) {
  const [open, setOpen] = useState(false);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant='outline'
          size='sm'
          className={cn(
            'h-9 justify-start text-left font-normal',
            !value && 'text-muted-foreground'
          )}
          data-testid={testIdPrefix}
        >
          <CalendarIcon className='mr-2 h-4 w-4' />
          {value ? (
            format(parseISO(value), 'PPP')
          ) : (
            <span>Jump to date...</span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent className='w-auto p-0' align='start'>
        <Calendar
          mode='single'
          selected={value ? parseISO(value) : undefined}
          onSelect={day => {
            if (day) {
              onChange(format(day, 'yyyy-MM-dd'));
              setOpen(false);
            }
          }}
        />
      </PopoverContent>
    </Popover>
  );
}
