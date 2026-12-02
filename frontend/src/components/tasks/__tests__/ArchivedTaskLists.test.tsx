/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockArchivedTaskList } from '@/test-utils/tasks';
import type {
  ArchivedTaskListSummaryResource,
  ArchivedTaskListsPageResponse,
} from '@/types/task-lists';
import { ArchivedTaskLists } from '../ArchivedTaskLists';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'UTC',
}));

const LISTING_URL =
  /^\/api\/task-lists\?archived=archived(?:&name=([^&]*))?&page=(\d+)&limit=(\d+)$/;

const KITCHEN = createMockArchivedTaskList({
  id: '12',
  name: 'Kitchen renovation',
  icon: 'house',
  archived_at: '2026-11-12T09:00:00Z',
  open_task_count: 2,
});
const MEETING = createMockArchivedTaskList({
  id: '11',
  name: 'Meeting prep',
  archived_at: '2026-11-04T09:00:00Z',
  open_task_count: 1,
});
const TASMANIA = createMockArchivedTaskList({
  id: '9',
  name: 'Tasmania trip packing',
  archived_at: '2026-08-30T09:00:00Z',
});

interface Listing {
  readonly name: string | null;
  readonly page: number;
  readonly limit: number;
}

function parseListing(url: string): Listing | null {
  const match = LISTING_URL.exec(url);
  if (!match) return null;
  const [, name, page, limit] = match;
  return {
    name:
      name === undefined ? null : decodeURIComponent(name.replace(/\+/g, ' ')),
    page: Number(page),
    limit: Number(limit),
  };
}

/** The archived listing as the server answers it: filtered, then paged. */
function pageOf(
  lists: readonly ArchivedTaskListSummaryResource[],
  { name, page, limit }: Listing
): ArchivedTaskListsPageResponse {
  const matching = lists.filter(
    list =>
      name === null ||
      list.attributes.name.toLowerCase().includes(name.toLowerCase())
  );
  const start = (page - 1) * limit;
  return {
    data: matching.slice(start, start + limit),
    meta: {
      total_count: matching.length,
      page_count: Math.ceil(matching.length / limit),
      current_page: page,
      per_page: limit,
    },
  };
}

function serverError(): Response {
  return mockApiResponse(
    { errors: [{ status: '500', detail: 'Boom' }] },
    { status: 500 }
  );
}

type ListingAnswer = (listing: Listing) => Response | Promise<Response>;

