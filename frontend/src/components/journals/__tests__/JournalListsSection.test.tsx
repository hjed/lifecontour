/**
 * The journal page's Lists card, over the real hooks and a stubbed `fetch`.
 */

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { taskKeys } from '@/lib/api/tasks';
import { createQueryTestHarness, mockApiResponse } from '@/test-utils';
import {
  createMockJournalTaskList,
  createMockListTaskRead,
} from '@/test-utils/tasks';
import type { JournalTaskListResource } from '@/types/task-lists';
import { JournalListsSection } from '../JournalListsSection';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

/** The lists the server holds; a test changes them to change the next read. */
let onServer: JournalTaskListResource[];
let writes: string[];

function renderSection() {
  const { queryClient, wrapper } = createQueryTestHarness();
  const view = render(<JournalListsSection journalId='42' />, { wrapper });
  return { ...view, queryClient };
}

const tasks = (count: number) =>
  Array.from({ length: count }, (_, index) =>
    createMockListTaskRead({ id: `${index + 1}`, text: `Task ${index + 1}` })
  );

const archived = (partial: Parameters<typeof createMockJournalTaskList>[0]) =>
  createMockJournalTaskList({
    archived: true,
    archived_at: '2026-10-02T03:00:00Z',
    ...partial,
  });

beforeEach(() => {
  jest.clearAllMocks();
  onServer = [];
  writes = [];
  mockFetch.mockImplementation((input, init) => {
    const url = String(input);
    if ((init?.method ?? 'GET') !== 'GET') {
      writes.push(`${init?.method} ${url}`);
      return new Promise(() => undefined);
    }
    return Promise.resolve(
      mockApiResponse(
        url === '/api/journals/42/task-lists'
          ? { data: onServer, meta: { total: onServer.length } }
          : { data: { attributes: {} } }
      )
    );
  });
});

describe('JournalListsSection', () => {
  it('links each list and counts its open, overdue and done tasks', async () => {
    onServer = [
      createMockJournalTaskList({
        icon: 'tent',
        open_tasks: [
          createMockListTaskRead({
            id: '1',
            overdue: true,
            due_date: '2026-11-13',
          }),
          createMockListTaskRead({ id: '2' }),
        ],
        completed_task_count: 6,
      }),
    ];
    renderSection();

    const card = await screen.findByRole('article', { name: 'Packing' });
    expect(within(card).getByText('2 open · 1 overdue · 6 done')).toBeVisible();
    expect(within(card).getByRole('link', { name: 'Packing' })).toHaveAttribute(
      'href',
      '/tasks/7'
    );
    expect(
      within(card).getByRole('link', { name: /open list/i })
    ).toHaveAttribute('href', '/tasks/7');
    expect(within(card).getByTestId('task-row-overdue')).toHaveTextContent(
      'Overdue · 13 Nov'
    );
    expect(within(card).queryByText(/lapsed/i)).not.toBeInTheDocument();
  });

  it('shows five open tasks and links to the rest', async () => {
    onServer = [createMockJournalTaskList({ open_tasks: tasks(7) })];
    renderSection();

    const card = await screen.findByRole('article', { name: 'Packing' });
    expect(within(card).getAllByRole('checkbox')).toHaveLength(5);
    expect(
      within(card).getByRole('link', { name: /2 more open tasks/ })
    ).toHaveAttribute('href', '/tasks/7');
  });

  it('completes a task in place, moving it from open to done at once', async () => {
    onServer = [
      createMockJournalTaskList({
        open_tasks: tasks(2),
        completed_task_count: 1,
      }),
    ];
    renderSection();

    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Done: Task 1' })
    );

    expect(await screen.findByText('1 open · 2 done')).toBeInTheDocument();
    expect(writes).toEqual(['PATCH /api/tasks/1']);
  });

  it('says when a list has nothing open', async () => {
    onServer = [createMockJournalTaskList({ completed_task_count: 2 })];
    renderSection();

    const card = await screen.findByRole('article', { name: 'Packing' });
    expect(within(card).getByText('0 open · 2 done')).toBeInTheDocument();
    expect(within(card).getByText('No open tasks')).toBeInTheDocument();
  });

  it('shows an archived list marked and read-only, after the active ones', async () => {
    onServer = [
      createMockJournalTaskList(),
      archived({
        id: '8',
        name: 'Gear check',
        open_tasks: tasks(1),
        completed_task_count: 4,
      }),
    ];
    renderSection();

    await screen.findByRole('article', { name: 'Packing' });
    expect(screen.getByText('Archived')).toBeInTheDocument();
    expect(screen.getByText('Read-only · 1 open · 4 done')).toBeInTheDocument();
    expect(
      screen.queryByRole('article', { name: 'Gear check' })
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('unarchives a list, then puts focus on the heading once its row has gone', async () => {
    onServer = [archived({ name: 'Gear check' })];
    mockFetch.mockImplementation((input, init) => {
      if (init?.method === 'POST') {
        onServer = [createMockJournalTaskList({ name: 'Gear check' })];
        return Promise.resolve(mockApiResponse({ data: onServer[0] }));
      }
      return Promise.resolve(
        mockApiResponse({ data: onServer, meta: { total: 1 } })
      );
    });
    renderSection();

    await userEvent.click(
      await screen.findByRole('button', { name: 'Unarchive Gear check' })
    );

    await screen.findByRole('article', { name: 'Gear check' });
    expect(screen.getByRole('heading', { name: 'Lists' })).toHaveFocus();
  });

  it('says when no list is linked, and offers to link one', async () => {
    renderSection();

    expect(
      await screen.findByText('No lists are linked to this journal yet.')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Link a list' })
    ).toBeInTheDocument();
  });

  it('adds a task to a list and keeps focus on the add row', async () => {
    onServer = [createMockJournalTaskList()];
    renderSection();
    const addRow = await screen.findByRole('textbox', {
      name: 'Add a task to Packing',
    });
    mockFetch.mockImplementation((_, init) => {
      if (init?.method === 'POST') {
        onServer = [createMockJournalTaskList({ open_tasks: tasks(1) })];
        return Promise.resolve(
          mockApiResponse({ data: createMockListTaskRead() }, { status: 201 })
        );
      }
      return Promise.resolve(
        mockApiResponse({ data: onServer, meta: { total: 1 } })
      );
    });

    await userEvent.type(addRow, 'Task 1{Enter}');

    expect(
      await screen.findByRole('checkbox', { name: 'Done: Task 1' })
    ).toBeInTheDocument();
    expect(addRow).toHaveFocus();
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/task-lists/7/tasks',
      expect.objectContaining({ method: 'POST' })
    );
  });

  it('says so when the lists could not be loaded, and while trying again', async () => {
    mockFetch.mockResolvedValue(
      mockApiResponse({ errors: [{ status: '404' }] }, { status: 404 })
    );
    const { queryClient } = renderSection();
    const failure = 'This journal’s lists could not be loaded.';
    expect(await screen.findByText(failure)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Link a list' })
    ).toBeInTheDocument();

    mockFetch.mockReturnValue(new Promise(() => undefined));
    act(() => {
      void queryClient.invalidateQueries({ queryKey: taskKeys.onLists() });
    });

    await waitFor(() =>
      expect(
        queryClient.getQueryState(taskKeys.listsOfJournal('42'))?.status
      ).toBe('pending')
    );
    expect(screen.getByText(failure)).toBeInTheDocument();
  });
});
