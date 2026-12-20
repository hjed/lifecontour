/**
 * @jest-environment jsdom
 *
 * The home dashboard's page shell (ITER18-004 Phase 3).
 *
 * These tests render the page over the **real** query hook against a routed
 * `fetch` mock rather than a mocked `useHomeDashboard`, because two of the
 * things the shell promises are only true at that level: that the page reads
 * its date from the server's anchor, and that the whole page costs one request
 * however many sections mount.
 */

import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderWithProviders } from '@/test-utils';
import { QUERY_CLIENT_DEFAULT_OPTIONS } from '@/lib/query-client-options';
import { AuthProvider } from '@/lib/auth/AuthProvider';
import HomePage from '@/app/page';
import { TASKS_SECTION } from '@/components/dashboard/TasksCard';
import { ImportantDateTypeEnum } from '@/types/contacts';
import {
  DashboardSectionStatus,
  DashboardSummaryState,
} from '@/lib/api/home-dashboard';
import type {
  HomeDashboardAgendaEntry,
  HomeDashboardResponse,
  HomeDashboardTask,
  HomeDashboardTasks,
  HomeDashboardUpcomingDates,
} from '@/lib/api/home-dashboard';

// jest.setup.ts mocks @/lib/constants but omits the home-dashboard endpoint;
// use the real constants rather than re-declaring the whole mock.
jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

// Note: Next.js navigation is mocked globally in jest.setup.ts.

globalThis.fetch = jest.fn();
const mockFetch = fetch as jest.MockedFunction<typeof fetch>;

const DASHBOARD_URL = '/api/home-dashboard';

/** Two of today's event journals, in the order the server sends them. */
const STANDUP: HomeDashboardAgendaEntry = {
  journal_id: 2,
  title: 'Standup',
  is_all_day: false,
  starts_at: '2026-07-29T09:00:00+10:00',
  ends_at: '2026-07-29T09:15:00+10:00',
  start_time: '09:00:00',
  end_time: '09:15:00',
  timezone: 'Australia/Sydney',
  location: null,
  calendar_color: '#336699',
  is_cancelled: false,
  tags: [],
  participants: [],
};
const LUNCH: HomeDashboardAgendaEntry = {
  ...STANDUP,
  journal_id: 3,
  title: 'Lunch with Sam',
  starts_at: '2026-07-29T12:30:00+10:00',
  ends_at: '2026-07-29T13:30:00+10:00',
  start_time: '12:30:00',
  end_time: '13:30:00',
  location: 'The cafe',
};

/**
 * The anchor every test renders against.
 *
 * Deliberately a fixed day in the past, so a shell that derived its date from
 * the browser's clock instead of `meta.anchor.date` could not pass.
 */
const ANCHOR_DATE = '2026-07-29';
const TOMORROW_DATE = '2026-07-30';
const ANCHOR_DISPLAY = 'Wednesday, 29 July 2026';

/**
 * The seven-day window both evidence sections are read for.
 *
 * Spelled out rather than derived, like the anchor above — but `end_date` is
 * genuinely `ANCHOR_DATE` plus `days_ahead`, which the first version of these
 * mocks got wrong by a day in both sections. A window whose three fields
 * disagree is a payload the endpoint cannot produce, and a mock that sends one
 * can hide a card relying on bounds the server never sends. Shared, because
 * the API sends the two sections one window: they cover the same week.
 */
const EMPTY_WINDOW = {
  start_date: ANCHOR_DATE,
  end_date: '2026-08-05',
  days_ahead: 7,
};

/**
 * A ready upcoming-dates section holding nothing.
 *
 * These tests are about the page's frame, not its dates, so the section is
 * ready-and-empty rather than absent: that is a real answer, and it keeps the
 * dates card in the one state the frame assertions expect.
 */
const EMPTY_UPCOMING_DATES: HomeDashboardUpcomingDates = {
  window: EMPTY_WINDOW,
  total: 0,
  dates: [],
};

/**
 * Nothing due this week, in the shape the endpoint really sends.
 *
 * Since ITER18-004 Phase 13 the section carries a window and a total, so a
 * ready one holding `{}` is a broken contract rather than a quiet week, and
 * since Phase 14 the card reads it — a section that under-described itself
 * would now draw the wrong thing rather than nothing.
 */
const EMPTY_TASKS: HomeDashboardTasks = {
  window: EMPTY_WINDOW,
  total: 0,
  tasks: [],
};

