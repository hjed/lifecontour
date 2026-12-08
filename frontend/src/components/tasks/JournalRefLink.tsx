import Link from 'next/link';
import type { Route } from 'next';
import { CalendarDays } from 'lucide-react';
import { formatIsoShortWeekdayDate } from '@/lib/date-utils';
import type { TaskJournalRef } from '@/types/tasks';

interface JournalRefLinkProps {
  readonly journal: TaskJournalRef;
  readonly testId: string;
}

/** A link to a journal, named "Title · Wed 18 Nov", or "· journal cancelled". */
export function JournalRefLink({ journal, testId }: JournalRefLinkProps) {
  return (
    <Link
      href={`/journals/${journal.id}` as Route}
      data-testid={testId}
      className='text-foreground inline-flex max-w-full min-w-0 items-center gap-1 underline-offset-4 hover:underline max-sm:min-h-11'
    >
      <CalendarDays aria-hidden='true' className='size-3.5 shrink-0' />
      <span className='min-w-0 wrap-anywhere'>
        {journal.title} ·{' '}
        {journal.cancelled ? (
          'journal cancelled'
        ) : (
          <time dateTime={journal.date}>
            {formatIsoShortWeekdayDate(journal.date)}
          </time>
        )}
      </span>
    </Link>
  );
}
