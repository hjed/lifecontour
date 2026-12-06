import Link from 'next/link';
import type { Route } from 'next';
import { Badge } from '@/components/ui/badge';
import type { TaskListRef } from '@/types/task-lists';

interface TaskListLabelProps {
  readonly list: TaskListRef;
  readonly testId: string;
}

/**
 * "On Packing", linked to the list: where a list task shown elsewhere can be
 * acted on. An archived list is marked so, as the reason the task cannot be
 * acted on where it is shown.
 */
export function TaskListLabel({ list, testId }: TaskListLabelProps) {
  return (
    <p
      data-testid={testId}
      className='text-muted-foreground mt-1 flex flex-wrap items-center gap-x-1.5 text-sm'
    >
      On{' '}
      <Link
        href={`/tasks/${list.id}` as Route}
        className='text-foreground inline-flex max-w-full min-w-0 items-center underline-offset-4 hover:underline max-sm:min-h-11 max-sm:min-w-11'
      >
        <span className='min-w-0 wrap-anywhere'>{list.name}</span>
      </Link>
      {list.archived && (
        <>
          {' '}
          <Badge variant='outline'>Archived</Badge>
        </>
      )}
    </p>
  );
}
