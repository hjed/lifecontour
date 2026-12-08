'use client';

import { useId } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { TaskIconGlyph } from '@/components/tasks/TaskIconGlyph';
import { Button } from '@/components/ui/button';
import { useTaskLists } from '@/lib/api/task-lists';
import { journalRefWording } from '@/lib/task-display';
import { cn } from '@/lib/utils';
import type { TaskListSummaryResource } from '@/types/task-lists';
import type { SectionContentRenderProps } from './Sidebar';

function SidebarTaskListEntry({
  list,
  isActive,
}: {
  readonly list: TaskListSummaryResource;
  readonly isActive: boolean;
}) {
  const ids = useId();
  const nameId = `${ids}-name`;
  const descriptionId = `${ids}-description`;
  const {
    name,
    icon,
    open_task_count: openCount,
    associated_journal: journal,
  } = list.attributes;

  return (
    <li>
      <Button
        variant='ghost'
        size='sm'
        className={cn(
          'h-auto w-full justify-start gap-2 px-2 py-1.5 font-normal',
          'hover:bg-accent hover:text-accent-foreground',
          'focus-visible:ring-ring focus-visible:ring-2 focus-visible:ring-offset-2',
          isActive && 'bg-accent text-accent-foreground font-medium'
        )}
        asChild
      >
        <Link
          href={`/tasks/${list.id}` as Route}
          aria-current={isActive ? 'page' : undefined}
          aria-labelledby={nameId}
          aria-describedby={descriptionId}
        >
          <span
            data-testid='sidebar-task-list-icon'
            className='flex size-3 shrink-0'
          >
            {icon && <TaskIconGlyph icon={icon} className='size-3' />}
          </span>
          <span className='min-w-0 flex-1'>
            <span id={nameId} className='block truncate'>
              {name}
            </span>
            {journal && (
              <span
                data-testid='sidebar-task-list-journal'
                className='text-muted-foreground block truncate text-xs'
              >
                {journalRefWording(journal)}
              </span>
            )}
          </span>
          <span
            aria-hidden='true'
            className='text-muted-foreground text-xs tabular-nums'
          >
            {openCount}
          </span>
          <span id={descriptionId} className='sr-only'>
            {journal
              ? `${journalRefWording(journal)}, ${openCount} open`
              : `${openCount} open`}
          </span>
        </Link>
      </Button>
    </li>
  );
}

/**
 * The Tasks section's entries: each active list in the user's order, with its
 * icon and open-task count. It reads the listing the Tasks overview reads, so
 * the two share one request, and a task write's count refresh reaches both.
 * Like the tag trees, it says nothing when the lists fail to load: *All lists*
 * still leads to the overview, which does.
 */
export function SidebarTaskLists({ isActiveLink }: SectionContentRenderProps) {
  const lists = useTaskLists();

  if (lists.isLoading) {
    return (
      <div className='text-muted-foreground flex h-auto w-full cursor-not-allowed items-center px-2 py-1.5 text-sm opacity-50'>
        Loading lists...
      </div>
    );
  }

  if (!lists.data || lists.data.data.length === 0) return null;

  return (
    <ul aria-label='Task lists' className='m-0 space-y-1 p-0'>
      {lists.data.data.map(list => (
        <SidebarTaskListEntry
          key={list.id}
          list={list}
          isActive={isActiveLink(`/tasks/${list.id}` as Route)}
        />
      ))}
    </ul>
  );
}
