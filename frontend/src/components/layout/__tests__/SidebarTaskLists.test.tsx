/**
 * @jest-environment jsdom
 *
 * The sidebar's list entries over a real `QueryClient`, with `fetch` answering
 * the listing the Tasks overview also reads.
 */

import {
  render,
  screen,
  waitForElementToBeRemoved,
  within,
} from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import type { Route } from 'next';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockTaskListSummary } from '@/test-utils/tasks';
import type { TaskListSummaryResource } from '@/types/task-lists';
import { SidebarTaskLists } from '../SidebarTaskLists';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const LISTING_URL = '/api/task-lists?archived=active';

const HOUSE = createMockTaskListSummary({
  id: '1',
  name: 'House',
  icon: 'house',
  open_task_count: 7,
});
const GROCERIES = createMockTaskListSummary({
  id: '12',
  name: 'Groceries',
  open_task_count: 0,
});

function answerListing(answer: () => Response | Promise<Response>): jest.Mock {
  const fetchMock = jest.fn((url: string) =>
    url === LISTING_URL
      ? Promise.resolve(answer())
      : Promise.reject(new Error(`Unexpected request: ${url}`))
  );
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function listing(...lists: TaskListSummaryResource[]) {
  return () => mockApiResponse({ data: lists });
}

function renderLists({ current = '/' }: { current?: string } = {}) {
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <SidebarTaskLists isActiveLink={(href: Route) => href === current} />
    </QueryClientProvider>
  );
}

const entries = () =>
  within(screen.getByRole('list', { name: 'Task lists' })).getAllByRole('link');

describe('SidebarTaskLists', () => {
  it('reads the active lists once, and shows them in the order given', async () => {
    const fetchMock = answerListing(listing(HOUSE, GROCERIES));
    renderLists();

    await screen.findByRole('list', { name: 'Task lists' });
    expect(entries().map(link => link.getAttribute('href'))).toEqual([
      '/tasks/1',
      '/tasks/12',
    ]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe(LISTING_URL);
  });

  it('names each entry by its list, described by its open count', async () => {
    answerListing(listing(HOUSE, GROCERIES));
    renderLists();

    const house = await screen.findByRole('link', { name: 'House' });
    expect(house).toHaveAccessibleName('House');
    expect(house).toHaveAccessibleDescription('7 open');
    expect(house).toHaveTextContent('House7');

    const groceries = screen.getByRole('link', { name: 'Groceries' });
    expect(groceries).toHaveAccessibleDescription('0 open');
    expect(groceries).toHaveTextContent('Groceries0');
  });

  it('shows a linked journal as a second line, described before the count', async () => {
    answerListing(
      listing(
        createMockTaskListSummary({
          id: '3',
          name: 'Meeting prep',
          open_task_count: 3,
          associated_journal_id: 12,
          associated_journal: {
            id: 12,
            title: 'Club meeting',
            date: '2026-11-18',
            cancelled: false,
          },
        }),
        HOUSE
      )
    );
    renderLists();

    const meeting = await screen.findByRole('link', { name: 'Meeting prep' });
    expect(meeting).toHaveAccessibleDescription(
      'Club meeting · Wed 18 Nov, 3 open'
    );
    expect(
      within(meeting).getByTestId('sidebar-task-list-journal')
    ).toHaveTextContent('Club meeting · Wed 18 Nov');
    const house = screen.getByRole('link', { name: 'House' });
    expect(
      within(house).queryByTestId('sidebar-task-list-journal')
    ).not.toBeInTheDocument();
  });

  it("draws a list's icon as decoration, and keeps a blank slot without one", async () => {
    answerListing(listing(HOUSE, GROCERIES));
    renderLists();

    const house = await screen.findByRole('link', { name: 'House' });
    const glyph = within(house).getByTestId('sidebar-task-list-icon');
    expect(glyph.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    const groceries = screen.getByRole('link', { name: 'Groceries' });
    const slot = within(groceries).getByTestId('sidebar-task-list-icon');
    expect(slot).toBeEmptyDOMElement();
  });

  it('marks only the current list as the current page', async () => {
    answerListing(listing(HOUSE, GROCERIES));
    renderLists({ current: '/tasks/12' });

    const groceries = await screen.findByRole('link', { name: 'Groceries' });
    expect(groceries).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'House' })).not.toHaveAttribute(
      'aria-current'
    );
  });

  it('says it is loading until the lists arrive', async () => {
    let resolve: (response: Response) => void = () => undefined;
    answerListing(
      () =>
        new Promise<Response>(done => {
          resolve = done;
        })
    );
    renderLists();

    expect(screen.getByText('Loading lists...')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();

    resolve(mockApiResponse({ data: [HOUSE] }));
    expect(
      await screen.findByRole('link', { name: 'House' })
    ).toBeInTheDocument();
    expect(screen.queryByText('Loading lists...')).not.toBeInTheDocument();
  });

  it('shows no list of lists when the user has none', async () => {
    answerListing(listing());
    renderLists();

    await waitForElementToBeRemoved(() =>
      screen.queryByText('Loading lists...')
    );
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });

  it('shows nothing when the lists fail to load', async () => {
    answerListing(() =>
      mockApiResponse(
        { errors: [{ status: '500', detail: 'Boom' }] },
        { status: 500 }
      )
    );
    renderLists();

    await waitForElementToBeRemoved(() =>
      screen.queryByText('Loading lists...')
    );
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });
});
