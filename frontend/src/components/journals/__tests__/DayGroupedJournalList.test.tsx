import { act, render, screen, within } from '@testing-library/react';
import { DayGroupedJournalList } from '../DayGroupedJournalList';
import { DisplayJournal } from '@/hooks/useDisplayJournals';
import { JournalType } from '@/types/journals';
import { zonedDateTime } from '@/lib/date-utils';

// Mock the DailySummaryView component
jest.mock('@/components/journals/DailySummaryView', () => ({
  DailySummaryView: ({ date }: { date: string }) => (
    <div data-testid={`mock-daily-summary-${date}`}>
      Daily Summary for {date}
    </div>
  ),
}));

// Mock intersection observer
const mockIntersectionObserver = jest.fn();
mockIntersectionObserver.mockReturnValue({
  observe: () => null,
  unobserve: () => null,
  disconnect: () => null,
});
window.IntersectionObserver = mockIntersectionObserver;

// Helper to create mock journals
const createMockJournal = (id: string, date: string): DisplayJournal =>
  ({
    id,
    title: `Journal ${id}`,
    content: 'Test content',
    event_date_range: { start: date, end: date },
    types: [JournalType.NOTE],
    contacts: [],
    tags: [],
  }) as DisplayJournal;

describe('DayGroupedJournalList', () => {
  beforeEach(() => {
    // Mock scrollIntoView
    window.HTMLElement.prototype.scrollIntoView = jest.fn();
  });

  it('renders DailySummaryView when a day has 2 or more journals', () => {
    const journals = [
      createMockJournal('1', '2026-04-29T10:00:00Z'),
      createMockJournal('2', '2026-04-29T11:00:00Z'),
    ];

    render(
      <DayGroupedJournalList journals={journals} collapseEmptyDays={false} />
    );

    // The group date will be '2026-04-29'
    expect(
      screen.getByTestId('mock-daily-summary-2026-04-29')
    ).toBeInTheDocument();
  });

  it('does not render DailySummaryView when a day has less than 2 journals', () => {
    const journals = [createMockJournal('1', '2026-04-29T10:00:00Z')];

    render(
      <DayGroupedJournalList journals={journals} collapseEmptyDays={false} />
    );

    expect(
      screen.queryByTestId('mock-daily-summary-2026-04-29')
    ).not.toBeInTheDocument();
  });

  it('renders multiple DailySummaryViews for multiple populated days', () => {
    const journals = [
      createMockJournal('1', '2026-04-28T10:00:00Z'),
      createMockJournal('2', '2026-04-28T11:00:00Z'),
      createMockJournal('3', '2026-04-29T10:00:00Z'),
      createMockJournal('4', '2026-04-29T11:00:00Z'),
      createMockJournal('5', '2026-04-30T10:00:00Z'), // Only 1 on this day
    ];

    render(
      <DayGroupedJournalList journals={journals} collapseEmptyDays={false} />
    );

    expect(
      screen.getByTestId('mock-daily-summary-2026-04-28')
    ).toBeInTheDocument();
    expect(
      screen.getByTestId('mock-daily-summary-2026-04-29')
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId('mock-daily-summary-2026-04-30')
    ).not.toBeInTheDocument();
  });

  it('counts each day’s entries beside its heading', () => {
    render(
      <DayGroupedJournalList
        journals={[
          createMockJournal('1', '2026-04-29T10:00:00Z'),
          createMockJournal('2', '2026-04-29T11:00:00Z'),
          createMockJournal('3', '2026-04-30T10:00:00Z'),
        ]}
        collapseEmptyDays={false}
      />
    );

    const busyDay = screen.getByTestId('journal-day-group-2026-04-29');
    expect(within(busyDay).getByText('2 entries')).toBeInTheDocument();
    expect(
      within(busyDay).getByRole('heading', {
        name: 'Wednesday, April 29th, 2026',
      })
    ).toBeInTheDocument();
    const quietDay = screen.getByTestId('journal-day-group-2026-04-30');
    expect(within(quietDay).getByText('1 entry')).toBeInTheDocument();
  });

  it('keeps a multi-day event’s range, which its day heading cannot give', () => {
    const trip = {
      ...createMockJournal('1', '2026-04-29T00:00:00'),
      event_date_range: {
        start: '2026-04-29T00:00:00',
        end: '2026-05-01T00:00:00',
      },
      types: [JournalType.EVENT],
      type_data: {
        event: {
          calendar_id: 'c1',
          is_all_day: true,
          sync_invitees: false,
          private_description: false,
        },
      },
    } as DisplayJournal;

    render(
      <DayGroupedJournalList journals={[trip]} collapseEmptyDays={false} />
    );

    expect(screen.getByText('29 Apr 2026 - 1 May 2026')).not.toHaveClass(
      'hidden'
    );
    expect(screen.queryByText('All day')).not.toBeInTheDocument();
  });

  it('gives a timed event its times in the zone its day heading is read in', () => {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const meeting = {
      ...createMockJournal('1', '2026-04-29T00:00:00'),
      event_date_range: {
        start: zonedDateTime('2026-04-29', '00:00', zone).toISOString(),
        end: zonedDateTime('2026-04-29', '00:00', zone).toISOString(),
      },
      types: [JournalType.EVENT],
      calendar: { id: 'c1', name: 'Main' },
      type_data: {
        event: {
          calendar_id: 'c1',
          is_all_day: false,
          sync_invitees: false,
          private_description: false,
          start_time: '18:00:00',
          end_time: '19:00:00',
          timezone: zone,
        },
      },
    } as DisplayJournal;

    render(
      <DayGroupedJournalList journals={[meeting]} collapseEmptyDays={false} />
    );

    expect(
      within(screen.getByTestId('journal-day-group-2026-04-29')).getByText(
        '18:00 – 19:00 · Main'
      )
    ).toBeInTheDocument();
  });

  describe('sentinel-driven fetching', () => {
    // Captures the observer callback so tests can simulate sentinels
    // entering/leaving the viewport.
    let observerCallback: IntersectionObserverCallback;

    beforeEach(() => {
      window.IntersectionObserver = jest.fn(
        (callback: IntersectionObserverCallback) => {
          observerCallback = callback;
          return {
            observe: jest.fn(),
            unobserve: jest.fn(),
            disconnect: jest.fn(),
          };
        }
      ) as unknown as typeof IntersectionObserver;
    });

    const journals = [createMockJournal('1', '2026-04-29T10:00:00Z')];

    function intersect(testId: string, isIntersecting: boolean) {
      const target = screen.getByTestId(testId);
      act(() => {
        observerCallback(
          [{ target, isIntersecting } as unknown as IntersectionObserverEntry],
          {} as IntersectionObserver
        );
      });
    }

    /** The user reaching for older entries — what unlocks backward paging. */
    function scrollThePage() {
      act(() => {
        window.dispatchEvent(new Event('scroll'));
      });
    }

    /** Both sentinels reported in one observer callback — a single commit. */
    function intersectBothSentinels() {
      act(() => {
        observerCallback(
          [
            {
              target: screen.getByTestId('journal-top-sentinel'),
              isIntersecting: true,
            },
            {
              target: screen.getByTestId('journal-bottom-sentinel'),
              isIntersecting: true,
            },
          ] as unknown as IntersectionObserverEntry[],
          {} as IntersectionObserver
        );
      });
    }

    /** The same reach, expressed as a gesture rather than a movement. */
    function gesture(type: 'wheel' | 'touchmove') {
      act(() => {
        window.dispatchEvent(new Event(type));
      });
    }

    it('fetches the previous page when the top sentinel intersects while idle', () => {
      const fetchPreviousPage = jest.fn();
      render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);

      expect(fetchPreviousPage).toHaveBeenCalled();
    });

    it('does not expand into the past until the user scrolls', () => {
      // Older days are inserted above everything on screen. A short list leaves
      // the top sentinel inside the observer's 200px margin on arrival, so
      // without this gate the list would drop a week of empty days on top of
      // whatever the reader is already looking at — moving controls out from
      // under the pointer mid-click.
      const fetchPreviousPage = jest.fn();
      render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      intersect('journal-top-sentinel', true);
      expect(fetchPreviousPage).not.toHaveBeenCalled();

      scrollThePage();

      expect(fetchPreviousPage).toHaveBeenCalled();
    });

    it.each(['wheel', 'touchmove'] as const)(
      'expands into the past on a %s gesture, with no scroll to be had',
      gestureType => {
        // A sparse history that fits on one screen leaves the page with
        // nowhere to scroll, so no scroll event can ever fire — the reader
        // spinning the wheel or dragging the screen at the top of the list is
        // the only way they can ask for older entries, and it means exactly
        // what a scroll would.
        const fetchPreviousPage = jest.fn();
        render(
          <DayGroupedJournalList
            journals={journals}
            collapseEmptyDays={false}
            hasPreviousPage
            fetchPreviousPage={fetchPreviousPage}
          />
        );

        intersect('journal-top-sentinel', true);
        expect(fetchPreviousPage).not.toHaveBeenCalled();

        gesture(gestureType);

        expect(fetchPreviousPage).toHaveBeenCalled();
      }
    );

    it('asks for the past before the future when both sentinels are in view', () => {
      // A list too short to fill the viewport leaves both sentinels on screen,
      // and both requests would go out in the same commit — before either
      // loading flag updates. Infinite queries run one fetch at a time and
      // pagination defaults to `cancelRefetch: true`, so the second call
      // cancels the first while its per-visit token is already spent: on a
      // list this short the sentinel never leaves the viewport to reset it, and
      // the past the reader asked for would never load (#1398). One request per
      // commit, and the reader's beats the eager one.
      const fetchPreviousPage = jest.fn();
      const fetchNextPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          hasNextPage
          fetchPreviousPage={fetchPreviousPage}
          fetchNextPage={fetchNextPage}
        />
      );

      scrollThePage();
      intersectBothSentinels();

      expect(fetchPreviousPage).toHaveBeenCalledTimes(1);
      expect(fetchNextPage).not.toHaveBeenCalled();

      // The future is deferred, not dropped: it goes out once the past lands.
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          hasNextPage
          fetchPreviousPage={fetchPreviousPage}
          fetchNextPage={fetchNextPage}
          isLoadingPrevious
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          hasNextPage
          fetchPreviousPage={fetchPreviousPage}
          fetchNextPage={fetchNextPage}
        />
      );

      expect(fetchNextPage).toHaveBeenCalledTimes(1);
      expect(fetchPreviousPage).toHaveBeenCalledTimes(1);
    });

    it('expands into the past without a scroll when the list is empty', () => {
      // Nothing is rendered yet, so there is no reading position to protect —
      // and expanding is how the user finds their entries.
      const fetchPreviousPage = jest.fn();
      render(
        <DayGroupedJournalList
          journals={[]}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      intersect('journal-top-sentinel', true);

      expect(fetchPreviousPage).toHaveBeenCalled();
    });

    it('still expands into the future without a scroll', () => {
      // Appending happens below the fold and disturbs nothing on screen, so
      // forward paging stays eager.
      const fetchNextPage = jest.fn();
      render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasNextPage
          fetchNextPage={fetchNextPage}
        />
      );

      intersect('journal-bottom-sentinel', true);

      expect(fetchNextPage).toHaveBeenCalled();
    });

    it('fetches the next page when the bottom sentinel intersects while idle', () => {
      const fetchNextPage = jest.fn();
      render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasNextPage
          fetchNextPage={fetchNextPage}
        />
      );

      intersect('journal-bottom-sentinel', true);

      expect(fetchNextPage).toHaveBeenCalled();
    });

    it('does not fetch while a fetch is already in flight', () => {
      const fetchPreviousPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
          isLoadingNext
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);

      expect(fetchPreviousPage).not.toHaveBeenCalled();
    });

    it('fetches once the in-flight fetch settles while the sentinel is still intersecting', () => {
      // Regression: the observer only fires on intersection *changes*, so a
      // sentinel that comes into view during a fetch must still trigger its
      // own fetch once loading settles — otherwise pagination stalls until
      // the user scrolls away and back.
      const fetchPreviousPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
          isLoadingNext
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);
      expect(fetchPreviousPage).not.toHaveBeenCalled();

      // The in-flight fetch settles; the sentinel never left the viewport.
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      expect(fetchPreviousPage).toHaveBeenCalled();
    });

    it('does not fetch while the list is being refetched', () => {
      // Regression (#1203): `fetchNextPage`/`fetchPreviousPage` default to
      // `cancelRefetch: true`, so paginating during a post-mutation refetch
      // cancels it — React Query reverts to the pre-mutation pages, appends the
      // new one, and marks the result fresh. A deleted tag's chip then survives
      // on the list for the whole staleTime. `isLoadingNext`/`isLoadingPrevious`
      // do not cover this: neither is set during a plain refetch.
      const fetchPreviousPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
          isRefetching
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);

      expect(fetchPreviousPage).not.toHaveBeenCalled();
    });

    it('fetches once the refetch settles while the sentinel is still intersecting', () => {
      const fetchNextPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasNextPage
          fetchNextPage={fetchNextPage}
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasNextPage
          fetchNextPage={fetchNextPage}
          isRefetching
        />
      );

      intersect('journal-bottom-sentinel', true);
      expect(fetchNextPage).not.toHaveBeenCalled();

      // Pausing must not cost the fetch: the refetch settles and the sentinel
      // is still in view, so pagination resumes rather than stalling.
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasNextPage
          fetchNextPage={fetchNextPage}
        />
      );

      expect(fetchNextPage).toHaveBeenCalled();
    });

    it('fetches only once per sentinel visit, not on every idle settle', () => {
      // Regression: on lists too short to push the sentinel out of view
      // (empty or heavily filtered lists), re-fetching every time loading
      // settles would loop forever — date-chunk pagination never runs out of
      // pages. One fetch per continuous intersection is the correct bound.
      const fetchPreviousPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);
      expect(fetchPreviousPage).toHaveBeenCalledTimes(1);

      // The fetch runs and settles while the sentinel never left the viewport.
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
          isLoadingPrevious
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      expect(fetchPreviousPage).toHaveBeenCalledTimes(1);
    });

    it('fetches again after the sentinel leaves and re-enters the viewport', () => {
      const fetchPreviousPage = jest.fn();
      render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);
      intersect('journal-top-sentinel', false);
      intersect('journal-top-sentinel', true);

      expect(fetchPreviousPage).toHaveBeenCalledTimes(2);
    });

    it('does not fetch after the sentinel leaves the viewport', () => {
      const fetchPreviousPage = jest.fn();
      const { rerender } = render(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
          isLoadingNext
        />
      );

      scrollThePage();
      intersect('journal-top-sentinel', true);
      intersect('journal-top-sentinel', false);

      rerender(
        <DayGroupedJournalList
          journals={journals}
          collapseEmptyDays={false}
          hasPreviousPage
          fetchPreviousPage={fetchPreviousPage}
        />
      );

      expect(fetchPreviousPage).not.toHaveBeenCalled();
    });
  });

  describe('scroll anchoring when older days are prepended', () => {
    // A previous-page fetch inserts older days *above* whatever the user is
    // looking at. Without compensation the whole list jumps down by the height
    // of the inserted content, moving buttons out from under the pointer
    // mid-click and losing the reader's place.
    const today = [createMockJournal('3', '2026-04-29T10:00:00Z')];
    const withOlderDays = [
      createMockJournal('1', '2026-04-20T10:00:00Z'),
      ...today,
    ];

    const originalScrollBy = window.scrollBy;
    let scrollBy: jest.Mock;

    beforeEach(() => {
      scrollBy = jest.fn();
      window.scrollBy = scrollBy as unknown as typeof window.scrollBy;
    });

    afterEach(() => {
      window.scrollBy = originalScrollBy;
    });

    /** Pin an element's viewport offset, as jsdom reports 0 for everything. */
    function setViewportTop(element: Element, top: number) {
      element.getBoundingClientRect = () =>
        ({ top, y: top, bottom: top, height: 0 }) as DOMRect;
    }

    /**
     * Put the point where older days are inserted above the visible area: the
     * reader is inside the list, so whatever they are looking at sits below the
     * insertion and must be held in place.
     */
    function hideInsertionPoint() {
      setViewportTop(screen.getByTestId('journal-top-sentinel'), -50);
    }

    /** The reader scrolls while the fetch is in flight. */
    function readerScrolls(anchor: Element, top: number) {
      setViewportTop(anchor, top);
      act(() => {
        window.dispatchEvent(new Event('scroll'));
      });
    }

    function anchorElement() {
      return screen.getByTestId('journal-day-group-2026-04-29');
    }

    it('restores the anchor element to its original viewport offset', () => {
      const { rerender } = render(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      hideInsertionPoint();
      const anchor = anchorElement();
      setViewportTop(anchor, 100);

      // The previous-page fetch starts: the anchor's offset is captured here.
      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          isLoadingPrevious
        />
      );

      // Older days land above the anchor, pushing it down 120px.
      setViewportTop(anchor, 220);
      rerender(
        <DayGroupedJournalList
          journals={withOlderDays}
          collapseEmptyDays={false}
        />
      );

      expect(scrollBy).toHaveBeenCalledWith(0, 120);
    });

    it('does not scroll when the prepend did not move the anchor', () => {
      // The browser's own scroll anchoring may already have compensated;
      // measuring a real element rather than a height delta keeps this
      // self-correcting instead of double-correcting. The insertion point is
      // pinned out of view so the skip is down to the measurement, not to the
      // visibility gate.
      const { rerender } = render(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      hideInsertionPoint();
      setViewportTop(anchorElement(), 100);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          isLoadingPrevious
        />
      );
      rerender(
        <DayGroupedJournalList
          journals={withOlderDays}
          collapseEmptyDays={false}
        />
      );

      expect(scrollBy).not.toHaveBeenCalled();
    });

    it('does not scroll when a next-page fetch appends newer days', () => {
      // Appending happens below the viewport: nothing the user is looking at
      // moves, so the scroll position must be left alone.
      const { rerender } = render(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      hideInsertionPoint();
      const anchor = anchorElement();
      setViewportTop(anchor, 100);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          isLoadingNext
        />
      );

      setViewportTop(anchor, 220);
      rerender(
        <DayGroupedJournalList
          journals={[...today, createMockJournal('9', '2026-05-08T10:00:00Z')]}
          collapseEmptyDays={false}
        />
      );

      expect(scrollBy).not.toHaveBeenCalled();
    });

    it('still compensates when the oldest empty days merge into a collapsed group', () => {
      // The anchor must survive the prepend. `groupJournalsByDay` merges
      // contiguous empty days into one collapsed group keyed by the run's start
      // date, so the oldest empty day is re-keyed and its element replaced —
      // anchoring on it would silently skip compensation exactly when a whole
      // week arrives. Anchoring on the oldest *populated* day avoids that:
      // populated days are never merged.
      const { rerender } = render(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          dateBounds={{ start: '2026-04-26', end: '2026-04-29' }}
        />
      );

      // Three empty days precede the populated one, each its own group.
      expect(
        screen.getByTestId('journal-day-group-2026-04-26')
      ).toBeInTheDocument();

      hideInsertionPoint();
      const anchor = anchorElement();
      setViewportTop(anchor, 100);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          dateBounds={{ start: '2026-04-26', end: '2026-04-29' }}
          isLoadingPrevious
        />
      );

      // The older chunk holds no journals, so its days join the existing empty
      // run: ten contiguous empty days now collapse into a single group and the
      // previously-oldest day group is gone from the DOM.
      setViewportTop(anchor, 220);
      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          dateBounds={{ start: '2026-04-19', end: '2026-04-29' }}
        />
      );

      expect(
        screen.queryByTestId('journal-day-group-2026-04-26')
      ).not.toBeInTheDocument();
      expect(
        screen.getByTestId('journal-collapsed-group-2026-04-19')
      ).toBeInTheDocument();
      expect(scrollBy).toHaveBeenCalledWith(0, 120);
    });

    it('falls back to the bottom sentinel when no day holds journals', () => {
      // Nothing to anchor on, but the sentinel is always last and so is always
      // below whatever the fetch prepends.
      const { rerender } = render(
        <DayGroupedJournalList journals={[]} collapseEmptyDays={false} />
      );

      hideInsertionPoint();
      const sentinel = screen.getByTestId('journal-bottom-sentinel');
      setViewportTop(sentinel, 100);

      rerender(
        <DayGroupedJournalList
          journals={[]}
          collapseEmptyDays={false}
          isLoadingPrevious
        />
      );

      setViewportTop(sentinel, 220);
      rerender(
        <DayGroupedJournalList journals={[]} collapseEmptyDays={false} />
      );

      expect(scrollBy).toHaveBeenCalledWith(0, 120);
    });
    it('leaves the page alone when the insertion point is in view', () => {
      // On a phone the filters panel sits above the list. A reader using it
      // can see the top of the list, so older days arriving there must not
      // scroll the panel — and an open Select's popup — out from under them.
      const { rerender } = render(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      setViewportTop(screen.getByTestId('journal-top-sentinel'), 300);
      const anchor = anchorElement();
      setViewportTop(anchor, 340);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          isLoadingPrevious
        />
      );

      setViewportTop(anchor, 460);
      rerender(
        <DayGroupedJournalList
          journals={withOlderDays}
          collapseEmptyDays={false}
        />
      );

      expect(scrollBy).not.toHaveBeenCalled();
    });

    it('treats an insertion point behind the sticky toolbar as out of view', () => {
      // The sentinel is observed with a 200px margin, so a reader scrolling up
      // through the list often has it hidden under the sticky toolbar while
      // they read the days just below it. Those days must still be held.
      const toolbar = document.createElement('div');
      setViewportTop(toolbar, 370);
      const obscuredTopRef = { current: toolbar };

      const { rerender } = render(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          obscuredTopRef={obscuredTopRef}
        />
      );

      setViewportTop(screen.getByTestId('journal-top-sentinel'), 200);
      const anchor = anchorElement();
      setViewportTop(anchor, 400);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          obscuredTopRef={obscuredTopRef}
          isLoadingPrevious
        />
      );

      setViewportTop(anchor, 520);
      rerender(
        <DayGroupedJournalList
          journals={withOlderDays}
          collapseEmptyDays={false}
          obscuredTopRef={obscuredTopRef}
        />
      );

      expect(scrollBy).toHaveBeenCalledWith(0, 120);
    });

    it('keeps a scroll the reader made while the fetch was in flight', () => {
      // Restoring the offset captured when the fetch started would undo the
      // reader's own scroll along with the prepend.
      const { rerender } = render(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      hideInsertionPoint();
      const anchor = anchorElement();
      setViewportTop(anchor, 100);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          isLoadingPrevious
        />
      );

      readerScrolls(anchor, 837);
      rerender(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      expect(scrollBy).not.toHaveBeenCalled();
    });

    it('compensates only the prepend when the reader also scrolled', () => {
      const { rerender } = render(
        <DayGroupedJournalList journals={today} collapseEmptyDays={false} />
      );

      hideInsertionPoint();
      const anchor = anchorElement();
      setViewportTop(anchor, 100);

      rerender(
        <DayGroupedJournalList
          journals={today}
          collapseEmptyDays={false}
          isLoadingPrevious
        />
      );

      readerScrolls(anchor, 837);
      setViewportTop(anchor, 957);
      rerender(
        <DayGroupedJournalList
          journals={withOlderDays}
          collapseEmptyDays={false}
        />
      );

      expect(scrollBy).toHaveBeenCalledWith(0, 120);
    });
  });

  describe('empty state', () => {
    // An empty list pages eagerly in both directions straight after it is
    // ready. Unmounting the empty state for each fetch and mounting it again
    // when the fetch settles moves the bottom sentinel by the card's height,
    // which the prepend compensation then turns into a page scroll — the
    // toolbar jumps out from under the pointer mid-click.
    it.each([
      ['previous', { isLoadingPrevious: true }],
      ['next', { isLoadingNext: true }],
    ])(
      'stays mounted while the %s page of an empty list loads',
      (_direction, loading) => {
        const emptyState = <div data-testid='empty-state'>Nothing here</div>;
        const { rerender } = render(
          <DayGroupedJournalList
            journals={[]}
            collapseEmptyDays={false}
            emptyState={emptyState}
          />
        );
        expect(screen.getByTestId('empty-state')).toBeInTheDocument();

        rerender(
          <DayGroupedJournalList
            journals={[]}
            collapseEmptyDays={false}
            emptyState={emptyState}
            {...loading}
          />
        );

        expect(screen.getByTestId('empty-state')).toBeInTheDocument();
      }
    );
  });
});
