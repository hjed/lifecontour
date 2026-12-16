'use client';

import {
  ReactNode,
  RefObject,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { eachDayOfInterval, format, parseISO } from 'date-fns';
import { Loader2 } from 'lucide-react';
import { JournalListItem } from '@/components/journals/JournalListItem';
import { DisplayJournal } from '@/hooks/useDisplayJournals';
import { groupJournalsByDay } from '@/lib/journal-grouping';
import { getBrowserTimezone } from '@/lib/api/settings';
import { Button } from '@/components/ui/button';
import Link from 'next/link';
import { DailySummaryView } from '@/components/journals/DailySummaryView';

/**
 * Layout effects run before paint but do not exist on the server, where React
 * warns about them. The list only ever measures on the client, so fall back to
 * a plain effect during SSR.
 */
const useIsomorphicLayoutEffect =
  typeof window === 'undefined' ? useEffect : useLayoutEffect;

/**
 * Days that hold journals carry `data-scroll-anchor` so the list can measure
 * against one when older days are prepended. Only populated days qualify:
 * `groupJournalsByDay` merges contiguous runs of *empty* days into a single
 * collapsed group keyed by the run's start date, so an empty day next to the
 * incoming chunk is re-keyed and its element replaced — useless as an anchor.
 * A populated day is never merged, so React keeps its node across the prepend.
 */
const SCROLL_ANCHOR_SELECTOR = '[data-scroll-anchor]';

export interface DayGroupedJournalListProps {
  readonly journals: DisplayJournal[];
  readonly isLoadingNext?: boolean;
  readonly isLoadingPrevious?: boolean;
  readonly isRefetching?: boolean;
  readonly hasNextPage?: boolean;
  readonly hasPreviousPage?: boolean;
  readonly fetchNextPage?: () => void;
  readonly fetchPreviousPage?: () => void;
  readonly dateBounds?: { start: string; end: string };
  readonly collapseEmptyDays: boolean;
  readonly emptyState?: ReactNode;
  readonly onJumpToDate?: (date: string) => void;
  readonly focusDate?: string;
  readonly className?: string;
  /**
   * Sticky chrome pinned over the top of the viewport (the page toolbar). Its
   * bottom edge is where the reader's view of the page actually starts; without
   * it the viewport top is used.
   */
  readonly obscuredTopRef?: RefObject<HTMLElement | null>;
}

function entryCount(count: number): string {
  return `${count} ${count === 1 ? 'entry' : 'entries'}`;
}

export function DayGroupedJournalList({
  journals,
  isLoadingNext = false,
  isLoadingPrevious = false,
  isRefetching = false,
  hasNextPage = false,
  hasPreviousPage = false,
  fetchNextPage,
  fetchPreviousPage,
  dateBounds,
  collapseEmptyDays,
  emptyState,
  onJumpToDate,
  focusDate,
  className = '',
  obscuredTopRef,
}: DayGroupedJournalListProps) {
  const listRef = useRef<HTMLDivElement>(null);
  const topSentinelRef = useRef<HTMLDivElement>(null);
  const bottomSentinelRef = useRef<HTMLDivElement>(null);

  // Anchor captured when a previous-page fetch starts, so the days it prepends
  // don't shove the rest of the list down (see the two effects below).
  const prependAnchorRef = useRef<{ element: Element; top: number } | null>(
    null
  );

  const [hasScrolled, setHasScrolled] = useState(false);
  const [userHasScrolled, setUserHasScrolled] = useState(false);
  const [topInView, setTopInView] = useState(false);
  const [bottomInView, setBottomInView] = useState(false);
  // One fetch per continuous sentinel intersection: cleared when the sentinel
  // leaves the viewport. Without this bound, short lists (empty or filtered)
  // whose sentinels never leave view would fetch chunk after chunk forever —
  // date-chunk pagination never runs out of pages.
  const topFetchedThisVisitRef = useRef(false);
  const bottomFetchedThisVisitRef = useRef(false);
  const [expandedEmptyGroups, setExpandedEmptyGroups] = useState<Set<string>>(
    new Set()
  );

  // Initial scroll to today before enabling observers
  useEffect(() => {
    if (hasScrolled) return;
    if (isLoadingNext || isLoadingPrevious) return;

    const todayStr = format(new Date(), 'yyyy-MM-dd');
    const todayElement = document.querySelector(
      `[data-testid="journal-day-group-${todayStr}"]`
    );

    let scrollTimer: NodeJS.Timeout;
    let stateTimer: NodeJS.Timeout;

    if (todayElement) {
      scrollTimer = setTimeout(() => {
        todayElement.scrollIntoView({ block: 'center' });
        // Allow a brief moment for the scroll to settle before enabling observers
        stateTimer = setTimeout(() => setHasScrolled(true), 100);
      }, 50);
    } else if (journals.length > 0 || (!isLoadingNext && !isLoadingPrevious)) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setHasScrolled(true);
    }

    return () => {
      clearTimeout(scrollTimer);
      clearTimeout(stateTimer);
    };
  }, [journals, isLoadingNext, isLoadingPrevious, hasScrolled]);

  // Preserve the reading position across a previous-page fetch. Older days are
  // inserted *above* everything already on screen, so without compensation the
  // whole list drops by the height of the new content — the user loses their
  // place, and anything they were about to click moves out from under the
  // pointer mid-interaction.
  //
  // The anchor is the oldest day that already holds journals: everything the
  // fetch prepends or re-collapses lands above it, so restoring its viewport
  // offset restores the whole visible list. A list of nothing but empty days
  // has no such anchor and falls back to the bottom sentinel, which is always
  // last and so is also below every change. Measuring a real element rather
  // than a scrollHeight delta keeps this self-correcting — where the browser's
  // own scroll anchoring already did the work the delta is zero and we leave
  // the scroll position alone.
  //
  // Two things the reader does are not the prepend's doing and must survive:
  //
  // - Scrolling while the fetch is in flight. The captured offset is
  //   re-measured on every scroll, so only the shift the new days cause is
  //   undone, not the reader's own movement.
  // - Looking at something above the list. Older days land just below the top
  //   sentinel, so when the reader can see that point — on a phone the filters
  //   panel sits above the list — nothing they are looking at moves, and
  //   scrolling would carry what they are using (an open Select included)
  //   off-screen. The view starts below the sticky toolbar, not at the viewport
  //   top: the sentinel is observed with a 200px margin, so a reader paging up
  //   often has it hidden under the toolbar while reading the days below it.
  useIsomorphicLayoutEffect(() => {
    if (!isLoadingPrevious) return;
    const element =
      listRef.current?.querySelector(SCROLL_ANCHOR_SELECTOR) ??
      bottomSentinelRef.current;
    if (!element) return;
    prependAnchorRef.current = {
      element,
      top: element.getBoundingClientRect().top,
    };

    const rebaseline = () => {
      // Scroll events arrive a frame late; the fetch may have settled since.
      const anchor = prependAnchorRef.current;
      if (!anchor) return;
      anchor.top = anchor.element.getBoundingClientRect().top;
    };
    window.addEventListener('scroll', rebaseline, { passive: true });
    return () => window.removeEventListener('scroll', rebaseline);
  }, [isLoadingPrevious]);

  useIsomorphicLayoutEffect(() => {
    const anchor = prependAnchorRef.current;
    if (!anchor || isLoadingPrevious) return;
    prependAnchorRef.current = null;

    if (!anchor.element.isConnected) return;
    const insertionPoint = topSentinelRef.current?.getBoundingClientRect();
    const viewTop =
      obscuredTopRef?.current?.getBoundingClientRect().bottom ?? 0;
    if (insertionPoint && insertionPoint.bottom > viewTop) return;
    const delta = anchor.element.getBoundingClientRect().top - anchor.top;
    if (delta !== 0) {
      window.scrollBy(0, delta);
    }
  }, [journals, isLoadingPrevious, obscuredTopRef]);

  // Record the reader's first reach for older entries. Only attached once the
  // initial scroll-to-today above has settled, so that programmatic scroll is
  // not mistaken for the user reaching.
  //
  // The gestures count as well as the movement they produce: a short history
  // can leave the page with nothing to scroll, and then a `scroll` event can
  // never fire no matter how hard the reader spins the wheel — which would
  // strand them on the initial chunk with no way to page into the past.
  useEffect(() => {
    if (!hasScrolled || userHasScrolled) return;

    const handleReach = () => setUserHasScrolled(true);
    const events = ['scroll', 'wheel', 'touchmove'] as const;
    events.forEach(event =>
      window.addEventListener(event, handleReach, { passive: true })
    );
    return () =>
      events.forEach(event => window.removeEventListener(event, handleReach));
  }, [hasScrolled, userHasScrolled]);

  // Track sentinel visibility for bi-directional scroll fetching. The
  // observer only records visibility; the fetch effects below react to it.
  useEffect(() => {
    if (!hasScrolled) return;

    const observer = new IntersectionObserver(
      entries => {
        entries.forEach(entry => {
          if (entry.target === topSentinelRef.current) {
            if (!entry.isIntersecting) topFetchedThisVisitRef.current = false;
            setTopInView(entry.isIntersecting);
          } else if (entry.target === bottomSentinelRef.current) {
            if (!entry.isIntersecting) {
              bottomFetchedThisVisitRef.current = false;
            }
            setBottomInView(entry.isIntersecting);
          }
        });
      },
      { rootMargin: '200px' }
    );

    const topTarget = topSentinelRef.current;
    const bottomTarget = bottomSentinelRef.current;

    if (topTarget) observer.observe(topTarget);
    if (bottomTarget) observer.observe(bottomTarget);

    return () => observer.disconnect();
  }, [hasScrolled]);

  // Fetch when a sentinel is in view. IntersectionObserver only fires on
  // intersection *changes*, so a sentinel that entered the viewport during an
  // in-flight fetch would otherwise never trigger its own fetch — pagination
  // would stall until the user scrolled away and back. Re-evaluating whenever
  // the loading flags settle closes that gap, bounded to one fetch per
  // sentinel visit (see topFetchedThisVisitRef).
  //
  // All three flags gate both directions. Infinite queries run one fetch at a
  // time and `fetchNextPage`/`fetchPreviousPage` default to
  // `cancelRefetch: true`, so paginating mid-fetch cancels whatever is running.
  // Cancelling a *refetch* is the damaging case: React Query reverts to the
  // pages it held before the refetch, appends the new one and marks the result
  // fresh — so a post-mutation refresh is silently thrown away and the list
  // keeps rendering pre-mutation rows for the whole staleTime (#1203).
  // Expanding into the past additionally waits for the user to scroll. Older
  // days are inserted *above* everything on screen, and the page is routinely
  // at the end of its scroll range (its height comes from the filters sidebar,
  // not the list), so the anchoring above cannot always absorb the insertion.
  // Fetching unprompted — merely because a short list leaves the top sentinel
  // inside its 200px margin on arrival — therefore drops a week of empty days
  // on top of whatever the reader is looking at, moving controls out from under
  // the pointer mid-click. An empty list is the exception: there is no reading
  // position to protect, and expanding is how the user finds their entries.
  const mayExpandIntoThePast = userHasScrolled || journals.length === 0;

  // Both directions are decided here, in one effect, because a list too short
  // to fill the viewport leaves both sentinels on screen at once. Two separate
  // effects would each call in the same commit, before either loading flag
  // updates, and the second call cancels the first — while the cancelled
  // direction has already spent its per-visit token. On a list that short the
  // sentinel never leaves the viewport to reset it, so the past a reader
  // reached for would never load at all (#1398). One request per commit, and
  // the past wins the tie: the reader asked for it, while forward paging is
  // eager and is still waiting on the next commit.
  useEffect(() => {
    if (isLoadingPrevious || isLoadingNext || isRefetching) return;

    if (
      topInView &&
      mayExpandIntoThePast &&
      !topFetchedThisVisitRef.current &&
      hasPreviousPage &&
      fetchPreviousPage
    ) {
      topFetchedThisVisitRef.current = true;
      fetchPreviousPage();
      return;
    }

    if (
      bottomInView &&
      !bottomFetchedThisVisitRef.current &&
      hasNextPage &&
      fetchNextPage
    ) {
      bottomFetchedThisVisitRef.current = true;
      fetchNextPage();
    }
  }, [
    topInView,
    bottomInView,
    hasPreviousPage,
    hasNextPage,
    isLoadingPrevious,
    isLoadingNext,
    isRefetching,
    mayExpandIntoThePast,
    fetchPreviousPage,
    fetchNextPage,
  ]);

  // Derive date bounds
  let effectiveStartDate = dateBounds?.start;
  let effectiveEndDate = dateBounds?.end;

  if (!effectiveStartDate || !effectiveEndDate) {
    if (journals.length > 0) {
      const dates = journals
        .map(j => {
          try {
            return parseISO(j.event_date_range.start).getTime();
          } catch {
            return 0;
          }
        })
        .filter(n => !Number.isNaN(n) && n > 0);
      if (dates.length > 0) {
        effectiveStartDate = format(new Date(Math.min(...dates)), 'yyyy-MM-dd');
        effectiveEndDate = format(new Date(Math.max(...dates)), 'yyyy-MM-dd');
      } else {
        effectiveStartDate = '1970-01-01';
        effectiveEndDate = '1970-01-01';
      }
    } else {
      effectiveStartDate = '1970-01-01';
      effectiveEndDate = '1970-01-01';
    }
  }

  const dayGroups = groupJournalsByDay({
    journals,
    startDate: effectiveStartDate,
    endDate: effectiveEndDate,
    collapseEmpty: collapseEmptyDays,
  });

  // Deliberately blind to the paging flags. The list only mounts once its
  // first chunk has loaded, and an empty list pages eagerly in both directions
  // straight away — hiding the empty state for each fetch and showing it again
  // when the fetch settles moves the bottom sentinel by the card's height,
  // which the prepend compensation above turns into a page scroll that pulls
  // the toolbar out from under the pointer. The sentinel spinners already say
  // that more is loading.
  const isTotallyEmpty = journals.length === 0;

  return (
    <div
      ref={listRef}
      className={`space-y-6 ${className}`}
      data-testid={
        hasScrolled ? 'journals-list-ready' : 'journals-list-loading'
      }
    >
      {/* Top Sentinel (Past) */}
      <div
        ref={topSentinelRef}
        className='flex h-4 w-full items-center justify-center'
        data-testid='journal-top-sentinel'
      >
        {isLoadingPrevious && (
          <Loader2 className='text-muted-foreground h-6 w-6 animate-spin' />
        )}
      </div>

      {isTotallyEmpty && (
        <div className='py-8'>
          {emptyState || (
            <div className='text-muted-foreground text-center'>
              No journals match the selected filters.
            </div>
          )}
        </div>
      )}

      {dayGroups.map(group => {
        if (group.type === 'collapsed-empty') {
          if (expandedEmptyGroups.has(group.startDate)) {
            const emptyDays = eachDayOfInterval({
              start: parseISO(group.startDate),
              end: parseISO(group.endDate),
            });

            return (
              <div key={`expanded-${group.startDate}`} className='space-y-6'>
                {emptyDays.map(day => {
                  const dStr = format(day, 'yyyy-MM-dd');
                  const displayD = format(day, 'EEEE, MMMM do, yyyy');
                  return (
                    <div
                      key={dStr}
                      className='space-y-3'
                      data-testid={`journal-day-group-${dStr}`}
                    >
                      <h3 className='bg-background/95 supports-[backdrop-filter]:bg-background/60 sticky top-0 z-10 border-b py-2 text-lg font-semibold backdrop-blur'>
                        {displayD}
                      </h3>
                      <div className='text-muted-foreground border-l-2 border-transparent py-2 pl-4 text-sm italic'>
                        No journals for {displayD}
                      </div>
                    </div>
                  );
                })}
              </div>
            );
          }

          const displayStartDate = format(parseISO(group.startDate), 'MMM do');
          const displayEndDate = format(
            parseISO(group.endDate),
            'MMM do, yyyy'
          );
          return (
            <div
              key={`collapsed-${group.startDate}`}
              className='flex flex-col items-center justify-between gap-4 py-8 opacity-70 transition-opacity hover:opacity-100 sm:flex-row'
              data-testid={`journal-collapsed-group-${group.startDate}`}
            >
              <div className='text-muted-foreground flex w-full items-center gap-4 text-sm italic sm:w-auto'>
                <div className='bg-border h-px w-8 flex-grow sm:flex-grow-0' />
                <span className='whitespace-nowrap'>
                  {displayStartDate} - {displayEndDate} ({group.daysCount} empty
                  days)
                </span>
                <div className='bg-border h-px w-8 flex-grow sm:flex-grow-0' />
              </div>
              <div className='flex w-full justify-center gap-2 sm:w-auto'>
                <Button
                  variant='outline'
                  size='sm'
                  onClick={() => {
                    const newSet = new Set(expandedEmptyGroups);
                    newSet.add(group.startDate);
                    setExpandedEmptyGroups(newSet);
                  }}
                >
                  Expand
                </Button>
                {onJumpToDate && (
                  <Button
                    variant='outline'
                    size='sm'
                    onClick={() => onJumpToDate(group.startDate)}
                  >
                    Jump to date
                  </Button>
                )}
                <Button variant='outline' size='sm' asChild>
                  <Link href={`/journals/new?date=${group.startDate}`}>
                    Add Journal
                  </Link>
                </Button>
              </div>
            </div>
          );
        }

        const displayDate = format(parseISO(group.date), 'EEEE, MMMM do, yyyy');

        return (
          <div
            key={group.date}
            className='space-y-3'
            data-scroll-anchor={group.isEmpty ? undefined : ''}
            data-testid={`journal-day-group-${group.date}`}
          >
            <div className='bg-background/95 supports-[backdrop-filter]:bg-background/60 sticky top-0 z-10 flex items-baseline gap-2 border-b py-2 backdrop-blur'>
              <h3 className='min-w-0 flex-1 truncate text-base font-semibold md:text-lg'>
                {displayDate}
              </h3>
              {!group.isEmpty && (
                <span className='text-muted-foreground shrink-0 text-sm'>
                  {entryCount(group.journals.length)}
                </span>
              )}
            </div>

            {!group.isEmpty && group.journals.length >= 2 && (
              <DailySummaryView date={group.date} />
            )}

            {group.isEmpty ? (
              <div className='text-muted-foreground border-l-2 border-transparent py-2 pl-4 text-sm italic'>
                No entries
              </div>
            ) : (
              <div className='divide-border md:border-border/40 max-md:divide-y md:space-y-3 md:border-l-2 md:pl-4'>
                {group.journals.map(journal => (
                  <JournalListItem
                    key={journal.id}
                    journal={journal}
                    focusDate={focusDate}
                    className='w-full'
                    headingDay={{
                      date: group.date,
                      timeZone: getBrowserTimezone(),
                    }}
                  />
                ))}
              </div>
            )}
          </div>
        );
      })}

      {/* Bottom Sentinel (Future) */}
      <div
        ref={bottomSentinelRef}
        className='flex h-4 w-full items-center justify-center'
        data-testid='journal-bottom-sentinel'
      >
        {isLoadingNext && (
          <Loader2 className='text-muted-foreground h-6 w-6 animate-spin' />
        )}
      </div>
    </div>
  );
}
