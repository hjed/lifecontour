/**
 * @jest-environment jsdom
 */

/**
 * A journal's lists: the one task payload whose resources are lists, with the
 * tasks nested inside them. It sits among the tasks on lists so that every
 * write reaching those reaches it too.
 */

import { act, renderHook, waitFor } from '@testing-library/react';
import {
  useJournalTaskLists,
  useMoveTaskToList,
  useReorderListTask,
} from '../list-tasks';
import { toast } from 'sonner';
import {
  useCreateJournalTaskList,
  useMoveTaskList,
  useUpdateTaskList,
} from '../task-lists';
import { taskKeys, useLinkTaskContact, useUpdateTask } from '../tasks';
import { QUERY_CLIENT_DEFAULT_OPTIONS } from '@/lib/query-client-options';
import { createQueryTestHarness, mockApiResponse } from '@/test-utils';
import {
  createMockJournalTaskList,
  createMockListTaskRead,
  createMockTaskList,
} from '@/test-utils/tasks';
import type { JournalTaskListsResponse } from '@/types/task-lists';
import { TaskStatus } from '@/types/tasks';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

type Client = ReturnType<typeof createQueryTestHarness>['queryClient'];

const key = taskKeys.listsOfJournal('42');

/** List 1 holding tasks 1 and 2: a list and a task share an id, as tables do. */
function journalLists(): JournalTaskListsResponse {
  return {
    data: [
      createMockJournalTaskList({
        id: '1',
        open_tasks: [
          createMockListTaskRead({ id: '1', overdue: true }),
          createMockListTaskRead({ id: '2' }),
        ],
        completed_task_count: 3,
      }),
    ],
    meta: { total: 1 },
  };
}

const cached = (queryClient: Client) =>
  queryClient.getQueryData<JournalTaskListsResponse>(key);

const cachedTask = (queryClient: Client, index: number) =>
  cached(queryClient)?.data[0].attributes.open_tasks[index].attributes;

function refusal(status: number, code: string): Response {
  return mockApiResponse(
    { errors: [{ status: String(status), code, detail: 'No.' }] },
    { status }
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  mockFetch.mockReset();
});

describe('useJournalTaskLists', () => {
  it("reads a journal's lists with their open tasks", async () => {
    const { wrapper } = createQueryTestHarness();
    mockFetch.mockResolvedValue(mockApiResponse(journalLists()));

    const { result } = renderHook(() => useJournalTaskLists('42'), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(journalLists()));
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/journals/42/task-lists',
      expect.objectContaining({ credentials: 'include' })
    );
  });

  it('reads nothing without a journal', () => {
    const { wrapper } = createQueryTestHarness();

    renderHook(() => useJournalTaskLists(''), { wrapper });

    expect(mockFetch).not.toHaveBeenCalled();
  });

  it('shows a refusal at once rather than retrying it', async () => {
    const { queryClient, wrapper } = createQueryTestHarness();
    queryClient.setDefaultOptions(QUERY_CLIENT_DEFAULT_OPTIONS);
    mockFetch.mockResolvedValue(refusal(404, 'JOURNAL_NOT_FOUND'));

    const { result } = renderHook(() => useJournalTaskLists('42'), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });
});

describe("ticking a task on a journal's list", () => {
  it('shows the task done at once, leaving the list that shares its id alone', async () => {
    const { queryClient, wrapper } = createQueryTestHarness();
    queryClient.setQueryData(key, journalLists());
    mockFetch.mockReturnValue(new Promise(() => undefined));

    const { result } = renderHook(() => useUpdateTask(), { wrapper });
    act(() => result.current.mutate({ taskId: '1', status: TaskStatus.DONE }));

    await waitFor(() =>
      expect(cachedTask(queryClient, 0)).toMatchObject({
        status: TaskStatus.DONE,
        overdue: false,
      })
    );
    expect(cachedTask(queryClient, 1)?.status).toBe(TaskStatus.NOT_DONE);
    expect(cached(queryClient)?.data[0].attributes).not.toHaveProperty(
      'status'
    );
  });

  it('puts the task back when the write fails', async () => {
    const { queryClient, wrapper } = createQueryTestHarness();
    queryClient.setQueryData(key, journalLists());
    mockFetch.mockResolvedValue(refusal(409, 'TASK_LIST_ARCHIVED'));

    const { result } = renderHook(() => useUpdateTask(), { wrapper });
    act(() => result.current.mutate({ taskId: '1', status: TaskStatus.DONE }));

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(cached(queryClient)).toEqual(journalLists());
  });
});