function dashboardDocument(): HomeDashboardResponse {
  return {
    data: {
      type: 'home-dashboards',
      id: 'user-1',
      attributes: {
        summary: {
          status: DashboardSectionStatus.READY,
          data: {
            state: DashboardSummaryState.GENERATED,
            summary_text: 'A quiet Wednesday.',
            journal_count: 3,
            event_count: 2,
            contact_count: 4,
            mood_average: 7.5,
          },
        },
        agenda: {
          status: DashboardSectionStatus.READY,
          data: { entries: [], tomorrow: { date: TOMORROW_DATE, entries: [] } },
        },
        tasks: { status: DashboardSectionStatus.READY, data: EMPTY_TASKS },
        upcoming_dates: {
          status: DashboardSectionStatus.READY,
          data: EMPTY_UPCOMING_DATES,
        },
      },
    },
    meta: { anchor: { date: ANCHOR_DATE, timezone: 'Australia/Sydney' } },
  };
}

/** One of everything, so a traversal test has something to traverse. */
const A_CONTACT_DATE = {
  contact_id: 7,
  contact_name: 'Ada Lovelace',
  photo_url: null,
  date_type: ImportantDateTypeEnum.BIRTHDAY,
  custom_date_type_name: null,
  occurs_on: '2026-08-02',
  days_away: 4,
  years: 35,
  observed_for_leap_day: false,
};

const A_TASK: HomeDashboardTask = {
  task_id: 31,
  text: 'Send the deposit receipt',
  due_journal: { id: 44, title: 'Friday planning', date: '2026-08-01' },
  days_away: 3,
  contacts: [],
  flagged: false,
  icon: null,
  task_list: null,
  overdue: false,
  surfacing_journal: null,
};

function populatedDashboard(): HomeDashboardResponse {
  const document = dashboardDocument();
  document.data.attributes.agenda = {
    status: DashboardSectionStatus.READY,
    data: {
      entries: [STANDUP],
      tomorrow: { date: TOMORROW_DATE, entries: [] },
    },
  };
  document.data.attributes.tasks = {
    status: DashboardSectionStatus.READY,
    data: { ...EMPTY_TASKS, total: 1, tasks: [A_TASK] },
  };
  document.data.attributes.upcoming_dates = {
    status: DashboardSectionStatus.READY,
    data: { ...EMPTY_UPCOMING_DATES, total: 1, dates: [A_CONTACT_DATE] },
  };
  return document;
}

function respondWithPopulatedDashboard() {
  routeFetch(() =>
    Promise.resolve({
      ok: true,
      json: async () => populatedDashboard(),
    } as Response)
  );
}

const AUTHENTICATED_SESSION = {
  authenticated: true,
  user: {
    id: '1',
    email: 'test@example.com',
    name: 'Test User',
  },
};

/**
 * Route `fetch` by URL: the dashboard gets `dashboard`, everything else — the
 * `AuthProvider`'s session check — gets an authenticated user.
 */
function routeFetch(dashboard: () => Promise<Response>) {
  mockFetch.mockImplementation((input: RequestInfo | URL) => {
    if (String(input) === DASHBOARD_URL) {
      return dashboard();
    }
    return Promise.resolve({
      ok: true,
      json: async () => AUTHENTICATED_SESSION,
    } as Response);
  });
}

function respondWithDashboard() {
  routeFetch(() =>
    Promise.resolve({
      ok: true,
      json: async () => dashboardDocument(),
    } as Response)
  );
}

/**
 * Freeze the clock on the fixture's anchor day.
 *
 * For the request-counting tests only. Since ITER18-004 Phase 16 the page
 * schedules a refresh for the end of `meta.anchor.date`, and an anchor already
 * in the past is due **immediately** — which is right in life and is exactly
 * what a fixture deliberately dated in the past looks like. A test asking
 * "how many requests does mounting this page cost?" has to ask it on a day the
 * anchor is current, or it is counting the staleness of its own fixture.
 *
 * 13:00 in Sydney on the anchor day, so the boundary is eleven hours off and
 * no timer can fire inside a test.
 */
function freezeOnTheAnchorDay() {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(`${ANCHOR_DATE}T03:00:00Z`));
}

/** `userEvent` waits on timers, so it has to drive the frozen clock itself. */
function userOnTheAnchorDay() {
  freezeOnTheAnchorDay();
  return userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
}

/** Render the page and wait for the shell to be on screen. */
async function renderHomePage() {
  renderWithProviders(<HomePage />);
  return screen.findByTestId('home-dashboard-ready');
}

/**
 * The three evidence sections, in the order the DOM holds them.
 *
 * Scoped to the grid rather than the page: the summary card is a labelled
 * region of its own (**W5**), and in a real browser the app chrome contributes
 * another (the toast area), so an unscoped role query counts more than three.
 */
