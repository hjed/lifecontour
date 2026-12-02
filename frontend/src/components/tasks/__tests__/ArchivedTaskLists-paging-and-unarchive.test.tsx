/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { toast } from 'sonner';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import {
  archivedListsServer,
  heldResponse,
  serverError,
} from '@/test-utils/archived-task-lists-server';
import { createMockArchivedTaskList } from '@/test-utils/tasks';
import { ArchivedTaskLists } from '../ArchivedTaskLists';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'UTC',
}));
jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

const PAGE_SIZE = 20;

/** `count` lists archived a day apart, newest first: "List 1" newest. */
function archivedLists(count: number) {
  return Array.from({ length: count }, (_, index) =>
    createMockArchivedTaskList({
      id: String(100 - index),
      name: `List ${index + 1}`,
      archived_at: new Date(Date.UTC(2026, 10, 28 - index, 9)).toISOString(),
    })
  );
}

const KITCHEN = createMockArchivedTaskList({
  id: '12',
  name: 'Kitchen renovation',
  archived_at: '2026-11-12T09:00:00Z',
});
const MEETING = createMockArchivedTaskList({
  id: '11',
  name: 'Meeting prep',
  archived_at: '2026-11-04T09:00:00Z',
});
const TASMANIA = createMockArchivedTaskList({
  id: '9',
  name: 'Tasmania trip packing',
  archived_at: '2026-08-30T09:00:00Z',
});

function renderPage(): void {
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <ArchivedTaskLists />
    </QueryClientProvider>
  );
}

const rows = () =>
  screen
    .queryAllByRole('region', { name: /\d{4}$/ })
    .flatMap(month => within(month).getAllByRole('listitem'));
const listNames = () =>
  rows().map(row => within(row).getByRole('link').textContent);
const unarchiveButton = (name: string) =>
  screen.getByRole('button', { name: `Unarchive ${name}` });
const showMore = (count: number) =>
  screen.getByRole('button', { name: `Show ${count} more` });

async function waitForRows(count: number): Promise<void> {
  await waitFor(() => expect(rows()).toHaveLength(count));
}

beforeEach(() => {
  jest.mocked(toast.error).mockClear();
  jest.mocked(toast.success).mockClear();
});