function answerWith(answer: ListingAnswer): jest.Mock {
  const fetchMock = jest.fn((url: string) => {
    const listing = parseListing(url);
    if (listing) return Promise.resolve(answer(listing));
    return Promise.reject(new Error(`unexpected fetch ${url}`));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

/** Serves `current()` as the user's archived lists, newest first. */
function serve(
  current: () => readonly ArchivedTaskListSummaryResource[]
): jest.Mock {
  return answerWith(listing => mockApiResponse(pageOf(current(), listing)));
}

function requestedListings(fetchMock: jest.Mock): Listing[] {
  return fetchMock.mock.calls.flatMap(([url]: [string]) => {
    const listing = parseListing(url);
    return listing ? [listing] : [];
  });
}

function renderPage(): QueryClient {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: {
      ...queryClient.getDefaultOptions().queries,
      retry: false,
    },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ArchivedTaskLists />
    </QueryClientProvider>
  );
  return queryClient;
}

const summary = () => screen.getByTestId('archived-lists-summary');
const filterBox = () =>
  screen.getByRole('searchbox', { name: 'Filter archived lists by name' });
const listNames = () =>
  screen
    .queryAllByRole('region', { name: /\d{4}$/ })
    .flatMap(month => within(month).getAllByRole('link'))
    .map(link => link.textContent);

async function waitForLists(): Promise<void> {
  await screen.findAllByRole('region', { name: /\d{4}$/ });
}

describe('ArchivedTaskLists', () => {
  it('names the page in its heading and breadcrumb', async () => {
    serve(() => [KITCHEN]);
    renderPage();

    expect(
      screen.getByRole('heading', { level: 1, name: 'Archived lists' })
    ).toBeInTheDocument();
    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(breadcrumb).getByText('Archived lists')).toHaveAttribute(
      'aria-current',
      'page'
    );
    await waitForLists();
  });

  it('holds a loading skeleton until the first page arrives', async () => {
    serve(() => [KITCHEN]);
    renderPage();

    expect(
      screen.getByRole('status', { name: 'Loading archived lists' })
    ).toHaveAttribute('aria-busy', 'true');
    await waitForLists();
    expect(
      screen.queryByRole('status', { name: 'Loading archived lists' })
    ).not.toBeInTheDocument();
  });

  it('asks for the first page of archived lists', async () => {
    const fetchMock = serve(() => [KITCHEN]);
    renderPage();
    await waitForLists();

    expect(requestedListings(fetchMock)).toEqual([
      { name: null, page: 1, limit: 20 },
    ]);
  });

  it('groups the lists under the month they were archived, newest first', async () => {
    serve(() => [KITCHEN, MEETING, TASMANIA]);
    renderPage();
    await waitForLists();

    const months = screen.getAllByRole('region', { name: /\d{4}$/ });
    expect(months).toHaveLength(2);
    expect(
      months.map(
        month => within(month).getByRole('heading', { level: 2 }).textContent
      )
    ).toEqual(['November 2026', 'August 2026']);
    expect(
      within(months[0]!)
        .getAllByRole('link')
        .map(link => link.textContent)
    ).toEqual(['Kitchen renovation', 'Meeting prep']);
    expect(
      within(months[1]!)
        .getAllByRole('link')
        .map(link => link.textContent)
    ).toEqual(['Tasmania trip packing']);
  });

  it('links each list to its page and says when it was archived and what is open', async () => {
    serve(() => [KITCHEN, TASMANIA]);
    renderPage();
    await waitForLists();

    const kitchen = screen.getByRole('link', { name: 'Kitchen renovation' });
    expect(kitchen).toHaveAttribute('href', '/tasks/12');
    const row = kitchen.closest('li')!;
    expect(row).toHaveTextContent('Archived 12 Nov · 2 tasks still open');
    expect(within(row).getByTestId('archived-list-icon')).toBeInTheDocument();
    const tasmania = screen
      .getByRole('link', { name: 'Tasmania trip packing' })
      .closest('li')!;
    expect(tasmania).toHaveTextContent('Archived 30 Aug · no open tasks');
    expect(
      within(tasmania).queryByTestId('archived-list-icon')
    ).not.toBeInTheDocument();
  });

  it.each([
    [[KITCHEN, MEETING, TASMANIA], '3 lists, newest first.'],
    [[KITCHEN], '1 list, newest first.'],
  ])('counts the archived lists', async (lists, expected) => {
    serve(() => lists);
    renderPage();
    await waitForLists();

    expect(summary()).toHaveTextContent(
      `${expected} Archived lists are read-only until unarchived.`
    );
  });

  it('says when there are no archived lists', async () => {
    serve(() => []);
    renderPage();

    expect(await screen.findByText('No archived lists')).toBeInTheDocument();
    expect(
      screen.getByText('Lists you archive appear here.')
    ).toBeInTheDocument();
    expect(screen.queryAllByRole('region', { name: /\d{4}$/ })).toHaveLength(0);
  });

  it('says it could not load the lists, and tries again on request', async () => {
    let failing = true;
    answerWith(listing =>
      failing ? serverError() : mockApiResponse(pageOf([KITCHEN], listing))
    );
    renderPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("Couldn't load your archived lists");
    failing = false;
    await userEvent.click(
      within(alert).getByRole('button', { name: 'Try again' })
    );

    await waitForLists();
    expect(listNames()).toEqual(['Kitchen renovation']);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps the lists when a later refetch fails', async () => {
    let failing = false;
    answerWith(listing =>
      failing ? serverError() : mockApiResponse(pageOf([KITCHEN], listing))
    );
    const queryClient = renderPage();
    await waitForLists();

    failing = true;
    await queryClient.refetchQueries();

    expect(listNames()).toEqual(['Kitchen renovation']);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  describe('filtering by name', () => {
    it('asks once for what was typed, once typing pauses', async () => {
      const fetchMock = serve(() => [KITCHEN, MEETING, TASMANIA]);
      renderPage();
      await waitForLists();

      await userEvent.type(filterBox(), 'trip');

      await waitFor(() =>
        expect(listNames()).toEqual(['Tasmania trip packing'])
      );
      expect(requestedListings(fetchMock).map(listing => listing.name)).toEqual(
        [null, 'trip']
      );
    });

    it.each([
      ['trip', '1 list matches.'],
      ['i', '3 lists match.'],
    ])('counts the lists matching %s', async (typed, expected) => {
      serve(() => [KITCHEN, MEETING, TASMANIA]);
      renderPage();
      await waitForLists();

      await userEvent.type(filterBox(), typed);

      await waitFor(() => expect(summary()).toHaveTextContent(expected));
    });

    it('announces the new count politely as the filter changes it', async () => {
      serve(() => [KITCHEN, TASMANIA]);
      renderPage();
      await waitForLists();

      expect(summary()).toHaveAttribute('aria-live', 'polite');
    });

    it('says when no list matches, and shows them all again once cleared', async () => {
      serve(() => [KITCHEN, TASMANIA]);
      renderPage();
      await waitForLists();

      await userEvent.type(filterBox(), 'garage');
      expect(
        await screen.findByText('No archived lists match “garage”')
      ).toBeInTheDocument();

      await userEvent.clear(filterBox());
      await waitFor(() =>
        expect(listNames()).toEqual([
          'Kitchen renovation',
          'Tasmania trip packing',
        ])
      );
      expect(summary()).toHaveTextContent('2 lists, newest first.');
    });
  });
});
