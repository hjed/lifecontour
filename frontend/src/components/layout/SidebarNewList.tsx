'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import type { Route } from 'next';
import { Plus } from 'lucide-react';
import { TaskListFormDialog } from '@/components/tasks/TaskListFormDialog';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface SidebarNewListProps {
  /**
   * Id of the Tasks section header. The Tasks overview has its own *New list*,
   * so the description says which one this is without changing its name.
   */
  readonly describedBy: string;
  readonly onNavigate?: (() => void) | undefined;
}

/**
 * The Tasks section's *New list*: the list form in create mode, then the new
 * list. The form and the navigation sheet close in the same render; the
 * sheet's exit animation keeps the form mounted while Radix releases its
 * scroll lock.
 */
export function SidebarNewList({
  describedBy,
  onNavigate,
}: SidebarNewListProps) {
  const router = useRouter();
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button
        type='button'
        variant='ghost'
        size='sm'
        className={cn(
          'text-muted-foreground h-auto w-full justify-start px-2 py-1.5 font-normal max-md:min-h-11',
          'hover:bg-accent hover:text-accent-foreground'
        )}
        onClick={() => setOpen(true)}
        aria-describedby={describedBy}
      >
        <Plus className='mr-2 h-3 w-3' aria-hidden='true' />
        New list
      </Button>
      <TaskListFormDialog
        open={open}
        onOpenChange={setOpen}
        subject={{
          kind: 'create',
          onCreated: list => {
            setOpen(false);
            onNavigate?.();
            router.push(`/tasks/${list.id}` as Route);
          },
        }}
      />
    </>
  );
}