describe('ArchivedTaskLists paging', () => {
  it('shows a page of lists and offers the rest', async () => {
    const server = archivedListsServer(archivedLists(PAGE_SIZE + 1));
    renderPage();
    await waitForRows(PAGE_SIZE);

    await userEvent.click(showMore(1));

    await waitForRows(PAGE_SIZE + 1);
    expect(listNames()[PAGE_SIZE]).toBe('List 21');
    expect(
      screen.queryByRole('button', { name: /^Show \d+ more$/ })
    ).not.toBeInTheDocument();
    expect(server.listings.map(listing => listing.page)).toEqual([1, 2]);
  });

  it('offers no more when every list is shown', async () => {
    archivedListsServer(archivedLists(PAGE_SIZE));
    renderPage();
    await waitForRows(PAGE_SIZE);

    expect(
      screen.queryByRole('button', { name: /^Show \d+ more$/ })
    ).not.toBeInTheDocument();
  });

  it('is busy while the next page is read, and ignores another press', async () => {
    const server = archivedListsServer(archivedLists(PAGE_SIZE + 1));
    renderPage();
    await waitForRows(PAGE_SIZE);
    const held = heldResponse();
    server.answerListingsWith(() => held.response);

    await userEvent.click(showMore(1));
    expect(showMore(1)).toHaveAttribute('aria-busy', 'true');
    expect(showMore(1)).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(showMore(1));

    held.release(server.page({ name: null, page: 2, limit: PAGE_SIZE }));
    await waitForRows(PAGE_SIZE + 1);
    expect(server.listings.map(listing => listing.page)).toEqual([1, 2]);
  });

  it('keeps the lists when the next page fails, and tries it again on request', async () => {
    const server = archivedListsServer(archivedLists(PAGE_SIZE + 1));
    renderPage();
    await waitForRows(PAGE_SIZE);
    server.answerListingsWith(() => serverError());

    await userEvent.click(showMore(1));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("Couldn't load more archived lists");
    expect(rows()).toHaveLength(PAGE_SIZE);
    server.answerListingsWith(server.page);
    await userEvent.click(
      within(alert).getByRole('button', { name: 'Try again' })
    );
    await waitForRows(PAGE_SIZE + 1);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('moves focus to the first list the last page brought', async () => {
    archivedListsServer(archivedLists(PAGE_SIZE + 1));
    renderPage();
    await waitForRows(PAGE_SIZE);

    showMore(1).focus();
    await userEvent.keyboard('{Enter}');

    await waitFor(() => expect(unarchiveButton('List 21')).toHaveFocus());
  });
});

describe('ArchivedTaskLists unarchiving', () => {
  it('unarchives a list, which leaves the page and the count', async () => {
    const server = archivedListsServer([KITCHEN, MEETING, TASMANIA]);
    renderPage();
    await waitForRows(3);

    await userEvent.click(unarchiveButton('Kitchen renovation'));

    await waitFor(() =>
      expect(listNames()).toEqual(['Meeting prep', 'Tasmania trip packing'])
    );
    expect(server.unarchived).toEqual(['12']);
    expect(screen.getByTestId('archived-lists-summary')).toHaveTextContent(
      '2 lists, newest first.'
    );
    expect(toast.success).toHaveBeenCalledWith('List unarchived');
  });

  it('stays busy until the list has left the page', async () => {
    const server = archivedListsServer([KITCHEN, MEETING]);
    renderPage();
    await waitForRows(2);
    const refetch = heldResponse();
    server.answerListingsWith(() => refetch.response);

    await userEvent.click(unarchiveButton('Kitchen renovation'));

    await waitFor(() => expect(server.unarchived).toEqual(['12']));
    await waitFor(() => expect(server.listings).toHaveLength(2));
    expect(unarchiveButton('Kitchen renovation')).toHaveAttribute(
      'aria-busy',
      'true'
    );
    await userEvent.click(unarchiveButton('Kitchen renovation'));
    expect(server.unarchived).toEqual(['12']);
    expect(unarchiveButton('Meeting prep')).not.toHaveAttribute(
      'aria-busy',
      'true'
    );

    refetch.release(server.page({ name: null, page: 1, limit: PAGE_SIZE }));
    await waitFor(() => expect(listNames()).toEqual(['Meeting prep']));
  });

  it('is ready again when the read that would take the list away fails', async () => {
    const server = archivedListsServer([KITCHEN, MEETING]);
    renderPage();
    await waitForRows(2);
    server.answerListingsWith(() => serverError());

    await userEvent.click(unarchiveButton('Kitchen renovation'));

    await waitFor(() => expect(server.listings).toHaveLength(2));
    await waitFor(() =>
      expect(unarchiveButton('Kitchen renovation')).toHaveAttribute(
        'aria-busy',
        'false'
      )
    );
    expect(unarchiveButton('Kitchen renovation')).not.toHaveAttribute(
      'aria-disabled'
    );
  });

  it('hands focus to the next list once the unarchived one leaves', async () => {
    archivedListsServer([KITCHEN, MEETING, TASMANIA]);
    renderPage();
    await waitForRows(3);

    unarchiveButton('Meeting prep').focus();
    await userEvent.keyboard('{Enter}');

    await waitFor(() =>
      expect(unarchiveButton('Tasmania trip packing')).toHaveFocus()
    );
  });

  it('hands focus to the heading once the last list leaves', async () => {
    archivedListsServer([KITCHEN]);
    renderPage();
    await waitForRows(1);

    unarchiveButton('Kitchen renovation').focus();
    await userEvent.keyboard('{Enter}');

    expect(await screen.findByText('No archived lists')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 1, name: 'Archived lists' })
    ).toHaveFocus();
  });

  it('says so when the list no longer exists, and keeps the button ready', async () => {
    const server = archivedListsServer([KITCHEN, MEETING]);
    renderPage();
    await waitForRows(2);
    server.answerUnarchiveWith(() => serverError(404, 'Task list not found'));

    await userEvent.click(unarchiveButton('Kitchen renovation'));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Task list not found')
    );
    expect(unarchiveButton('Kitchen renovation')).not.toHaveAttribute(
      'aria-busy',
      'true'
    );
  });

  it('takes the list off the page when it was already unarchived elsewhere', async () => {
    const server = archivedListsServer([KITCHEN, MEETING]);
    renderPage();
    await waitForRows(2);
    server.setLists([MEETING]);

    await userEvent.click(unarchiveButton('Kitchen renovation'));

    await waitFor(() => expect(listNames()).toEqual(['Meeting prep']));
    expect(toast.error).not.toHaveBeenCalled();
  });
});
