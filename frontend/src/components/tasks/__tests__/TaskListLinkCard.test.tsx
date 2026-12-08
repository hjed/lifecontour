/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import {
  createMockListTaskRead,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import type { ListTaskReadResource, ListTasksResponse } from '@/types/tasks';
import { TaskListLinkCard } from '../TaskListLinkCard';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const HOUSE = createMockTaskListSummary({
  id: '7',
  name: 'House',
  icon: 'house',
  open_task_count: 4,
});

const GUTTERS = createMockListTaskRead({
  id: '1',
  text: 'Clean the gutters',
  due_date: '2026-11-10',
  overdue: true,
});
const GARDEN = createMockListTaskRead({
  id: '2',
  text: 'Water the garden',
  due_date: '2026-11-16',
});

function openTasks(...tasks: ListTaskReadResource[]): ListTasksResponse {
  return { data: tasks, meta: { total: tasks.length } };
}

function answerTasksWith(answer: () => Promise<Response>) {
  globalThis.fetch = jest.fn((url: string) =>
    url === '/api/task-lists/7/tasks'
      ? answer()
      : Promise.reject(new Error(`Unexpected request: ${url}`))
  ) as unknown as typeof fetch;
}

function answerTasks(...tasks: ListTaskReadResource[]) {
  answerTasksWith(() => Promise.resolve(mockApiResponse(openTasks(...tasks))));
}

function failure(status: number, code?: string): Response {
  return mockApiResponse(
    { errors: [{ status: String(status), code, detail: 'Refused' }] },
    { status }
  );
}

function renderCard(list = HOUSE) {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <TaskListLinkCard list={list} />
    </QueryClientProvider>
  );
}

describe('TaskListLinkCard', () => {
  it("goes to the list, named by the list's name alone", async () => {
    answerTasks(GUTTERS, GARDEN);
    renderCard();

    const link = await screen.findByRole('link', { name: 'House' });
    expect(link).toHaveAttribute('href', '/tasks/7');
  });

  it('describes the link by its count, overdue line and note', async () => {
    answerTasks(GUTTERS, GARDEN);
    renderCard();

    const link = screen.getByRole('link', { name: 'House' });
    expect(
      await screen.findByText('Next: Water the garden · Mon 16 Nov')
    ).toBeInTheDocument();
    expect(link).toHaveAccessibleDescription(
      '2 open 1 overdue Next: Water the garden · Mon 16 Nov'
    );
  });

  it('notes its journal in place of what is next', async () => {
    answerTasks(GUTTERS, GARDEN);
    renderCard(
      createMockTaskListSummary({
        ...HOUSE.attributes,
        id: '7',
        associated_journal_id: 12,
        associated_journal: {
          id: 12,
          title: 'Club meeting',
          date: '2026-11-18',
          cancelled: false,
        },
      })
    );

    const link = screen.getByRole('link', { name: 'House' });
    expect(await screen.findByText('1 overdue')).toBeInTheDocument();
    expect(screen.getByText('Club meeting · Wed 18 Nov')).toBeInTheDocument();
    expect(link).toHaveAccessibleDescription(
      '2 open 1 overdue Club meeting · Wed 18 Nov'
    );
  });

  it.each([
    ['while the rows load', () => new Promise<Response>(() => {})],
    ["when the tasks couldn't be read", () => Promise.resolve(failure(500))],
  ])('notes its journal %s, from the listing', async (_when, answer) => {
    answerTasksWith(answer);
    renderCard(
      createMockTaskListSummary({
        ...HOUSE.attributes,
        id: '7',
        associated_journal_id: 12,
        associated_journal: {
          id: 12,
          title: 'Club meeting',
          date: '2026-11-18',
          cancelled: false,
        },
      })
    );

    expect(screen.getByText('Club meeting · Wed 18 Nov')).toBeInTheDocument();
    expect(
      screen.queryByTestId('task-list-link-card-note-loading')
    ).not.toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole('link', { name: 'House' })
      ).toHaveAccessibleDescription('4 open Club meeting · Wed 18 Nov')
    );
  });

  it('shows the overdue line only while a task is overdue', async () => {
    answerTasks(GARDEN);
    renderCard();

    expect(
      await screen.findByText('Next: Water the garden · Mon 16 Nov')
    ).toBeInTheDocument();
    expect(screen.queryByText(/overdue/)).not.toBeInTheDocument();
  });

  it('offers no checkbox: a phone goes to the list to tick', async () => {
    answerTasks(GUTTERS, GARDEN);
    renderCard();

    expect(await screen.findByText('1 overdue')).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('draws a placeholder note while the rows load, still linking and counting from the listing', () => {
    answerTasksWith(() => new Promise<Response>(() => {}));
    renderCard();

    const link = screen.getByRole('link', { name: 'House' });
    expect(link).toHaveAccessibleDescription('4 open');
    expect(
      screen.getByTestId('task-list-link-card-note-loading')
    ).toBeVisible();
  });

  it("says the tasks couldn't be read, still linking to the list", async () => {
    answerTasksWith(() => Promise.resolve(failure(500)));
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
    answerTasksWith(() => Promise.resolve(failure(404, 'TASK_LIST_NOT_FOUND')));
    renderCard();

    expect(
      await screen.findByText('This list no longer exists.')
    ).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByText('House')).toBeInTheDocument();
  });
});