describe("a journal's lists are refreshed by", () => {
  /** Runs one write against cached journal lists, and expects them re-read. */
  async function expectRefreshed<TVariables>(
    useWrite: () => { mutateAsync: (input: TVariables) => Promise<unknown> },
    input: TVariables,
    answer: unknown
  ) {
    const { queryClient, wrapper } = createQueryTestHarness();
    queryClient.setQueryData(key, journalLists());
    mockFetch.mockResolvedValue(mockApiResponse(answer));

    const { result } = renderHook(useWrite, { wrapper });
    await act(() => result.current.mutateAsync(input));

    await waitFor(() =>
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
    );
  }

  const task = { data: createMockListTaskRead() };
  const list = { data: createMockTaskList() };
  const order = { data: [] };

  it('a status change', () =>
    expectRefreshed(
      useUpdateTask,
      { taskId: '1', status: TaskStatus.DONE },
      task
    ));

  it('a contact link', () =>
    expectRefreshed(useLinkTaskContact, { taskId: '1', contactId: '9' }, task));

  it('a task moving between lists', () =>
    expectRefreshed(useMoveTaskToList, { taskId: '1', taskListId: '5' }, task));

  it("a change to a list's journal", () =>
    expectRefreshed(
      useUpdateTaskList,
      { listId: '7', associated_journal_id: null },
      list
    ));

  it("a reorder of a list's tasks", () =>
    expectRefreshed(
      useReorderListTask,
      { taskId: '1', listId: '7', afterTaskId: null },
      order
    ));

  it('a list moving among the lists', () =>
    expectRefreshed(useMoveTaskList, { listId: '7', index: 0 }, order));
});

describe('a reordering that settles while a tick is out', () => {
  /** Ticks task 1 and leaves it pending, settles a reordering, then the tick. */
  async function expectTickKept<TVariables>(
    useReordering: () => {
      mutateAsync: (input: TVariables) => Promise<unknown>;
    },
    input: TVariables
  ) {
    const { queryClient, wrapper } = createQueryTestHarness();
    queryClient.setQueryData(key, journalLists());
    let answerTick: (response: Response) => void = () => undefined;
    mockFetch
      .mockReturnValueOnce(new Promise(resolve => (answerTick = resolve)))
      .mockResolvedValue(mockApiResponse({ data: [] }));
    const { result } = renderHook(
      () => ({ tick: useUpdateTask(), reorder: useReordering() }),
      { wrapper }
    );

    act(() =>
      result.current.tick.mutate({ taskId: '1', status: TaskStatus.DONE })
    );
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(1));
    await act(() => result.current.reorder.mutateAsync(input));

    expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false);
    expect(cachedTask(queryClient, 0)?.status).toBe(TaskStatus.DONE);

    await act(async () =>
      answerTick(mockApiResponse({ data: createMockListTaskRead() }))
    );
    await waitFor(() =>
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
    );
  }

  it("of a list's tasks leaves the tick shown until it settles", () =>
    expectTickKept(useReorderListTask, {
      taskId: '2',
      listId: '7',
      afterTaskId: null,
    }));

  it('of the lists leaves the tick shown until it settles', () =>
    expectTickKept(useMoveTaskList, { listId: '7', index: 0 }));
});

describe('useCreateJournalTaskList', () => {
  const NOT_LINKED =
    'The list was created, but could not be linked to this journal. Use “Link a list” to try again.';

  async function createWith(
    create: () => Promise<Response>,
    link: () => Promise<Response>
  ) {
    const { queryClient, wrapper } = createQueryTestHarness();
    queryClient.setQueryData(key, journalLists());
    mockFetch.mockImplementation((_, init) =>
      init?.method === 'POST' ? create() : link()
    );
    const { result } = renderHook(() => useCreateJournalTaskList(), {
      wrapper,
    });
    act(() =>
      result.current.mutate({ journalId: '42', name: 'Packing', icon: 'tent' })
    );
    await waitFor(() => expect(result.current.isPending).toBe(false));
    return { queryClient, result };
  }

  const created = () =>
    Promise.resolve(
      mockApiResponse({ data: createMockTaskList() }, { status: 201 })
    );

  const sent = () =>
    mockFetch.mock.calls.map(([url, init]) => [
      `${init?.method} ${String(url)}`,
      JSON.parse(String(init?.body)).data.attributes,
    ]);

  it('creates the list, links it and announces it once', async () => {
    const { queryClient } = await createWith(created, () =>
      Promise.resolve(
        mockApiResponse({
          data: createMockTaskList({ associated_journal_id: 42 }),
        })
      )
    );

    expect(sent()).toEqual([
      ['POST /api/task-lists', { name: 'Packing', icon: 'tent' }],
      ['PATCH /api/task-lists/7', { associated_journal_id: 42 }],
    ]);
    expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    expect(toast.success).toHaveBeenCalledTimes(1);
    expect(toast.success).toHaveBeenCalledWith('List created');
    expect(toast.error).not.toHaveBeenCalled();
  });

  it.each([
    [
      'is refused',
      () => Promise.resolve(refusal(404, 'TASK_LIST_JOURNAL_NOT_FOUND')),
    ],
    [
      'has its answer lost',
      () => Promise.reject(new TypeError('Failed to fetch')),
    ],
  ])('keeps the list and says so once when the link %s', async (_, link) => {
    const { queryClient, result } = await createWith(created, link);

    expect(result.current.isSuccess).toBe(true);
    // A lost answer may still have linked the list, so the journal is re-read.
    expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    expect(toast.success).not.toHaveBeenCalled();
    expect(jest.mocked(toast.error).mock.calls).toEqual([[NOT_LINKED]]);
  });

  it('links nothing when the list is refused', async () => {
    const { result } = await createWith(
      () => Promise.resolve(refusal(422, 'TASK_LIST_VALIDATION_ERROR')),
      created
    );

    expect(result.current.isError).toBe(true);
    expect(sent()).toHaveLength(1);
    expect(toast.error).toHaveBeenCalledTimes(1);
  });
});
