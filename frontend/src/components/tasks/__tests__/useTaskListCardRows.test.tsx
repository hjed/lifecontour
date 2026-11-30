/**
 * @jest-environment jsdom
 */

import { renderHook, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { taskKeys } from '@/lib/api/tasks';
import { mockApiResponse } from '@/test-utils';
import {
  createMockListTaskRead,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import {
  TaskStatus,
  type ListTaskReadResource,
  type ListTasksResponse,
} from '@/types/tasks';
import { useTaskListCardRows } from '../useTaskListCardRows';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const HOUSE = createMockTaskListSummary({
  id: '7',
  name: 'House',
  open_task_count: 4,
});

function openTasks(...tasks: ListTaskReadResource[]): ListTasksResponse {
  return { data: tasks, meta: { total: tasks.length } };
}

function answerTasksWith(answer: () => Promise<Response>): jest.Mock {
  const fetchMock = jest.fn((url: string) =>
    url === '/api/task-lists/7/tasks'
      ? answer()
      : Promise.reject(new Error(`Unexpected request: ${url}`))
  );
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function failure(status: number, code?: string): Response {
  return mockApiResponse(
    { errors: [{ status: String(status), code, detail: 'Refused' }] },
    { status }
  );
}

function renderRows() {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => useTaskListCardRows(HOUSE), { wrapper });
  return { ...hook, queryClient };
}

describe('useTaskListCardRows', () => {
  it("counts from the listing's open_task_count while the rows load", () => {
    answerTasksWith(() => new Promise<Response>(() => {}));

    const { result } = renderRows();

    expect(result.current).toEqual({ state: 'loading', openCount: 4 });
  });

  it('counts every open row it read, not only the ones a card shows', async () => {
    const tasks = ['1', '2', '3', '4', '5'].map(id =>
      createMockListTaskRead({ id, text: `Task ${id}` })
    );
    answerTasksWith(() =>
      Promise.resolve(mockApiResponse(openTasks(...tasks)))
    );

    const { result } = renderRows();

    await waitFor(() => expect(result.current.state).toBe('ready'));
    expect(result.current).toEqual({
      state: 'ready',
      rows: tasks,
      openCount: 5,
      overdueCount: 0,
    });
  });

  it('counts the overdue open rows', async () => {
    answerTasksWith(() =>
      Promise.resolve(
        mockApiResponse(
          openTasks(
            createMockListTaskRead({ id: '1', overdue: true }),
            createMockListTaskRead({ id: '2' }),
            createMockListTaskRead({ id: '3', overdue: true })
          )
        )
      )
    );

    const { result } = renderRows();

    await waitFor(() => expect(result.current.state).toBe('ready'));
    expect(result.current).toMatchObject({ openCount: 3, overdueCount: 2 });
  });

  it('stops counting a row ticked done before the refetch drops it', async () => {
    const gutters = createMockListTaskRead({ id: '1', overdue: true });
    const plumber = createMockListTaskRead({ id: '2' });
    answerTasksWith(() =>
      Promise.resolve(mockApiResponse(openTasks(gutters, plumber)))
    );
    const { result, queryClient } = renderRows();
    await waitFor(() => expect(result.current.state).toBe('ready'));

    queryClient.setQueryData(
      taskKeys.openOnList('7'),
      openTasks(
        {
          ...gutters,
          attributes: { ...gutters.attributes, status: TaskStatus.DONE },
        },
        plumber
      )
    );

    await waitFor(() =>
      expect(result.current).toMatchObject({ openCount: 1, overdueCount: 0 })
    );
  });

  it("falls back to the listing's count when the rows cannot be read", async () => {
    answerTasksWith(() => Promise.resolve(failure(500)));

    const { result } = renderRows();

    await waitFor(() =>
      expect(result.current).toEqual({ state: 'failed', openCount: 4 })
    );
  });

  it('reports the list gone when it was deleted after the listing', async () => {
    const fetchMock = answerTasksWith(() =>
      Promise.resolve(failure(404, 'TASK_LIST_NOT_FOUND'))
    );

    const { result } = renderRows();

    await waitFor(() => expect(result.current).toEqual({ state: 'gone' }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
