/**
 * JournalListItem component for displaying individual journal cards in a list.
 *
 * Displays journal title, date, type icons, tags, contacts, and content excerpt
 * with calendar color bar on the left edge.
 */

'use client';

import Link from 'next/link';
import type { Route } from 'next';
import {
  FileText,
  Calendar,
  Heart,
  ClipboardList,
  Plane,
  Image,
  Activity,
  Mountain,
  Trees,
  Timer,
  ArrowDownToLine,
  Droplets,
  TrendingUp,
  Waves,
  Ship,
  Snowflake,
  Cloud,
  Ban,
  GitBranch,
  ListChecks,
  MapPin,
  Target,
  Wrench,
} from 'lucide-react';
import { differenceInCalendarDays, parseISO } from 'date-fns';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { JournalType, EventState, CalendarInfoData } from '@/types/journals';
import { DisplayJournal } from '@/hooks/useDisplayJournals';
import { SearchHighlight } from '@/components/search/SearchHighlight';
import { ContactAvatar } from '@/components/contacts/ContactAvatar';
import { cn } from '@/lib/utils';
import {
  formatDateRange,
  isSameLocalDay,
  localDateIn,
  minutesIntoDayIn,
} from '@/lib/date-utils';
import { tasksDueWording } from '@/lib/task-display';
import { eventInstants, formatTimeShort } from '@/lib/calendarEventHelpers';
import { clockTime } from '@/lib/weekGridLayout';
import { JournalChildrenList } from './JournalChildrenList';

interface JournalListItemProps {
  readonly journal: DisplayJournal;
  readonly focusDate?: string; // YYYY-MM-DD
  readonly className?: string;
  /**
   * The day the list's heading names for this journal. On a phone, an event
   * that sits within it shows its times and calendar in place of the date.
   */
  readonly headingDay?: HeadingDay;
}

/** An ISO date as read in a zone, the user's for the journals list. */
export interface HeadingDay {
  readonly date: string;
  readonly timeZone: string;
}

// Icon mapping for journal types
const TYPE_ICONS: Record<
  JournalType,
  React.ComponentType<{ className?: string }>
> = {
  [JournalType.NOTE]: FileText,
  [JournalType.EVENT]: Calendar,
  [JournalType.MOOD_RATING]: Heart,
  [JournalType.PLAN]: ClipboardList,
  [JournalType.TRAVEL]: Plane,
  [JournalType.PHOTO_ALBUM]: Image,
  [JournalType.FITNESS]: Activity,
  [JournalType.OUTDOOR_ACTIVITY]: Mountain,
  [JournalType.BUSHWALKING]: Trees,
  [JournalType.JOGGING]: Timer,
  [JournalType.ABSEILING_TRIP]: ArrowDownToLine,
  [JournalType.CANYONING]: Droplets,
  [JournalType.CAVING]: Mountain,
  [JournalType.CANOEING]: Ship,
  [JournalType.CLIMBING]: TrendingUp,
  [JournalType.KAYAKING]: Waves,
  [JournalType.CROSS_COUNTRY_SKIING]: Snowflake,
  [JournalType.SNORKELLING]: Waves,
  [JournalType.DIVING]: ArrowDownToLine,
  [JournalType.DOWNHILL_SKIING]: Snowflake,
  [JournalType.OUTDOOR_PLANNING]: MapPin,
  [JournalType.OUTDOOR_TRAINING]: Target,
  [JournalType.GEAR_MAINTENANCE]: Wrench,
  [JournalType.GEAR_USAGE]: Wrench,
};

/**
 * Truncate content to specified length
 */
function truncateContent(content: string, maxLength: number = 200): string {
  if (content.length <= maxLength) return content;
  return content.substring(0, maxLength).trim() + '...';
}

/**
 * When a timed event happens on the heading's day, in the heading's zone, or
 * null when it does not sit within that day. An event that records no zone
 * gives its clock times as saved.
 */
function timedEventWhen(
  journal: DisplayJournal,
  event: CalendarInfoData,
  heading: HeadingDay
): string | null {
  const range = journal.event_date_range;
  if (!event.timezone) {
    const start = formatTimeShort(event.start_time);
    const end = formatTimeShort(event.end_time);
    if (!start || !isSameLocalDay(range.start, range.end)) return null;
    return end ? `${start} – ${end}` : start;
  }

  const { startAt, endAt } = eventInstants(range, event);
  const { date, timeZone } = heading;
  if (localDateIn(timeZone, startAt) !== date) return null;
  if (localDateIn(timeZone, endAt) !== date) return null;
  const start = clockTime(minutesIntoDayIn(timeZone, startAt));
  if (endAt === startAt) return start;
  return `${start} – ${clockTime(minutesIntoDayIn(timeZone, endAt))}`;
}

