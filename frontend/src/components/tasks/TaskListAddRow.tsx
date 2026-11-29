'use client';

import type { RefObject } from 'react';
import { useForm } from 'react-hook-form';
import { Plus } from 'lucide-react';
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { useCreateListTask } from '@/lib/api/list-tasks';

interface TaskListAddRowProps {
  readonly listId: string;
  readonly listName: string;
  /** Lets the list's empty state put the cursor here. */
  readonly inputRef: RefObject<HTMLInputElement | null>;
}

interface AddRowValues {
  text: string;
}

/**
 * The always-present row at the foot of a list's open tasks: type and press
 * Enter to add a task at the bottom.
 *
 * The row keeps focus, so tasks can be entered one after another. Once a task
 * is added the row is cleared only if it still holds what was sent: whatever
 * was typed while the add was out is kept, as is the text of an add that
 * failed.
 */
export function TaskListAddRow({
  listId,
  listName,
  inputRef,
}: TaskListAddRowProps) {
  const create = useCreateListTask();
  const form = useForm<AddRowValues>({ defaultValues: { text: '' } });

  const add = form.handleSubmit(({ text }) => {
    const trimmed = text.trim();
    if (trimmed === '' || create.isPending) return;
    create.mutate(
      { listId, text: trimmed },
      {
        onSuccess: () => {
          if (form.getValues('text') === text) form.reset();
        },
      }
    );
  });

  return (
    <Form {...form}>
      <form onSubmit={add} data-testid='task-list-add-row'>
        <FormField
          control={form.control}
          name='text'
          render={({ field }) => (
            <FormItem className='text-muted-foreground flex min-h-13 items-center gap-3'>
              <span className='flex size-11 shrink-0 items-center justify-center'>
                <Plus aria-hidden='true' className='size-4' />
              </span>
              <FormLabel className='sr-only'>
                Add a task to {listName}
              </FormLabel>
              <FormControl>
                <Input
                  {...field}
                  ref={element => {
                    field.ref(element);
                    inputRef.current = element;
                  }}
                  placeholder='Add a task'
                  autoComplete='off'
                  enterKeyHint='enter'
                  aria-busy={create.isPending}
                  className='text-foreground h-11 flex-1 border-0 bg-transparent px-0 shadow-none dark:bg-transparent'
                />
              </FormControl>
              <FormDescription className='shrink-0 text-xs max-sm:hidden'>
                Enter to add
              </FormDescription>
            </FormItem>
          )}
        />
      </form>
    </Form>
  );
}
