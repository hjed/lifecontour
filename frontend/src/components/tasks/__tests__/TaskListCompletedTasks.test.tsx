/**
 * @jest-environment jsdom
 */

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { taskKeys } from '@/lib/api/tasks';
import { mockApiResponse } from '@/test-utils';
import { createMockListTaskRead } from '@/test-utils/tasks';
import {
  TaskStatus,
  type CompletedListTasksResponse,
  type ListTaskReadResource,
} from '@/types/tasks';
import { TaskListCompletedTasks } from '../TaskListCompletedTasks';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const PAGE_SIZE = 20;
const COMPLETED_URL =
  /^\/api\/task-lists\/7\/tasks\/completed\?page=(\d+)&limit=20$/;

function closed(
  id: number,
  status: TaskStatus = TaskStatus.DONE
): ListTaskReadResource {
  return createMockListTaskRead({ id: String(id), text: `Task ${id}`, status });
}

function closedTasks(count: number): ListTaskReadResource[] {
  return Array.from({ length: count }, (_, index) => closed(index + 1));
}

/** The page `page` of `tasks`, as the completed route answers it. */
function pageOf(
  tasks: readonly ListTaskReadResource[],
  page: number
): CompletedListTasksResponse {
  const start = (page - 1) * PAGE_SIZE;
  return {
    data: tasks.slice(start, start + PAGE_SIZE),
    meta: {
      total_count: tasks.length,
      page_count: Math.ceil(tasks.length / PAGE_SIZE),
      current_page: page,
      per_page: PAGE_SIZE,
    },
  };
}

function serverError(): Response {
  return mockApiResponse(
    { errors: [{ status: '500', detail: 'Boom' }] },
    { status: 500 }
  );
}

type PageAnswer = (page: number) => Response | Promise<Response>;