/**
 * An event's second line on a phone, under a day heading that already gives
 * the date: "18:00 – 19:00 · Main", or "All day · Main". Null when the date
 * should stay: a journal that is not an event, an event spanning days, or one
 * whose time is not set.
 */
function phoneEventLine(
  journal: DisplayJournal,
  heading: HeadingDay
): string | null {
  const event = journal.type_data?.event as CalendarInfoData | undefined;
  if (!event) return null;
  const { start, end } = journal.event_date_range;
  let when: string | null;
  if (event.is_all_day) when = isSameLocalDay(start, end) ? 'All day' : null;
  else if (event.start_time) when = timedEventWhen(journal, event, heading);
  else when = null;
  if (!when) return null;
  return journal.calendar ? `${when} · ${journal.calendar.name}` : when;
}

/**
 * JournalListItem component displays a journal card with all relevant information
 */
export function JournalListItem({
  journal,
  focusDate,
  className,
  headingDay,
}: JournalListItemProps) {
  const calendarColor = journal.calendar?.color || '#6b7280'; // Default gray

  const displayTitle = journal.highlightedTitle || journal.title;
  const displayContent =
    journal.highlightedContent || truncateContent(journal.content);

  const isCancelled =
    (journal.type_data?.event as CalendarInfoData | undefined)?.event_state ===
    EventState.CANCELLED;
  const isHierarchyNode =
    Boolean(journal.parent_id) || (journal.children_count ?? 0) > 0;
  // Null or absent means the endpoint did not compute a count — the search and
  // contact-journal payloads do not — so it collapses to the same "render
  // nothing" branch as a real zero without ever being stored as one. The
  // distinction is kept on the wire and in the transform, where a reader can
  // still tell "nothing due" from "nobody asked".
  const tasksDue = journal.tasks_due_count ?? 0;
  const eventLine = headingDay ? phoneEventLine(journal, headingDay) : null;

  // Calculate depth limit based on date proximity
  let shouldExpandChildren = true;
  if (journal.depth !== undefined && journal.depth !== null) {
    if (focusDate) {
      const distance = Math.abs(
        differenceInCalendarDays(
          parseISO(journal.event_date_range.start),
          parseISO(focusDate)
        )
      );
      const maxDepth = distance <= 7 ? 3 : 1;
      shouldExpandChildren = journal.depth < maxDepth;
    } else {
      shouldExpandChildren = journal.depth < 3; // Default 3 if no focus
    }
  }

  return (
    <Card
      key={journal.id}
      data-testid={`journal-${journal.id}`}
      className={cn(
        'relative overflow-hidden transition-shadow hover:shadow-md',
        'max-md:rounded-none max-md:bg-transparent max-md:shadow-none max-md:ring-0 max-md:[--card-spacing:--spacing(2.5)] max-md:hover:shadow-none',
        className
      )}
    >
      {/* Calendar color bar on left edge */}
      <div
        className='absolute top-0 left-0 h-full w-1'
        style={{ backgroundColor: calendarColor }}
        aria-hidden='true'
      />

      <CardHeader className='min-w-0 pl-5'>
        <div className='flex min-w-0 items-start justify-between gap-2'>
          <CardTitle className='flex min-w-0 items-center gap-2 text-base max-md:flex-wrap md:text-lg'>
            {/* Type icons */}
            <div className='flex gap-1' aria-label='Journal types'>
              {journal.types.map(type => {
                const Icon = TYPE_ICONS[type];
                return Icon ? (
                  <Icon
                    key={type}
                    className='text-muted-foreground h-4 w-4'
                    aria-label={type}
                  />
                ) : null;
              })}
            </div>
            {isHierarchyNode && (
              <GitBranch
                className='text-muted-foreground h-4 w-4'
                aria-label='Part of a hierarchy'
                data-testid='hierarchy-indicator'
              />
            )}
            {journal.calendar?.is_synced_to_google && (
              <Cloud
                className='text-muted-foreground h-4 w-4'
                aria-label='Synced to Google Calendar'
                data-testid='sync-indicator'
              />
            )}
            <Link
              href={`/journals/${journal.id}` as Route}
              className={cn(
                'min-w-0 hover:underline max-md:min-w-32 max-md:flex-1 max-md:truncate',
                isCancelled && 'text-muted-foreground line-through'
              )}
            >
              {journal.isSearchResult ? (
                <SearchHighlight text={displayTitle} fallback={journal.title} />
              ) : (
                journal.title
              )}
            </Link>
            {isCancelled && (
              <Badge
                variant='outline'
                className='text-muted-foreground border-muted-foreground ml-2 px-1 py-0 text-[10px] leading-none font-bold uppercase'
                data-testid='cancelled-badge'
              >
                <Ban className='mr-1 inline h-3 w-3' />
                Cancelled
              </Badge>
            )}
            {journal.has_pending_reviews && (
              <Badge
                variant='destructive'
                className='ml-2 px-1 py-0 text-[10px] leading-none font-bold uppercase'
                data-testid='needs-review-badge'
              >
                Needs Review
              </Badge>
            )}
            {tasksDue > 0 && (
              <Badge
                variant='secondary'
                className='ml-2 px-1 py-0 text-[10px] leading-none font-bold uppercase'
                data-testid='tasks-due-badge'
              >
                <ListChecks
                  className='mr-1 inline h-3 w-3'
                  aria-hidden='true'
                />
                {/*
                 * The short form is for the eye and the full phrase is for the
                 * ear. `aria-label` on a plain span is not reliably exposed —
                 * it needs a role to attach to — so the two are rendered
                 * separately rather than one overriding the other.
                 */}
                <span aria-hidden='true'>{tasksDue} due</span>
                <span className='sr-only'>{tasksDueWording(tasksDue)}</span>
              </Badge>
            )}
          </CardTitle>
        </div>
      </CardHeader>

      <CardContent className='space-y-1 pl-5 md:space-y-3'>
        {/* Date display */}
        <div className='text-muted-foreground text-sm'>
          <span className={cn(eventLine && 'hidden md:inline')}>
            {formatDateRange(
              journal.event_date_range.start,
              journal.event_date_range.end
            )}
          </span>
          {eventLine && <span className='md:hidden'>{eventLine}</span>}
        </div>

        {/* Tags */}
        {journal.tags.length > 0 && (
          <div className='hidden flex-wrap gap-1 md:flex'>
            {journal.tags.map(tag => (
              <Badge
                key={tag.id}
                variant='secondary'
                className='text-xs'
                style={tag.color ? { backgroundColor: tag.color } : undefined}
                data-testid={`tag-${tag.name}`}
              >
                {tag.name}
              </Badge>
            ))}
          </div>
        )}

        {/* Contact chips */}
        {journal.contacts.length > 0 && (
          <div
            className='flex items-center gap-1'
            data-testid='journal-contacts-stack'
          >
            <div className='flex -space-x-2 overflow-hidden'>
              {journal.contacts.slice(0, 3).map(contact => {
                const fallbackDisplayName =
                  contact.name?.trim() || `Contact ${contact.id}`;
                const nameParts = fallbackDisplayName.split(/\s+/);
                const firstName = contact.first_name ?? nameParts[0] ?? '';
                const lastName =
                  contact.last_name ?? nameParts.slice(1).join(' ');

                return (
                  <Link
                    key={`${contact.id}-${contact.relationship_type}`}
                    href={`/contacts/${contact.id}` as Route}
                    aria-label={`View ${contact.name || `Contact ${contact.id}`}`}
                    className='ring-background focus-visible:ring-primary inline-block rounded-full ring-2 hover:z-10 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none'
                  >
                    <ContactAvatar
                      firstName={firstName}
                      lastName={lastName}
                      imageUrl={contact.photo_url ?? undefined}
                      size='sm'
                    />
                  </Link>
                );
              })}
            </div>
            {journal.contacts.length > 3 && (
              <span
                className='text-muted-foreground ml-1 text-xs font-medium'
                data-testid='journal-contacts-overflow'
              >
                +{journal.contacts.length - 3}
              </span>
            )}
          </div>
        )}

        {/* Content excerpt */}
        {journal.content && (
          <p className='text-muted-foreground hidden text-sm md:block'>
            {journal.isSearchResult ? (
              <SearchHighlight
                text={displayContent}
                fallback={truncateContent(journal.content)}
              />
            ) : (
              truncateContent(journal.content)
            )}
          </p>
        )}

        {/* Children List */}
        {shouldExpandChildren &&
          journal.children &&
          journal.children.length > 0 && (
            <div className='pt-2'>
              <JournalChildrenList childJournals={journal.children} />
            </div>
          )}
      </CardContent>
    </Card>
  );
}