function sectionNames(): string[] {
  return within(screen.getByTestId('dashboard-sections'))
    .getAllByRole('region')
    .map(
      section => section.getAttribute('aria-label') ?? headingTextOf(section)
    )
    .filter((name): name is string => Boolean(name));
}

function headingTextOf(section: HTMLElement): string | null {
  const labelledBy = section.getAttribute('aria-labelledby');
  if (!labelledBy) {
    return null;
  }
  return document.getElementById(labelledBy)?.textContent ?? null;
}

describe('HomePage — the dashboard shell', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockFetch.mockReset();
    respondWithDashboard();
  });

  // Several tests below freeze the clock; leaking fake timers into the next
  // test is how a suite starts failing somewhere it never touched.
  afterEach(() => {
    jest.useRealTimers();
  });

  describe('Page header (W2)', () => {
    it('is headed "Today"', async () => {
      await renderHomePage();

      const heading = screen.getByRole('heading', { level: 1 });
      expect(heading).toHaveTextContent('Today');
    });

    it("shows the server's anchor day in full, not the browser's today", async () => {
      await renderHomePage();

      expect(
        await screen.findByText(new RegExp(ANCHOR_DISPLAY))
      ).toBeInTheDocument();
    });

    it('carries the framing line that says what the page is for', async () => {
      await renderHomePage();

      expect(
        await screen.findByText(
          /your day, what is coming up, and what you said you would do/i
        )
      ).toBeInTheDocument();
    });

    it('has exactly one level-1 heading', async () => {
      await renderHomePage();

      expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    });
  });

  describe('Section grid (W3, W4)', () => {
    it('renders the three evidence sections in wireframe order', async () => {
      await renderHomePage();

      expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
    });

    it('labels each section with a visually hidden heading', async () => {
      await renderHomePage();

      for (const name of ['Agenda', 'Tasks', 'Upcoming dates']) {
        const heading = screen.getByRole('heading', { level: 2, name });
        expect(heading).toHaveClass('sr-only');
      }
    });

    it('gives each section a labelled list container', async () => {
      await renderHomePage();

      for (const name of [
        "Today's agenda",
        TASKS_SECTION.listLabel,
        'Upcoming contact dates',
      ]) {
        expect(screen.getByRole('list', { name })).toBeInTheDocument();
      }
    });

    it('stacks to one column below lg and sizes its columns independently', async () => {
      const ready = await renderHomePage();

      const grid = ready.querySelector('[data-testid="dashboard-sections"]');
      expect(grid).toHaveClass(
        'grid',
        'grid-cols-1',
        'lg:grid-cols-3',
        'items-start'
      );
    });

    it('adds no container of its own inside the layout chrome (W1)', async () => {
      // The root layout already supplies `.container.mx-auto.px-4.py-6`; a
      // second container nested inside it is the likeliest source of the
      // horizontal overflow W3 forbids.
      const ready = await renderHomePage();

      expect(ready.querySelector('.container')).toBeNull();
      expect(ready).not.toHaveClass('container');
    });
  });

  describe('The retired placeholder', () => {
    it.each([
      'Calendar',
      'Photos',
      'AI Integration',
      'System Status',
      'Personal Management System',
      'Your personal CRM and journal with AI integration',
      'Monitor system health and integration status.',
      'MCP protocol support for AI assistants to access and manage your data.',
    ])('no longer renders the placeholder text %s', async text => {
      await renderHomePage();

      expect(screen.queryByText(text)).not.toBeInTheDocument();
    });
  });

  describe('One round trip', () => {
    /**
     * The page is about now, so a visit reads it: with the app's own five-minute
     * stale time, client-side navigation back would otherwise render the cached
     * payload and read nothing, and the summary card could not tell this visit's
     * read from the last one's (Augment review on PR #1470).
     */
    it('reads the dashboard again when it mounts over a fresh cache', async () => {
      freezeOnTheAnchorDay();
      const client = new QueryClient({
        defaultOptions: QUERY_CLIENT_DEFAULT_OPTIONS,
      });
      const wrapper = ({ children }: { children: React.ReactNode }) => (
        <QueryClientProvider client={client}>
          <AuthProvider>{children}</AuthProvider>
        </QueryClientProvider>
      );
      const dashboardCalls = () =>
        mockFetch.mock.calls.filter(
          ([input]) => String(input) === DASHBOARD_URL
        ).length;

      const first = renderWithProviders(<HomePage />, { wrapper });
      await screen.findByTestId('home-dashboard-ready');
      await waitFor(() => expect(dashboardCalls()).toBe(1));
      first.unmount();

      renderWithProviders(<HomePage />, { wrapper });
      await screen.findByTestId('home-dashboard-ready');

      await waitFor(() => expect(dashboardCalls()).toBe(2));
    });

    it('fetches the dashboard once for the whole page', async () => {
      freezeOnTheAnchorDay();
      await renderHomePage();

      await waitFor(() =>
        expect(screen.getByText(new RegExp(ANCHOR_DISPLAY))).toBeInTheDocument()
      );

      const dashboardCalls = mockFetch.mock.calls.filter(
        ([input]) => String(input) === DASHBOARD_URL
      );
      expect(dashboardCalls).toHaveLength(1);
    });
  });

  describe('Shell resilience', () => {
    it('renders its header and all three sections while the dashboard is still loading', async () => {
      routeFetch(() => new Promise<Response>(() => {}));

      await renderHomePage();

      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
        'Today'
      );
      expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
    });

    it('renders the sections when the dashboard request fails', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: false,
          json: async () => ({ errors: [{ detail: 'Session expired' }] }),
        } as Response)
      );

      await renderHomePage();

      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
        'Today'
      );
      expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
    });

    /**
     * ITER18-004 Phase 16. A request in flight has answered nothing about any
     * section, so all four say so at once — and none of them says the week is
     * clear, which is the claim that would be false.
     */
    it('gives every section its own skeleton while the request is in flight', async () => {
      routeFetch(() => new Promise<Response>(() => {}));

      await renderHomePage();

      for (const testId of [
        'dashboard-summary-loading',
        'agenda-loading',
        'tasks-loading',
        'upcoming-dates-loading',
      ]) {
        expect(screen.getByTestId(testId)).toHaveAttribute('aria-busy', 'true');
      }
      expect(
        screen.queryByText('Nothing scheduled today.')
      ).not.toBeInTheDocument();
      expect(
        screen.queryByText(TASKS_SECTION.emptyMessage)
      ).not.toBeInTheDocument();
    });

    /**
     * A failed request carries no envelope at all, so there is no section to
     * have reported itself — every one of them reads as unavailable, and each
     * says which one it is rather than the page showing a single banner.
     */
    it('gives every section its own unavailable line when the request fails', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: false,
          json: async () => ({ errors: [{ detail: 'Session expired' }] }),
        } as Response)
      );

      await renderHomePage();

      expect(
        await screen.findByTestId('dashboard-summary-unavailable')
      ).toBeVisible();
      expect(screen.getByTestId('agenda-unavailable')).toBeVisible();
      expect(screen.getByTestId('tasks-unavailable')).toBeVisible();
      expect(screen.getByTestId('upcoming-dates-unavailable')).toBeVisible();
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });

  /**
   * ITER18-004 Phase 16, inherited from Phase 3. When the boundary falls is
   * `msUntilNextAnchorDay`'s and the scheduling is `useAnchorDayRefresh`'s,
   * both pinned in their own suites; what belongs here is that the **page**
   * calls it, with the anchor the payload actually carried. Nothing else on
   * the page would notice if it did not — until the morning after.
   */
  describe('The anchor day ending', () => {
    /** Midnight in Sydney at the end of the fixture's anchor day. */
    const BOUNDARY = new Date('2026-07-29T14:00:00Z');

    beforeEach(() => {
      jest.useFakeTimers();
      jest.setSystemTime(new Date('2026-07-29T03:00:00Z'));
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it('re-reads the dashboard when the day it is anchored on ends', async () => {
      respondWithDashboard();

      await renderHomePage();
      await screen.findByTestId('dashboard-summary-text');
      expect(
        mockFetch.mock.calls.filter(
          ([input]) => String(input) === DASHBOARD_URL
        )
      ).toHaveLength(1);

      // Measured against the clock rather than assumed: `waitFor` advances
      // fake timers itself while it polls.
      await act(async () => {
        jest.advanceTimersByTime(BOUNDARY.getTime() - Date.now());
      });

      await waitFor(() =>
        expect(
          mockFetch.mock.calls.filter(
            ([input]) => String(input) === DASHBOARD_URL
          )
        ).toHaveLength(2)
      );
    });

    it('leaves it alone until then', async () => {
      respondWithDashboard();

      await renderHomePage();
      await screen.findByTestId('dashboard-summary-text');

      await act(async () => {
        jest.advanceTimersByTime(BOUNDARY.getTime() - 1000 - Date.now());
      });

      expect(
        mockFetch.mock.calls.filter(
          ([input]) => String(input) === DASHBOARD_URL
        )
      ).toHaveLength(1);
    });
  });

  describe('The summary card (W5)', () => {
    it('sits between the page header and the section grid', async () => {
      const ready = await renderHomePage();

      const card = await screen.findByTestId('dashboard-summary-card');
      const grid = screen.getByTestId('dashboard-sections');
      const header = screen.getByRole('heading', { level: 1 });

      // `compareDocumentPosition` reads DOM order, which is the order a
      // screen reader and a stacked mobile layout both follow.
      expect(
        header.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      expect(
        card.compareDocumentPosition(grid) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      expect(ready).toContainElement(card);
    });

    it("renders today's summary from the payload the page already fetched", async () => {
      await renderHomePage();

      expect(
        await screen.findByTestId('dashboard-summary-text')
      ).toHaveTextContent('A quiet Wednesday.');
    });

    it('still costs one dashboard request with the card mounted', async () => {
      freezeOnTheAnchorDay();
      await renderHomePage();

      await screen.findByTestId('dashboard-summary-text');

      const dashboardCalls = mockFetch.mock.calls.filter(
        ([input]) => String(input) === DASHBOARD_URL
      );
      expect(dashboardCalls).toHaveLength(1);
    });

    it('leaves the three evidence sections rendering when the summary is unavailable', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.summary = {
              status: DashboardSectionStatus.UNAVAILABLE,
              data: null,
            };
            return document;
          },
        } as Response)
      );

      await renderHomePage();

      expect(
        await screen.findByTestId('dashboard-summary-unavailable')
      ).toBeInTheDocument();
      expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
    });
  });

  /**
   * The specification asks for independence in **both** directions: a failed
   * summary must not prevent the agenda from displaying, *and vice versa*.
   * Until the agenda card read the payload, the second direction was not
   * falsifiable — an unavailable `agenda` envelope could not affect anything
   * the page rendered. Now it can, so both directions are asserted with data
   * on the surviving side, which is what makes each a real claim.
   */
  describe('Sections render independently', () => {
    it('renders the agenda entries when the summary is unavailable', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.summary = {
              status: DashboardSectionStatus.UNAVAILABLE,
              data: null,
            };
            document.data.attributes.agenda = {
              status: DashboardSectionStatus.READY,
              data: {
                entries: [STANDUP, LUNCH],
                tomorrow: { date: TOMORROW_DATE, entries: [] },
              },
            };
            return document;
          },
        } as Response)
      );

      await renderHomePage();

      expect(
        await screen.findByTestId('dashboard-summary-unavailable')
      ).toBeInTheDocument();
      const agenda = screen.getByRole('list', { name: "Today's agenda" });
      expect(
        within(agenda)
          .getAllByRole('listitem')
          .map(row => within(row).getByRole('link').textContent)
      ).toEqual(['Standup', 'Lunch with Sam']);
    });

    it('renders the summary when the agenda is unavailable', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.agenda = {
              status: DashboardSectionStatus.UNAVAILABLE,
              data: null,
            };
            return document;
          },
        } as Response)
      );

      await renderHomePage();

      expect(
        await screen.findByTestId('dashboard-summary-text')
      ).toHaveTextContent('A quiet Wednesday.');
      expect(await screen.findByTestId('agenda-unavailable')).toBeVisible();
      expect(
        screen.queryByText('Nothing scheduled today.')
      ).not.toBeInTheDocument();
      expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
    });

    /**
     * ITER18-004 Phase 16 closes the remaining two directions. The summary and
     * the agenda already had one each; these put real data on the surviving
     * side for the other two, so "one section failing never blanks the others"
     * is a claim about every section rather than about the two that had tests.
     */
    it('renders the other three sections when the tasks section is unavailable', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.tasks = {
              status: DashboardSectionStatus.UNAVAILABLE,
              data: null,
            };
            document.data.attributes.agenda = {
              status: DashboardSectionStatus.READY,
              data: {
                entries: [STANDUP],
                tomorrow: { date: TOMORROW_DATE, entries: [] },
              },
            };
            return document;
          },
        } as Response)
      );

      await renderHomePage();

      expect(await screen.findByTestId('tasks-unavailable')).toBeVisible();
      expect(
        screen.queryByText(TASKS_SECTION.emptyMessage)
      ).not.toBeInTheDocument();
      expect(screen.getByTestId('dashboard-summary-text')).toHaveTextContent(
        'A quiet Wednesday.'
      );
      expect(screen.getByRole('link', { name: 'Standup' })).toBeInTheDocument();
      expect(
        screen.getByText('No important dates in the next seven days.')
      ).toBeInTheDocument();
    });

    it('renders the other three sections when the upcoming dates are unavailable', async () => {
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.upcoming_dates = {
              status: DashboardSectionStatus.UNAVAILABLE,
              data: null,
            };
            document.data.attributes.agenda = {
              status: DashboardSectionStatus.READY,
              data: {
                entries: [LUNCH],
                tomorrow: { date: TOMORROW_DATE, entries: [] },
              },
            };
            return document;
          },
        } as Response)
      );

      await renderHomePage();

      expect(
        await screen.findByTestId('upcoming-dates-unavailable')
      ).toBeVisible();
      expect(
        screen.queryByText('No important dates in the next seven days.')
      ).not.toBeInTheDocument();
      expect(screen.getByTestId('dashboard-summary-text')).toHaveTextContent(
        'A quiet Wednesday.'
      );
      expect(
        screen.getByRole('link', { name: 'Lunch with Sam' })
      ).toBeInTheDocument();
      expect(screen.getByText(TASKS_SECTION.emptyMessage)).toBeInTheDocument();
    });

    /**
     * ITER18-004 Phase 16. Every card guards the field it reads and each
     * recorded the same limit: nothing guards it against a malformed entry
     * *inside* the list, and a component that throws out of render takes its
     * whole tree with it — which, before the section boundary, was the page.
     * `tags` arriving as `null` is the smallest payload that does it.
     */
    it('loses only the section whose entry breaks its contract', async () => {
      const consoleError = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});

      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.agenda = {
              status: DashboardSectionStatus.READY,
              data: {
                entries: [
                  { ...STANDUP, tags: null as unknown as [] },
                ] as HomeDashboardAgendaEntry[],
                tomorrow: { date: TOMORROW_DATE, entries: [] },
              },
            };
            return document;
          },
        } as Response)
      );

      try {
        await renderHomePage();

        expect(await screen.findByTestId('agenda-unavailable')).toBeVisible();
        // The broken section still reads as a section: its header, its
        // description and its labelled list are all still there (W4).
        expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
        expect(
          screen.getByRole('list', { name: "Today's agenda" })
        ).toBeInTheDocument();
        // And the page it used to take down with it is intact.
        expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
          'Today'
        );
        expect(screen.getByTestId('dashboard-summary-text')).toHaveTextContent(
          'A quiet Wednesday.'
        );
        expect(
          screen.getByText(TASKS_SECTION.emptyMessage)
        ).toBeInTheDocument();
        expect(
          screen.getByText('No important dates in the next seven days.')
        ).toBeInTheDocument();
      } finally {
        consoleError.mockRestore();
      }
    });

    it('still costs one dashboard request with the agenda card reading it', async () => {
      freezeOnTheAnchorDay();
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.agenda = {
              status: DashboardSectionStatus.READY,
              data: {
                entries: [STANDUP],
                tomorrow: { date: TOMORROW_DATE, entries: [] },
              },
            };
            return document;
          },
        } as Response)
      );

      await renderHomePage();
      await screen.findByRole('link', { name: 'Standup' });
      await screen.findByTestId('dashboard-summary-text');

      const dashboardCalls = mockFetch.mock.calls.filter(
        ([input]) => String(input) === DASHBOARD_URL
      );
      expect(dashboardCalls).toHaveLength(1);
    });
  });

  describe('Tasks section (W22)', () => {
    /**
     * The rows are the tasks card's own subject and are asserted in
     * `TasksCard.test.tsx`. What belongs here is that they reach the page
     * *inside their own section* — the three columns are independent, and a
     * row rendering into the wrong one is a layout failure no card test can
     * see — and that reading them still costs the page one request.
     */
    const DUE_TASK: HomeDashboardTask = {
      task_id: 31,
      text: 'Send the deposit receipt',
      due_journal: { id: 44, title: 'Friday planning', date: '2026-08-01' },
      days_away: 3,
      contacts: [],
      flagged: false,
      icon: null,
      task_list: null,
      overdue: false,
      surfacing_journal: null,
    };

    function respondWithTasks() {
      routeFetch(() =>
        Promise.resolve({
          ok: true,
          json: async () => {
            const document = dashboardDocument();
            document.data.attributes.tasks = {
              status: DashboardSectionStatus.READY,
              data: { ...EMPTY_TASKS, total: 1, tasks: [DUE_TASK] },
            };
            return document;
          },
        } as Response)
      );
    }

    it('draws the week\u2019s tasks inside the tasks section', async () => {
      respondWithTasks();

      await renderHomePage();

      const [, tasks] = within(
        screen.getByTestId('dashboard-sections')
      ).getAllByRole('region');
      expect(
        await within(tasks).findByText('Send the deposit receipt')
      ).toBeInTheDocument();
      expect(
        within(tasks).getByRole('link', { name: 'Friday planning' })
      ).toHaveAttribute('href', '/journals/44');
    });

    it('still costs one dashboard request with the tasks card reading it', async () => {
      freezeOnTheAnchorDay();
      respondWithTasks();

      await renderHomePage();
      await screen.findByText('Send the deposit receipt');
      await screen.findByTestId('dashboard-summary-text');

      const dashboardCalls = mockFetch.mock.calls.filter(
        ([input]) => String(input) === DASHBOARD_URL
      );
      expect(dashboardCalls).toHaveLength(1);
    });
  });

  /**
   * ITER18-004 Phase 16. The page is a read surface with exactly two things on
   * it that write, and it is assembled from four independently-mounted cards —
   * so the properties worth asserting here are the ones no card can see about
   * itself: what order the keyboard meets the whole page in, and what the page
   * does on load when nobody has touched it.
   */
  describe('The keyboard (W4)', () => {
    /** Every element Tab stops at, in the order it stops there. */
    async function tabThrough(
      user: ReturnType<typeof userEvent.setup>,
      steps: number
    ): Promise<string[]> {
      const visited: string[] = [];
      for (let step = 0; step < steps; step += 1) {
        await user.tab();
        const active = document.activeElement;
        if (!active || active === document.body) {
          break;
        }
        visited.push(
          (active.getAttribute('aria-label') ?? active.textContent ?? '').trim()
        );
      }
      return visited;
    }

    it('meets every action in the order the page reads', async () => {
      respondWithPopulatedDashboard();
      // On the anchor day, because Regenerate is **disabled** on a stale one
      // (it would rewrite yesterday's summary) and a disabled control is not
      // in the tab order at all — so an unfrozen clock would quietly assert
      // the traversal of a page missing its only headline action.
      const user = userOnTheAnchorDay();

      await renderHomePage();
      await screen.findByRole('link', { name: 'Standup' });

      expect(await tabThrough(user, 9)).toEqual([
        // The headline and its one control first (W5, W6).
        'Regenerate',
        // Then the agenda: the entry, then the disclosure beneath it (W19).
        'Standup',
        'Tomorrow — Thursday, 30 July, 0 events',
        // Then the tasks section: its header link to every list, then each
        // row's action, then where it came from.
        'All lists',
        'Mark done',
        'Friday planning',
        // Then the upcoming dates.
        'Ada Lovelace',
      ]);
    });

    /**
     * A positive `tabIndex` pulls an element out of document order for the
     * whole page, not just its own card — which is precisely the kind of thing
     * four independently-authored sections get wrong one at a time.
     */
    it('lets document order decide, with no element jumping the queue', async () => {
      respondWithPopulatedDashboard();

      const { container } = renderWithProviders(<HomePage />);
      await screen.findByRole('link', { name: 'Standup' });

      const jumpers = Array.from(
        container.querySelectorAll('[tabindex]')
      ).filter(element => Number(element.getAttribute('tabindex')) > 0);
      expect(jumpers).toEqual([]);
    });

    it('keeps every section and list named once the layout is assembled', async () => {
      respondWithPopulatedDashboard();

      await renderHomePage();
      await screen.findByRole('link', { name: 'Standup' });

      expect(sectionNames()).toEqual(['Agenda', 'Tasks', 'Upcoming dates']);
      for (const name of [
        "Today's agenda",
        TASKS_SECTION.listLabel,
        'Upcoming contact dates',
      ]) {
        expect(screen.getByRole('list', { name })).toBeInTheDocument();
      }
      expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    });
  });

  /**
   * *"Nothing on the page mutates data except the inline task action and the
   * user-requested summary regeneration."* Worth asserting rather than
   * assuming: the summary card is one plausible-looking edit away from firing
   * the regenerate endpoint when it sees `generating`, and this page is the
   * one every sign-in lands on.
   */
  describe('What the page writes', () => {
    function methodsUsed(): string[] {
      return mockFetch.mock.calls.map(([, init]) =>
        ((init as RequestInit | undefined)?.method ?? 'GET').toUpperCase()
      );
    }

    it('writes nothing at all on load', async () => {
      respondWithPopulatedDashboard();

      await renderHomePage();
      await screen.findByRole('link', { name: 'Standup' });
      await screen.findByTestId('dashboard-summary-text');

      expect(methodsUsed().filter(method => method !== 'GET')).toEqual([]);
    });

    it('writes once, and only a task, when a row is ticked off', async () => {
      respondWithPopulatedDashboard();
      const user = userEvent.setup();

      await renderHomePage();
      await user.click(await screen.findByTestId('dashboard-task-action-done'));

      await waitFor(() =>
        expect(methodsUsed().filter(method => method !== 'GET')).toEqual([
          'PATCH',
        ])
      );
      const [write] = mockFetch.mock.calls.filter(
        ([, init]) => (init as RequestInit | undefined)?.method === 'PATCH'
      );
      expect(String(write[0])).toBe('/api/tasks/31');
    });

    /**
     * ITER18-005 Phase 8: a tick invalidates today's summary on the server, so
     * the tick's own refetch reports it generating. The summary on screen stays
     * where it is — it refreshes on the next load — and nothing reads it.
     */
    it('leaves the summary in place when a tick’s refetch reports it generating', async () => {
      let current = populatedDashboard();
      routeFetch(() =>
        Promise.resolve({ ok: true, json: async () => current } as Response)
      );
      const user = userOnTheAnchorDay();

      await renderHomePage();
      await screen.findByTestId('dashboard-summary-text');

      const afterTheTick = populatedDashboard();
      afterTheTick.data.attributes.summary = {
        status: DashboardSectionStatus.READY,
        data: {
          state: DashboardSummaryState.GENERATING,
          summary_text: null,
          journal_count: 3,
          event_count: 2,
          contact_count: 4,
          mood_average: 7.5,
        },
      };
      afterTheTick.data.attributes.tasks = {
        status: DashboardSectionStatus.READY,
        data: EMPTY_TASKS,
      };
      current = afterTheTick;
      await user.click(await screen.findByTestId('dashboard-task-action-done'));

      await waitFor(() =>
        expect(
          mockFetch.mock.calls.filter(
            ([input]) => String(input) === DASHBOARD_URL
          )
        ).toHaveLength(2)
      );
      await waitFor(() =>
        expect(
          screen.queryByTestId('dashboard-task-31')
        ).not.toBeInTheDocument()
      );
      expect(screen.getByTestId('dashboard-summary-text')).toHaveTextContent(
        'A quiet Wednesday.'
      );
      expect(screen.queryByText('Generating...')).not.toBeInTheDocument();
      expect(
        mockFetch.mock.calls.filter(([input]) =>
          String(input).includes('/daily-summary/')
        )
      ).toEqual([]);
    });

    it('writes once, and only the summary, when Regenerate is pressed', async () => {
      respondWithPopulatedDashboard();
      // The control is deliberately disabled on a stale anchor; the day the
      // payload names is the day it can act on.
      const user = userOnTheAnchorDay();

      await renderHomePage();
      await screen.findByTestId('dashboard-summary-text');
      await user.click(screen.getByTestId('dashboard-summary-regenerate'));

      await waitFor(() =>
        expect(methodsUsed().filter(method => method !== 'GET')).toEqual([
          'POST',
        ])
      );
      const [write] = mockFetch.mock.calls.filter(
        ([, init]) => (init as RequestInit | undefined)?.method === 'POST'
      );
      expect(String(write[0])).toContain('/regenerate');
    });
  });

  describe('Section cards', () => {
    it('each card carries its own wireframe header', async () => {
      await renderHomePage();

      const [agenda, tasks, dates] = within(
        screen.getByTestId('dashboard-sections')
      ).getAllByRole('region');

      // The visible title is the card's own heading, one level below the
      // section's hidden h2 — W4's "visible title provided by the card header".
      expect(
        within(agenda).getByRole('heading', { level: 3, name: 'Agenda' })
      ).toBeInTheDocument();
      expect(
        within(agenda).getByText(
          "Today's schedule in time order, all-day items first."
        )
      ).toBeInTheDocument();

      expect(
        within(tasks).getByRole('heading', { level: 3, name: 'Tasks' })
      ).toBeInTheDocument();
      expect(
        within(tasks).getByText(TASKS_SECTION.description)
      ).toBeInTheDocument();

      expect(
        within(dates).getByRole('heading', {
          level: 3,
          name: 'Upcoming dates',
        })
      ).toBeInTheDocument();
      expect(
        within(dates).getByText(
          'Important dates for your contacts over the next seven days.'
        )
      ).toBeInTheDocument();
    });
  });
});