/** Answers the completed route with `answer`, and any PATCH with `{}`. */
function answerWith(answer: PageAnswer): jest.Mock {
  const fetchMock = jest.fn((url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') return Promise.resolve(mockApiResponse({}));
    const match = COMPLETED_URL.exec(url);
    if (match) return Promise.resolve(answer(Number(match[1])));
    return Promise.reject(new Error(`unexpected fetch ${url}`));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

/** Serves `current()` a page at a time, so a test can change what is closed. */
function serve(current: () => readonly ListTaskReadResource[]): jest.Mock {
  return answerWith(page => mockApiResponse(pageOf(current(), page)));
}

function renderGroup({
  readOnly = false,
}: { readonly readOnly?: boolean } = {}): QueryClient {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <TaskListCompletedTasks listId='7' readOnly={readOnly} />
    </QueryClientProvider>
  );
  return queryClient;
}

const toggle = () => screen.getByRole('button', { name: /^Completed tasks/ });
const region = () => screen.getByRole('region', { name: /^Completed tasks/ });
const rowIds = () =>
  within(region())
    .getAllByRole('listitem')
    .map(row => row.dataset.taskId);
const checkbox = (id: number) =>
  screen.getByRole('checkbox', { name: `Done: Task ${id}` });

async function expand(count: number): Promise<void> {
  await screen.findByRole('button', { name: `Completed tasks, ${count}` });
  await userEvent.click(toggle());
}

function requestedPages(fetchMock: jest.Mock): number[] {
  return fetchMock.mock.calls.flatMap(([url]: [string]) => {
    const match = COMPLETED_URL.exec(url);
    return match ? [Number(match[1])] : [];
  });
}

interface HeldLastPage {
  readonly fetchMock: jest.Mock;
  readonly more: HTMLElement;
  readonly release: () => void;
}

/** 21 closed tasks, *Show 1 more* clicked, and page 2 held until released. */
async function clickShowMoreHoldingLastPage(): Promise<HeldLastPage> {
  let answerLastPage: (() => void) | undefined;
  const fetchMock = answerWith(page =>
    page === 1
      ? mockApiResponse(pageOf(closedTasks(21), 1))
      : new Promise<Response>(resolve => {
          answerLastPage = () =>
            resolve(mockApiResponse(pageOf(closedTasks(21), 2)));
        })
  );
  renderGroup();
  await expand(21);

  const more = screen.getByRole('button', { name: 'Show 1 more' });
  await userEvent.click(more);
  await waitFor(() => expect(more).toHaveAttribute('aria-disabled', 'true'));
  return { fetchMock, more, release: () => answerLastPage?.() };
}

/**
 * Opens a group whose first read fails, checks it says so without a count,
 * then presses *Try again* with `tasks` closed and waits for the alert to go.
 */
async function failThenTryAgain(
  tasks: readonly ListTaskReadResource[]
): Promise<HTMLElement> {
  let failing = true;
  answerWith(page =>
    failing ? serverError() : mockApiResponse(pageOf(tasks, page))
  );
  renderGroup();
  await userEvent.click(
    screen.getByRole('button', { name: 'Completed tasks' })
  );
  const alert = await within(region()).findByRole('alert');
  expect(alert).toHaveTextContent("Couldn't load the completed tasks.");
  expect(toggle()).toHaveTextContent(/^Completed$/);

  failing = false;
  await userEvent.click(
    within(alert).getByRole('button', { name: 'Try again' })
  );
  await waitFor(() => expect(alert).not.toBeInTheDocument());
  return alert;
}

describe('TaskListCompletedTasks', () => {
  it('starts collapsed, counting the closed tasks on its toggle', async () => {
    serve(() => closedTasks(3));
    renderGroup();

    const button = await screen.findByRole('button', {
      name: 'Completed tasks, 3',
    });
    expect(button).toHaveTextContent('Completed · 3');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button.closest('h2')).not.toBeNull();
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('opens onto the closed tasks in the order read, and closes again', async () => {
    const tasks = [closed(9), closed(4, TaskStatus.CANCELLED), closed(6)];
    serve(() => tasks);
    renderGroup();

    await expand(3);

    expect(toggle()).toHaveAttribute('aria-expanded', 'true');
    expect(rowIds()).toEqual(['9', '4', '6']);
    expect(
      within(screen.getByTestId('task-row-4')).getByText('Cancelled')
    ).toBeInTheDocument();

    await userEvent.click(toggle());
    expect(toggle()).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('is still drawn with nothing closed, and says so when opened', async () => {
    serve(() => []);
    renderGroup();

    await expand(0);

    expect(toggle()).toHaveTextContent('Completed · 0');
    expect(
      within(region()).getByText('No completed tasks yet.')
    ).toBeInTheDocument();
    expect(within(region()).queryByRole('list')).not.toBeInTheDocument();
  });

  describe('paging', () => {
    it('loads the last page, then moves focus to its first task', async () => {
      const fetchMock = serve(() => closedTasks(21));
      renderGroup();
      await expand(21);

      expect(rowIds()).toHaveLength(20);
      await userEvent.click(
        screen.getByRole('button', { name: 'Show 1 more' })
      );

      await waitFor(() => expect(rowIds()).toHaveLength(21));
      expect(rowIds()[20]).toBe('21');
      expect(requestedPages(fetchMock)).toEqual([1, 2]);
      expect(
        screen.queryByRole('button', { name: /^Show \d+ more$/ })
      ).not.toBeInTheDocument();
      expect(checkbox(21)).toHaveFocus();
    });

    it('keeps focus on the button while pages remain', async () => {
      serve(() => closedTasks(41));
      renderGroup();
      await expand(41);

      await userEvent.click(
        screen.getByRole('button', { name: 'Show 20 more' })
      );

      const next = await screen.findByRole('button', { name: 'Show 1 more' });
      expect(rowIds()).toHaveLength(40);
      expect(next).toHaveFocus();
    });

    it('is busy while a page is out, keeps focus, and sends nothing for a second click', async () => {
      const { fetchMock, more, release } = await clickShowMoreHoldingLastPage();
      expect(more).toHaveAttribute('aria-busy', 'true');
      expect(more).toHaveFocus();
      await userEvent.click(more);
      expect(requestedPages(fetchMock)).toEqual([1, 2]);

      await act(async () => release());
      await waitFor(() => expect(rowIds()).toHaveLength(21));
    });

    it('leaves focus where it was put when it moved away while the last page loaded', async () => {
      const { more, release } = await clickShowMoreHoldingLastPage();
      await userEvent.click(more);
      await userEvent.click(document.body);
      expect(document.body).toHaveFocus();

      await act(async () => release());

      await waitFor(() => expect(rowIds()).toHaveLength(21));
      expect(document.body).toHaveFocus();
    });

    it('counts from the latest page when the total grows between pages', async () => {
      const tasks = closedTasks(40);
      answerWith(page =>
        mockApiResponse(
          page === 1
            ? pageOf(tasks, 1)
            : {
                data: tasks.slice(20),
                meta: {
                  total_count: 41,
                  page_count: 3,
                  current_page: 2,
                  per_page: PAGE_SIZE,
                },
              }
        )
      );
      renderGroup();
      await expand(40);

      await userEvent.click(
        screen.getByRole('button', { name: 'Show 20 more' })
      );

      expect(
        await screen.findByRole('button', { name: 'Show 1 more' })
      ).toBeInTheDocument();
      expect(toggle()).toHaveAccessibleName('Completed tasks, 41');
    });

    it('offers more without a count when the total no longer adds up', async () => {
      answerWith(() =>
        mockApiResponse({
          data: closedTasks(20),
          meta: {
            total_count: 20,
            page_count: 2,
            current_page: 1,
            per_page: PAGE_SIZE,
          },
        })
      );
      renderGroup();
      await expand(20);

      expect(
        screen.getByRole('button', { name: 'Show more' })
      ).toBeInTheDocument();
    });

    it('keeps focus on the last task when the last page brings none', async () => {
      const tasks = closedTasks(21);
      answerWith(page =>
        mockApiResponse(
          page === 1 ? pageOf(tasks, 1) : pageOf(tasks.slice(0, 20), 2)
        )
      );
      renderGroup();
      await expand(21);

      await userEvent.click(
        screen.getByRole('button', { name: 'Show 1 more' })
      );

      await waitFor(() =>
        expect(
          screen.queryByRole('button', { name: /^Show \d+ more$/ })
        ).not.toBeInTheDocument()
      );
      expect(rowIds()).toHaveLength(20);
      expect(checkbox(20)).toHaveFocus();
    });

    it('keeps what loaded and offers the page again when it fails', async () => {
      answerWith(page =>
        page === 1 ? mockApiResponse(pageOf(closedTasks(21), 1)) : serverError()
      );
      renderGroup();
      await expand(21);

      await userEvent.click(
        screen.getByRole('button', { name: 'Show 1 more' })
      );

      expect(await within(region()).findByRole('alert')).toHaveTextContent(
        "Couldn't load more completed tasks."
      );
      expect(rowIds()).toHaveLength(20);
      expect(
        screen.getByRole('button', { name: 'Show 1 more' })
      ).not.toHaveAttribute('aria-disabled');
    });

    it('offers the page again when a status change cancels its read', async () => {
      answerWith(page =>
        page === 1
          ? mockApiResponse(pageOf(closedTasks(21), 1))
          : new Promise<Response>(() => {})
      );
      const queryClient = renderGroup();
      await expand(21);

      const more = screen.getByRole('button', { name: 'Show 1 more' });
      await userEvent.click(more);
      await waitFor(() =>
        expect(more).toHaveAttribute('aria-disabled', 'true')
      );

      await act(() => queryClient.cancelQueries({ queryKey: taskKeys.all }));

      await waitFor(() => expect(more).not.toHaveAttribute('aria-disabled'));
      expect(rowIds()).toHaveLength(20);
    });

    it('waits for a refetch in flight rather than paging over it', async () => {
      let current = closedTasks(21);
      let releaseRefetch: (() => void) | undefined;
      let reads = 0;
      const fetchMock = answerWith(page => {
        reads += 1;
        if (reads === 1) return mockApiResponse(pageOf(current, page));
        return new Promise<Response>(resolve => {
          releaseRefetch = () =>
            resolve(mockApiResponse(pageOf(current, page)));
        });
      });
      const queryClient = renderGroup();
      await expand(21);

      current = closedTasks(21).slice(1);
      void queryClient.invalidateQueries({ queryKey: taskKeys.onLists() });
      const more = screen.getByRole('button', { name: 'Show 1 more' });
      await waitFor(() =>
        expect(more).toHaveAttribute('aria-disabled', 'true')
      );
      await userEvent.click(more);
      expect(requestedPages(fetchMock)).toEqual([1, 1]);

      await act(async () => releaseRefetch?.());

      await waitFor(() =>
        expect(toggle()).toHaveAccessibleName('Completed tasks, 20')
      );
      expect(rowIds()).toHaveLength(20);
      expect(rowIds()[0]).toBe('2');
    });

    it('moves no focus later on account of a page that was not the last', async () => {
      let current = closedTasks(41);
      serve(() => current);
      const queryClient = renderGroup();
      await expand(41);
      await userEvent.click(
        screen.getByRole('button', { name: 'Show 20 more' })
      );
      await screen.findByRole('button', { name: 'Show 1 more' });

      (document.activeElement as HTMLElement).blur();
      current = closedTasks(21);
      await act(() =>
        queryClient.invalidateQueries({ queryKey: taskKeys.onLists() })
      );

      await waitFor(() => expect(rowIds()).toHaveLength(21));
      expect(document.body).toHaveFocus();
    });
  });

  describe('before the first page has answered', () => {
    it('shows no count, and a loading state when opened', async () => {
      answerWith(() => new Promise<Response>(() => {}));
      renderGroup();

      const button = screen.getByRole('button', { name: 'Completed tasks' });
      expect(button).toHaveTextContent(/^Completed$/);
      await userEvent.click(button);

      expect(
        within(region()).getByRole('status', {
          name: 'Loading completed tasks',
        })
      ).toBeInTheDocument();
    });

    it('shows no count after a failure, and recovers on Try again', async () => {
      const alert = await failThenTryAgain(closedTasks(2));

      expect(alert).not.toBeInTheDocument();
      await waitFor(() => expect(rowIds()).toEqual(['1', '2']));
      expect(toggle()).toHaveAccessibleName('Completed tasks, 2');
      expect(checkbox(1)).toHaveFocus();
    });

    it('hands focus to the toggle when Try again finds nothing closed', async () => {
      await failThenTryAgain([]);

      expect(
        await within(region()).findByText('No completed tasks yet.')
      ).toBeInTheDocument();
      expect(toggle()).toHaveFocus();
    });
  });

  describe('when a reopened task leaves the group', () => {
    async function reopen(
      before: readonly ListTaskReadResource[],
      id: number
    ): Promise<jest.Mock> {
      let current = before;
      const fetchMock = serve(() => current);
      renderGroup();
      await expand(before.length);

      current = before.filter(task => task.id !== String(id));
      await userEvent.click(checkbox(id));
      await waitFor(() =>
        expect(screen.queryByTestId(`task-row-${id}`)).not.toBeInTheDocument()
      );
      return fetchMock;
    }

    function patchBodies(fetchMock: jest.Mock): unknown[] {
      return fetchMock.mock.calls
        .filter(([, init]: [string, RequestInit?]) => init?.method === 'PATCH')
        .map(([url, init]: [string, RequestInit]) => ({
          url,
          attributes: (
            JSON.parse(String(init.body)) as {
              data: { attributes: unknown };
            }
          ).data.attributes,
        }));
    }

    it('moves focus to the task after it', async () => {
      const fetchMock = await reopen([closed(1), closed(2), closed(3)], 2);
      expect(checkbox(3)).toHaveFocus();
      expect(patchBodies(fetchMock)).toEqual([
        { url: '/api/tasks/2', attributes: { status: 'not_done' } },
      ]);
    });

    it('reopens a cancelled task directly, too', async () => {
      const fetchMock = await reopen(
        [closed(1), closed(2, TaskStatus.CANCELLED)],
        2
      );
      expect(patchBodies(fetchMock)).toEqual([
        { url: '/api/tasks/2', attributes: { status: 'not_done' } },
      ]);
    });

    it('moves focus to the new last task when it was last', async () => {
      await reopen([closed(1), closed(2)], 2);
      expect(checkbox(1)).toHaveFocus();
    });

    it('moves focus to the toggle when it was the only one', async () => {
      await reopen([closed(1)], 1);
      expect(toggle()).toHaveFocus();
      expect(toggle()).toHaveAccessibleName('Completed tasks, 0');
    });
  });

  describe('read-only, on an archived list', () => {
    it('shows its closed tasks with checkboxes that cannot be changed', async () => {
      serve(() => closedTasks(2));
      renderGroup({ readOnly: true });
      await expand(2);

      expect(checkbox(1)).toBeDisabled();
      expect(checkbox(1)).toBeChecked();
      expect(
        within(region()).queryByRole('button', { name: /^Edit:/ })
      ).not.toBeInTheDocument();
    });

    it('moves focus to the toggle after the last page, as no task can take it', async () => {
      serve(() => closedTasks(21));
      renderGroup({ readOnly: true });
      await expand(21);

      await userEvent.click(
        screen.getByRole('button', { name: 'Show 1 more' })
      );

      await waitFor(() => expect(rowIds()).toHaveLength(21));
      expect(toggle()).toHaveFocus();
    });
  });
});
