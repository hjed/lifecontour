/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import {
  createMockListTaskRead,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import type { TaskListSummaryResource } from '@/types/task-lists';
import {
  TaskStatus,
  type ListTaskReadResource,
  type ListTasksResponse,
} from '@/types/tasks';
import { TaskListCard } from '../TaskListCard';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const HOUSE = createMockTaskListSummary({
  id: '7',
  name: 'House',
  icon: 'house',
  open_task_count: 2,
});

function tasks(count: number): ListTaskReadResource[] {
  return Array.from({ length: count }, (_, index) =>
    createMockListTaskRead({ id: `${index + 1}`, text: `Task ${index + 1}` })
  );
}

function openTasks(...rows: ListTaskReadResource[]): ListTasksResponse {
  return { data: rows, meta: { total: rows.length } };
}

function done(task: ListTaskReadResource): ListTaskReadResource {
  return {
    ...task,
    attributes: { ...task.attributes, status: TaskStatus.DONE },
  };
}

interface Answers {
  readonly openTasks: () => Promise<Response>;
  readonly patch?: (url: string, body: unknown) => Promise<Response>;
}

function answerWith(answers: Answers): jest.Mock {
  const fetchMock = jest.fn((url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') {
      return (
        answers.patch?.(url, JSON.parse(String(init.body))) ??
        Promise.resolve(mockApiResponse({}))
      );
    }
    if (url === '/api/task-lists/7/tasks') return answers.openTasks();
    return Promise.reject(new Error(`Unexpected request: ${url}`));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function answerTasks(...rows: ListTaskReadResource[]): jest.Mock {
  return answerWith({
    openTasks: () => Promise.resolve(mockApiResponse(openTasks(...rows))),
  });
}

/**
 * Serves `rows` until a task is ticked, then the rows without it: the write
 * answers with the task done, and the refetch it starts no longer lists it.
 */
function answerTicks(rows: ListTaskReadResource[]): jest.Mock {
  let current = rows;
  return answerWith({
    openTasks: () => Promise.resolve(mockApiResponse(openTasks(...current))),
    patch: url => {
      const id = url.split('/').pop();
      const ticked = current.find(task => task.id === id);
      current = current.filter(task => task.id !== id);
      return Promise.resolve(
        mockApiResponse({ data: ticked ? done(ticked) : null })
      );
    },
  });
}

function failure(status: number, code?: string): Response {
  return mockApiResponse(
    { errors: [{ status: String(status), code, detail: 'Refused' }] },
    { status }
  );
}

function renderCard(list: TaskListSummaryResource = HOUSE) {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <TaskListCard list={list} />
    </QueryClientProvider>
  );
}

/**
 * Renders a card of `count` tasks and ticks the first, holding the write until
 * the returned function answers it; the refetch then no longer lists it.
 */
async function tickFirstOfHeld(count: number): Promise<() => void> {
  let answerTick: () => void = () => undefined;
  let current = tasks(count);
  answerWith({
    openTasks: () => Promise.resolve(mockApiResponse(openTasks(...current))),
    patch: () =>
      new Promise<Response>(resolve => {
        answerTick = () => {
          const [first, ...rest] = current;
          current = rest;
          resolve(mockApiResponse({ data: done(first) }));
        };
      }),
  });
  renderCard();
  await userEvent.click(
    await screen.findByRole('checkbox', { name: 'Done: Task 1' })
  );
  return () => answerTick();
}

const previewTexts = () =>
  within(screen.getByRole('list', { name: 'Open tasks on House' }))
    .getAllByRole('checkbox')
    .map(box => box.getAttribute('aria-label'));

const card = () => screen.getByRole('article', { name: 'House' });

describe('TaskListCard', () => {
  it('names itself by a heading that links to the list', async () => {
    answerTasks(...tasks(1));
    renderCard();

    const heading = await screen.findByRole('heading', {
      level: 2,
      name: 'House',
    });
    expect(
      within(heading).getByRole('link', { name: 'House' })
    ).toHaveAttribute('href', '/tasks/7');
    expect(card()).toBeInTheDocument();
    expect(screen.getByTestId('task-list-card-icon')).toBeInTheDocument();
  });

  it('links its journal under its name', async () => {
    answerTasks(...tasks(1));
    renderCard(
      createMockTaskListSummary({
        id: '7',
        name: 'House',
        associated_journal_id: 12,
        associated_journal: {
          id: 12,
          title: 'Club meeting',
          date: '2026-11-18',
          cancelled: false,
        },
      })
    );

    const journal = await within(card()).findByRole('link', {
      name: 'Club meeting · Wed 18 Nov',
    });
    expect(journal).toHaveAttribute('href', '/journals/12');
    expect(journal).toHaveAttribute('data-testid', 'task-list-card-journal');
  });

  it('draws no journal line for a list without one', async () => {
    answerTasks(...tasks(1));
    renderCard();

    expect(await screen.findByRole('checkbox')).toBeInTheDocument();
    expect(
      screen.queryByTestId('task-list-card-journal')
    ).not.toBeInTheDocument();
  });

  it('draws no icon tile for a list without an icon', async () => {
    answerTasks(...tasks(1));
    renderCard(createMockTaskListSummary({ id: '7', name: 'House' }));

    expect(await screen.findByRole('checkbox')).toBeInTheDocument();
    expect(screen.queryByTestId('task-list-card-icon')).not.toBeInTheDocument();
  });

  it('counts every open task, though it shows the first three in order', async () => {
    answerTasks(...tasks(5));
    renderCard();

    await waitFor(() =>
      expect(previewTexts()).toEqual([
        'Done: Task 1',
        'Done: Task 2',
        'Done: Task 3',
      ])
    );
    expect(within(card()).getByText('5 open')).toBeInTheDocument();
  });

  it('offers no more link while three or fewer are open', async () => {
    answerTasks(...tasks(3));
    renderCard();

    await waitFor(() => expect(previewTexts()).toHaveLength(3));
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it.each([
    [4, '1 more', '1 more task on House'],
    [7, '4 more', '4 more tasks on House'],
  ])(
    'links the %i-task list as "%s", named in full',
    async (count, visible, name) => {
      answerTasks(...tasks(count));
      renderCard();

      const more = await screen.findByRole('link', { name });
      expect(more).toHaveTextContent(visible);
      expect(more).toHaveAttribute('href', '/tasks/7');
    }
  );

  it('says so when nothing is open', async () => {
    answerTasks();
    renderCard();

    expect(await screen.findByText('No open tasks')).toBeInTheDocument();
    expect(within(card()).getByText('0 open')).toBeInTheDocument();
  });

  it('holds a loading state while the tasks load, counting from the listing', () => {
    answerWith({ openTasks: () => new Promise<Response>(() => {}) });
    renderCard();

    expect(
      within(card()).getByRole('status', { name: "Loading House's tasks" })
    ).toBeInTheDocument();
    expect(within(card()).getByText('2 open')).toBeInTheDocument();
  });

  it("says the tasks couldn't be read, still linking to the list", async () => {
    answerWith({ openTasks: () => Promise.resolve(failure(500)) });
    renderCard();

    expect(
      await screen.findByText("Couldn't load this list's tasks.")
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'House' })).toHaveAttribute(
      'href',
      '/tasks/7'
    );
  });

  it('stops linking to a list deleted since the listing', async () => {
    answerWith({
      openTasks: () => Promise.resolve(failure(404, 'TASK_LIST_NOT_FOUND')),
    });
    renderCard();

    expect(
      await screen.findByText('This list no longer exists.')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 2, name: 'House' })
    ).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('completes a task in place, and the count drops at once', async () => {
    let answerPatch: () => void = () => undefined;
    const [first, second] = tasks(2);
    const fetchMock = answerWith({
      openTasks: () =>
        Promise.resolve(mockApiResponse(openTasks(first, second))),
      patch: () =>
        new Promise<Response>(resolve => {
          answerPatch = () => resolve(mockApiResponse({ data: done(first) }));
        }),
    });
    renderCard();

    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Done: Task 1' })
    );

    expect(within(card()).getByText('1 open')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/tasks/1',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({
          data: {
            type: 'tasks',
            id: '1',
            attributes: { status: TaskStatus.DONE },
          },
        }),
      })
    );
    answerPatch();
  });

  describe('when a ticked task leaves the preview', () => {
    it('hands focus to the next row', async () => {
      answerTicks(tasks(4));
      renderCard();

      await userEvent.click(
        await screen.findByRole('checkbox', { name: 'Done: Task 1' })
      );

      await waitFor(() =>
        expect(
          screen.getByRole('checkbox', { name: 'Done: Task 2' })
        ).toHaveFocus()
      );
      expect(previewTexts()).toEqual([
        'Done: Task 2',
        'Done: Task 3',
        'Done: Task 4',
      ]);
    });

    it('hands focus from the last row shown to the task that joins', async () => {
      answerTicks(tasks(4));
      renderCard();

      await userEvent.click(
        await screen.findByRole('checkbox', { name: 'Done: Task 3' })
      );

      await waitFor(() =>
        expect(
          screen.getByRole('checkbox', { name: 'Done: Task 4' })
        ).toHaveFocus()
      );
    });

    it("hands focus to the list's name once nothing is left", async () => {
      answerTicks(tasks(1));
      renderCard();

      await userEvent.click(
        await screen.findByRole('checkbox', { name: 'Done: Task 1' })
      );

      await waitFor(() =>
        expect(screen.getByRole('link', { name: 'House' })).toHaveFocus()
      );
      expect(screen.getByText('No open tasks')).toBeInTheDocument();
    });

    it('hands focus from a more link that leaves to the last row shown', async () => {
      const answerTick = await tickFirstOfHeld(4);

      screen.getByRole('link', { name: '1 more task on House' }).focus();
      answerTick();

      await waitFor(() =>
        expect(
          screen.getByRole('checkbox', { name: 'Done: Task 4' })
        ).toHaveFocus()
      );
      expect(
        screen.queryByRole('link', { name: /more task/ })
      ).not.toBeInTheDocument();
    });

    it('leaves focus where the user moved it meanwhile', async () => {
      const answerTick = await tickFirstOfHeld(5);

      screen.getByRole('link', { name: '2 more tasks on House' }).focus();
      answerTick();

      await waitFor(() =>
        expect(
          screen.queryByRole('checkbox', { name: 'Done: Task 1' })
        ).not.toBeInTheDocument()
      );
      expect(
        screen.getByRole('link', { name: '1 more task on House' })
      ).toHaveFocus();
    });
  });
});
