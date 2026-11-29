/**
 * DashboardTaskRow — one task on the dashboard's Tasks card
 * (**W22**–**W27**).
 *
 * A bordered rounded row with a left accent bar and a hover shadow (**W22**),
 * holding the commitment as a prominent non-link line (**W23**), a
 * colour-coded due chip (**W25**), the *"On ‹list›"* and *"Due in ‹journal›"*
 * links (**W26**) and each linked contact as an avatar beside their name
 * (**W27**). The same row idiom `AgendaEntryRow` and `JournalTaskRow` already
 * use, so the three read alike.
 *
 * **A pure function of the payload row and its window, with no query and no
 * clock.** That is load-bearing rather than convenient: `days_away` counts
 * from the window's first day, both resolved by the server in the user's
 * configured zone, so the chip's day is that first day moved on by it.
 * Working it out from the browser's today would consult the *browser's* zone,
 * which near midnight can answer a day out — pinned in
 * `DashboardTaskRow.timezone.test.tsx`.
 *
 * **The action arrives as a slot** rather than being mounted here. It is the
 * one thing on this row that writes, so keeping it outside is what lets the
 * row stay pure and be asserted without a query client; the card supplies it,
 * and `taskTextId` is how the two ends agree on the id the action group is
 * described by without either handing it to the other.
 *
 * **W23** says the text is not a link, and there is nowhere for it to go: the
 * specification gives a task no detail route, because the dashboard is where a
 * commitment is *reminded of* and a journal is where it is worked with.
 *
 * **A task on a list** names its list and links to the list's page. It may
 * have a due date and no due journal: it still has a day, so it still has a
 * chip, but no *"Due in"* line, and a neutral colour since the colour is keyed
 * to the journal. An **overdue** one carries the overdue marker and is drawn
 * destructive whatever it is due in, because lateness is the one thing on the
 * card a reader must not miss.
 */

import type { ReactNode } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { CalendarClock } from 'lucide-react';
import { ContactAvatar } from '@/components/contacts/ContactAvatar';
import { Badge } from '@/components/ui/badge';
import { TaskFlagMarker } from '@/components/tasks/TaskFlagMarker';
import { TaskIconMarker } from '@/components/tasks/TaskIconMarker';
import type { HomeDashboardTask } from '@/lib/api/home-dashboard';
import { nameParts } from '@/lib/contact-names';
import {
  dueChipLabel,
  placedDay,
  rowTone,
  taskTextId,
} from '@/lib/dashboard-tasks-display';
import { OVERDUE_MARKER } from '@/lib/task-display';
import { cn } from '@/lib/utils';

interface DashboardTaskRowProps {
  /** The task, as the dashboard payload sent it. */
  readonly task: HomeDashboardTask;
  /**
   * The window's first day, `YYYY-MM-DD` in the user's zone — the day
   * `days_away` counts from, and so what the chip's day is read from.
   */
  readonly windowStart: string;
  /**
   * The inline action group (**W24**), mounted top-right of the text row.
   *
   * Optional so the row can be rendered — and asserted — without a mutation
   * behind it.
   */
  readonly actions?: ReactNode;
}

export function DashboardTaskRow({
  task,
  windowStart,
  actions,
}: DashboardTaskRowProps) {
  const {
    task_id,
    text,
    contacts,
    flagged,
    icon,
    due_journal,
    task_list,
    overdue,
  } = task;
  const tone = rowTone(task);

  return (
    <li
      data-testid={`dashboard-task-${task_id}`}
      className='border-border relative overflow-hidden rounded-lg border py-3 pr-3 pl-4 transition-shadow hover:shadow-sm'
    >
      <span
        aria-hidden='true'
        data-testid='dashboard-task-accent'
        className={cn('absolute inset-y-0 left-0 w-1', tone.accent)}
      />

      {/* W24 puts the action top-right of the text row and lets it wrap under
          the text when the column is narrow, which is what this shared
          `flex-wrap` does: the chip and the action travel together. */}
      <div className='flex flex-wrap items-start justify-between gap-x-3 gap-y-1'>
        <div className='flex min-w-0 items-start gap-2'>
          {icon && (
            <span className='flex h-6 items-center'>
              <TaskIconMarker icon={icon} testId='dashboard-task-icon' />
            </span>
          )}
          <p
            id={taskTextId(task_id)}
            data-testid='dashboard-task-text'
            className='min-w-0 font-medium wrap-anywhere'
          >
            {text}
          </p>
        </div>

        <div className='flex flex-wrap items-center justify-end gap-x-2 gap-y-1'>
          {flagged && <TaskFlagMarker />}
          {overdue && (
            <Badge
              data-testid='dashboard-task-overdue'
              variant='destructive'
              title={OVERDUE_MARKER.description}
            >
              {OVERDUE_MARKER.label}
            </Badge>
          )}
          {/* A `<time>`, and the `dateTime` is the point rather than tidiness:
              W25 makes the visible label **relative** for the first two days,
              so on those rows the day is in the markup even though the words
              are `Today`. It is the day the server placed the task on, which
              for a task due in a journal under way is today. */}
          <time
            dateTime={placedDay(task, windowStart)}
            data-testid='dashboard-task-chip'
            className={cn(
              'flex shrink-0 items-center gap-1 rounded-md border px-2 py-0.5 text-xs',
              tone.chip
            )}
          >
            <CalendarClock className='h-3 w-3' aria-hidden='true' />
            {dueChipLabel(task, windowStart)}
          </time>
          {actions}
        </div>
      </div>

      {task_list && (
        <p
          data-testid='dashboard-task-list'
          className='text-muted-foreground mt-1 text-sm break-words'
        >
          On{' '}
          <Link
            href={`/tasks/${task_list.id}` as Route}
            className='text-foreground inline-flex max-w-full min-w-0 items-center underline-offset-4 hover:underline max-sm:min-h-11 max-sm:min-w-11'
          >
            <span className='min-w-0 wrap-anywhere'>{task_list.name}</span>
          </Link>
        </p>
      )}

      {due_journal && (
        <p
          data-testid='dashboard-task-due'
          className='text-muted-foreground mt-1 text-sm break-words'
        >
          Due in{' '}
          <Link
            href={`/journals/${due_journal.id}` as Route}
            className='underline-offset-4 hover:underline'
          >
            {due_journal.title}
          </Link>
        </p>
      )}

      {contacts.length > 0 && (
        <ul
          data-testid='dashboard-task-contacts'
          className='mt-2 flex flex-wrap items-center gap-x-3 gap-y-1'
        >
          {contacts.map(contact => {
            const { first, last } = nameParts(contact.name);
            return (
              <li
                key={contact.contact_id}
                className='flex min-w-0 items-center gap-1.5'
              >
                {/* Hidden from assistive tech, because the name it is
                    labelled with is *already* beside it in text (W27).
                    `ContactAvatar` carries `role="img"` with the contact's
                    name, so without this a screen reader reads every contact
                    twice. The avatar is the decorative half of the pair here;
                    the text is what a sighted reader is reading too. */}
                <span aria-hidden='true' className='flex shrink-0'>
                  <ContactAvatar
                    firstName={first}
                    lastName={last}
                    {...(contact.photo_url
                      ? { imageUrl: contact.photo_url }
                      : {})}
                    size='sm'
                    className='h-6 w-6 text-[10px]'
                  />
                </span>
                <span className='text-muted-foreground min-w-0 text-sm break-words'>
                  {contact.name}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </li>
  );
}
