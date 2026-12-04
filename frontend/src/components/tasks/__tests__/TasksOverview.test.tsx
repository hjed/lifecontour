/**
 * @jest-environment jsdom
 *
 * The Tasks overview over a real `QueryClient`, with `fetch` routed by URL.
 * Both layouts render in Jest (no CSS), so each card is found by its test id.
 */

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { taskListKeys } from '@/lib/api/task-list-keys';
import { mockApiResponse } from '@/test-utils';
import { createMockAppRouter } from '@/test-utils/mock-router';
import {
  createMockListTaskRead,
  createMockTaskList,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import type {
  TaskListMoveResponse,
  TaskListSummaryResource,
  TaskListsResponse,
} from '@/types/task-lists';
import {
  TaskStatus,
  type ListTaskReadResource,
  type ListTasksResponse,
} from '@/types/tasks';
import { TasksOverview } from '../TasksOverview';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const mockPush = jest.fn();
const mockRouter = { ...createMockAppRouter(), push: mockPush };

jest.mock('next/navigation', () => ({
  useRouter: () => mockRouter,
}));

const LISTING_URL = '/api/task-lists?archived=active';
const ARCHIVED_URL = '/api/task-lists?archived=archived&page=1&limit=20';

const HOUSE = createMockTaskListSummary({
  id: '7',
  name: 'House',
  icon: 'house',
  open_task_count: 2,
});
const GROCERIES = createMockTaskListSummary({
  id: '8',
  name: 'Groceries',
  open_task_count: 1,
});

const GUTTERS = createMockListTaskRead({ id: '1', text: 'Clean the gutters' });
const PLUMBER = createMockListTaskRead({ id: '2', text: 'Book the plumber' });
const MILK = createMockListTaskRead({ id: '3', text: 'Oat milk' });

function listing(...lists: TaskListSummaryResource[]): TaskListsResponse {
  return { data: lists };
}

function openTasks(...rows: ListTaskReadResource[]): ListTasksResponse {
  return { data: rows, meta: { total: rows.length } };
}

function serverError(): Response {
  return mockApiResponse(
    { errors: [{ status: '500', detail: 'Boom' }] },
    { status: 500 }
  );
}

interface Answers {
  readonly listing: () => Response | Promise<Response>;
  readonly tasks?: Readonly<Record<string, () => Response>>;
  readonly post?: () => Response;
  readonly patch?: () => Response;
  readonly archived?: () => Response;
  readonly move?: (listId: string, body: unknown) => Promise<Response>;
}

/** Page 1 of the archived listing, counting `total` archived lists. */
function archivedCount(total: number): () => Response {
  return () =>
    mockApiResponse({
      data: [],
      meta: {
        total_count: total,
        page_count: Math.ceil(total / 20),
        current_page: 1,
        per_page: 20,
      },
    });
}

const DEFAULT_TASKS: Readonly<Record<string, () => Response>> = {
  '7': () => mockApiResponse(openTasks(GUTTERS, PLUMBER)),
  '8': () => mockApiResponse(openTasks(MILK)),
};

function answerWith(answers: Answers): jest.Mock {
  const tasks = answers.tasks ?? DEFAULT_TASKS;
  const fetchMock = jest.fn((url: string, init?: RequestInit) => {
    const moved = /^\/api\/task-lists\/(\d+)\/move$/.exec(url)?.[1];
    if (init?.method === 'POST' && moved) {
      const body: unknown = JSON.parse(String(init.body));
      return answers.move?.(moved, body) ?? Promise.resolve(serverError());
    }
    if (init?.method === 'POST' && url === '/api/task-lists') {
      return Promise.resolve(answers.post?.() ?? serverError());
    }
    if (init?.method === 'PATCH') {
      return Promise.resolve(answers.patch?.() ?? serverError());
    }
    if (url === LISTING_URL) return Promise.resolve(answers.listing());
    if (url === ARCHIVED_URL) {
      return Promise.resolve((answers.archived ?? archivedCount(0))());
    }
    const listId = /^\/api\/task-lists\/(\d+)\/tasks$/.exec(url)?.[1];
    const answer = listId ? tasks[listId] : undefined;
    if (answer) return Promise.resolve(answer());
    return Promise.reject(new Error(`Unexpected request: ${url}`));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function requestsTo(fetchMock: jest.Mock, url: string): number {
  return fetchMock.mock.calls.filter(([called]) => called === url).length;
}

/**
 * A list's tasks read retries a server failure whatever the client's default,
 * so the test client spends no time between attempts.
 */
function renderOverview(): QueryClient {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <TasksOverview />
    </QueryClientProvider>
  );
  return queryClient;
}

const listsRegion = () => screen.getByRole('list', { name: 'Lists' });
const headerNewList = () => screen.getByTestId('tasks-overview-new-list');
const phoneNewList = () => screen.getByTestId('tasks-overview-new-list-phone');

describe('TasksOverview', () => {
  beforeEach(() => mockPush.mockReset());

  it('holds a loading state until the lists arrive', async () => {
    answerWith({ listing: () => mockApiResponse(listing(HOUSE)) });
    renderOverview();

    expect(
      screen.getByRole('status', { name: 'Loading lists' })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 1, name: 'Tasks' })
    ).toBeInTheDocument();
    expect(await screen.findByTestId('task-list-card-7')).toBeInTheDocument();
    expect(
      screen.queryByRole('status', { name: 'Loading lists' })
    ).not.toBeInTheDocument();
  });

  it('reads only the active lists', async () => {
    const fetchMock = answerWith({
      listing: () => mockApiResponse(listing(HOUSE)),
    });
    renderOverview();

    await screen.findByTestId('task-list-card-7');
    expect(requestsTo(fetchMock, LISTING_URL)).toBe(1);
  });

  it('says the lists failed to load, and tries again on request', async () => {
    let answer = serverError;
    answerWith({ listing: () => answer() });
    renderOverview();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("Couldn't load your lists");

    answer = () => mockApiResponse(listing(HOUSE));
    await userEvent.click(
      within(alert).getByRole('button', { name: 'Try again' })
    );

    expect(await screen.findByTestId('task-list-card-7')).toBeInTheDocument();
  });

  it('keeps the lists it has when a refetch fails', async () => {
    let answer = () => mockApiResponse(listing(HOUSE));
    answerWith({ listing: () => answer() });
    const queryClient = renderOverview();
    await screen.findByTestId('task-list-card-7');

    answer = serverError;
    await queryClient
      .invalidateQueries({ queryKey: taskListKeys.listings() })
      .catch(() => undefined);

    expect(screen.getByTestId('task-list-card-7')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows each list in order, as a card and a phone row, under a summary', async () => {
    answerWith({ listing: () => mockApiResponse(listing(HOUSE, GROCERIES)) });
    renderOverview();

    await screen.findByTestId('task-list-card-7');
    const items = Array.from(listsRegion().children) as HTMLElement[];
    expect(items).toHaveLength(2);
    expect(
      within(items[0]).getByTestId('task-list-card-7')
    ).toBeInTheDocument();
    expect(
      within(items[0]).getByTestId('task-list-link-card-7')
    ).toBeInTheDocument();
    expect(
      within(items[1]).getByTestId('task-list-card-8')
    ).toBeInTheDocument();
    expect(
      within(items[1]).getByTestId('task-list-link-card-8')
    ).toBeInTheDocument();
    expect(screen.getByTestId('tasks-overview-summary')).toHaveTextContent(
      '2 lists · 3 open tasks'
    );
  });

  it("reads each list's tasks once, though two cards show them", async () => {
    const fetchMock = answerWith({
      listing: () => mockApiResponse(listing(HOUSE, GROCERIES)),
    });
    renderOverview();

    expect(
      await screen.findByRole('checkbox', { name: 'Done: Oat milk' })
    ).toBeInTheDocument();
    expect(requestsTo(fetchMock, '/api/task-lists/7/tasks')).toBe(1);
    expect(requestsTo(fetchMock, '/api/task-lists/8/tasks')).toBe(1);
  });

  it("keeps the other lists whole when one list's tasks fail", async () => {
    answerWith({
      listing: () => mockApiResponse(listing(HOUSE, GROCERIES)),
      tasks: { ...DEFAULT_TASKS, '7': serverError },
    });
    renderOverview();

    expect(
      await screen.findByRole('checkbox', { name: 'Done: Oat milk' })
    ).toBeInTheDocument();
    expect(
      await within(screen.getByTestId('task-list-card-7')).findByText(
        "Couldn't load this list's tasks."
      )
    ).toBeInTheDocument();
  });

  describe('with no lists', () => {
    it('invites the first list, as the one way to create one', async () => {
      answerWith({ listing: () => mockApiResponse(listing()) });
      renderOverview();

      expect(await screen.findByText('No lists yet')).toBeInTheDocument();
      expect(
        screen.queryByTestId('tasks-overview-new-list')
      ).not.toBeInTheDocument();
      expect(
        screen.queryByTestId('tasks-overview-new-list-phone')
      ).not.toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', { name: 'Create your first list' })
      );

      expect(screen.getByRole('dialog', { name: 'New list' })).toBeVisible();
      expect(screen.getByRole('textbox', { name: 'Name' })).toHaveFocus();
    });
  });

  it('creates a list from the header and goes to it', async () => {
    const fetchMock = answerWith({
      listing: () => mockApiResponse(listing(HOUSE)),
      post: () =>
        mockApiResponse(
          { data: createMockTaskList({ id: '12', name: 'Camping' }) },
          { status: 201 }
        ),
    });
    renderOverview();
    await screen.findByTestId('task-list-card-7');

    await userEvent.click(headerNewList());
    const dialog = screen.getByRole('dialog', { name: 'New list' });
    await userEvent.type(
      within(dialog).getByRole('textbox', { name: 'Name' }),
      'Camping'
    );
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Create list' })
    );

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/tasks/12'));
    const post = fetchMock.mock.calls.find(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST'
    );
    expect(JSON.parse(String((post?.[1] as RequestInit).body))).toEqual({
      data: { type: 'task-lists', attributes: { name: 'Camping' } },
    });
  });

  it("gives focus back to the phone's New list when the form is cancelled", async () => {
    answerWith({ listing: () => mockApiResponse(listing(HOUSE)) });
    renderOverview();
    await screen.findByTestId('task-list-card-7');

    await userEvent.click(phoneNewList());
    const dialog = screen.getByRole('dialog', { name: 'New list' });
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Cancel' })
    );

    await waitFor(() => expect(phoneNewList()).toHaveFocus());
    expect(mockPush).not.toHaveBeenCalled();
  });

  it('brings the summary up to date after a task is ticked', async () => {
    let houseCount = 2;
    let houseTasks = [GUTTERS, PLUMBER];
    answerWith({
      listing: () =>
        mockApiResponse(
          listing(
            createMockTaskListSummary({
              ...HOUSE.attributes,
              id: '7',
              open_task_count: houseCount,
            }),
            GROCERIES
          )
        ),
      tasks: {
        ...DEFAULT_TASKS,
        '7': () => mockApiResponse(openTasks(...houseTasks)),
      },
      patch: () => {
        houseCount = 1;
        houseTasks = [PLUMBER];
        return mockApiResponse({
          data: {
            ...GUTTERS,
            attributes: { ...GUTTERS.attributes, status: TaskStatus.DONE },
          },
        });
      },
    });
    renderOverview();

    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Done: Clean the gutters' })
    );

    await waitFor(() =>
      expect(screen.getByTestId('tasks-overview-summary')).toHaveTextContent(
        '2 lists · 2 open tasks'
      )
    );
  });

  describe('the archived lists link', () => {
    const archivedLink = (name: string | RegExp) =>
      screen.findByRole('link', { name });

    it('links to the archived lists, saying how many there are', async () => {
      answerWith({
        listing: () => mockApiResponse(listing(HOUSE)),
        archived: archivedCount(38),
      });
      renderOverview();

      expect(await archivedLink('Archived lists, 38')).toHaveAttribute(
        'href',
        '/tasks/archived'
      );
    });

    it('sits under the lists, after the phone’s New list', async () => {
      answerWith({
        listing: () => mockApiResponse(listing(HOUSE)),
        archived: archivedCount(2),
      });
      renderOverview();

      const link = await archivedLink('Archived lists, 2');
      expect(
        listsRegion().compareDocumentPosition(link) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      expect(
        phoneNewList().compareDocumentPosition(link) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });

    it('leaves the count out when it cannot be read', async () => {
      answerWith({
        listing: () => mockApiResponse(listing(HOUSE)),
        archived: serverError,
      });
      renderOverview();

      expect(await archivedLink('Archived lists')).toHaveAttribute(
        'href',
        '/tasks/archived'
      );
      await waitFor(() =>
        expect(
          screen.queryByRole('link', { name: /^Archived lists, / })
        ).not.toBeInTheDocument()
      );
    });

    it('leaves an old count out once a refresh of it fails', async () => {
      let archived = archivedCount(38);
      answerWith({
        listing: () => mockApiResponse(listing(HOUSE)),
        archived: () => archived(),
      });
      const queryClient = renderOverview();
      await archivedLink('Archived lists, 38');

      archived = serverError;
      await queryClient
        .invalidateQueries({ queryKey: taskListKeys.listings() })
        .catch(() => undefined);

      expect(await archivedLink('Archived lists')).toHaveAttribute(
        'href',
        '/tasks/archived'
      );
      expect(screen.queryByText('· 38')).not.toBeInTheDocument();
    });

    it('shows with no active lists too', async () => {
      answerWith({
        listing: () => mockApiResponse(listing()),
        archived: archivedCount(1),
      });
      renderOverview();

      expect(await screen.findByText('No lists yet')).toBeInTheDocument();
      expect(await archivedLink('Archived lists, 1')).toHaveAttribute(
        'href',
        '/tasks/archived'
      );
    });
  });

  describe('reordering', () => {
    const ERRANDS = createMockTaskListSummary({
      id: '9',
      name: 'Errands',
      open_task_count: 0,
    });
    const TASKS: Readonly<Record<string, () => Response>> = {
      ...DEFAULT_TASKS,
      '9': () => mockApiResponse(openTasks()),
    };
    const ITEM = { width: 300, height: 80, gap: 20 };

    /**
     * jsdom has no layout. Lays the list items out by their place in the DOM,
     * `columns` to a row, and gives their list the box around them, since
     * the drag is kept inside it.
     */
    let columns = 1;
    beforeEach(() => {
      columns = 1;
      jest
        .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
        .mockImplementation(function (this: HTMLElement) {
          if (this.matches('ul[aria-label="Lists"]')) {
            const rows = Math.ceil(this.children.length / columns);
            return DOMRect.fromRect({
              x: 0,
              y: 0,
              width: columns * (ITEM.width + ITEM.gap) - ITEM.gap,
              height: rows * (ITEM.height + ITEM.gap) - ITEM.gap,
            });
          }
          const list = this.parentElement;
          if (!list?.matches('ul[aria-label="Lists"]')) {
            return DOMRect.fromRect({ x: 0, y: 0, width: 0, height: 0 });
          }
          const place = Array.from(list.children).indexOf(this);
          return DOMRect.fromRect({
            x: (place % columns) * (ITEM.width + ITEM.gap),
            y: Math.floor(place / columns) * (ITEM.height + ITEM.gap),
            width: ITEM.width,
            height: ITEM.height,
          });
        });
    });
    afterEach(() => jest.restoreAllMocks());

    const handle = (name: string) =>
      screen.getByRole('button', { name: `Reorder ${name}` });
    /** The overview's own items, not the preview lists inside its cards. */
    const listItems = () =>
      within(listsRegion())
        .getAllByRole('listitem')
        .filter(item => item.parentElement === listsRegion());
    const listNames = () =>
      listItems().map(
        item =>
          within(item).getAllByRole('heading', { level: 2 })[0]?.textContent
      );
    const moveCalls = (fetchMock: jest.Mock) =>
      fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/move'));

    /** The move's answer: the active lists, in their new order. */
    function moveAnswer(...lists: TaskListSummaryResource[]): Response {
      const answer: TaskListMoveResponse = {
        data: lists.map((list, position) =>
          createMockTaskList({
            id: list.id,
            name: list.attributes.name,
            position,
          })
        ),
      };
      return mockApiResponse(answer);
    }

    function deferred() {
      let resolve: (response: Response) => void = () => undefined;
      const promise = new Promise<Response>(settle => {
        resolve = settle;
      });
      return { promise, resolve };
    }

    async function pickUp(name: string) {
      handle(name).focus();
      await userEvent.keyboard(' ');
      await screen.findByText(new RegExp(`^Grabbed ${name}, `));
    }

    async function step(key: string, said: string) {
      await userEvent.keyboard(key);
      await screen.findByText(said);
    }

    async function showThreeLists(move?: Answers['move']) {
      const fetchMock = answerWith({
        listing: () => mockApiResponse(listing(HOUSE, GROCERIES, ERRANDS)),
        tasks: TASKS,
        ...(move ? { move } : {}),
      });
      renderOverview();
      await screen.findByTestId('task-list-card-9');
      return fetchMock;
    }

    it('gives each list one handle to reorder it, leaving the list items plain', async () => {
      answerWith({
        listing: () => mockApiResponse(listing(HOUSE, GROCERIES)),
      });
      renderOverview();

      expect(
        await screen.findAllByRole('button', { name: /^Reorder / })
      ).toHaveLength(2);
      expect(handle('House')).toHaveAttribute(
        'aria-roledescription',
        'sortable'
      );
      expect(listItems()).toHaveLength(2);
      expect(
        listItems().filter(
          item => item.hasAttribute('role') || item.hasAttribute('tabindex')
        )
      ).toEqual([]);
    });

    it('offers no handle while there is only one list, and leaves it usable', async () => {
      answerWith({ listing: () => mockApiResponse(listing(HOUSE)) });
      renderOverview();

      await screen.findByTestId('task-list-card-7');
      expect(
        screen.queryByRole('button', { name: /^Reorder / })
      ).not.toBeInTheDocument();
      expect(screen.getByTestId('task-list-item-7')).not.toHaveAttribute(
        'data-disabled'
      );
    });

    it('moves a list down a column by keyboard, showing the new order at once', async () => {
      const answer = deferred();
      const moves: Array<{ listId: string; body: unknown }> = [];
      await showThreeLists((listId, body) => {
        moves.push({ listId, body });
        return answer.promise;
      });

      await pickUp('House');
      await step('{ArrowDown}', 'House, position 2 of 3.');
      await userEvent.keyboard(' ');

      expect(
        await screen.findByText('Dropped House at position 2 of 3.')
      ).toBeInTheDocument();
      await waitFor(() =>
        expect(moves).toEqual([
          {
            listId: '7',
            body: {
              data: { type: 'task-list-moves', attributes: { index: 1 } },
            },
          },
        ])
      );
      expect(listNames()).toEqual(['Groceries', 'House', 'Errands']);
      await waitFor(() => expect(handle('House')).toHaveFocus());

      answer.resolve(moveAnswer(GROCERIES, HOUSE, ERRANDS));
      await waitFor(() =>
        expect(listNames()).toEqual(['Groceries', 'House', 'Errands'])
      );
      expect(handle('House')).toHaveFocus();
    });

    it('moves a list across and down a grid by keyboard', async () => {
      const moves: unknown[] = [];
      await showThreeLists((_, body) => {
        moves.push(body);
        return new Promise(() => undefined);
      });
      columns = 2;

      await pickUp('House');
      await step('{ArrowRight}', 'House, position 2 of 3.');
      await step('{ArrowDown}', 'House, position 3 of 3.');
      await userEvent.keyboard(' ');

      await waitFor(() =>
        expect(moves).toEqual([
          { data: { type: 'task-list-moves', attributes: { index: 2 } } },
        ])
      );
      expect(listNames()).toEqual(['Groceries', 'Errands', 'House']);
    });

    it('leaves the order alone when the move is cancelled with Escape', async () => {
      const fetchMock = await showThreeLists();

      await pickUp('House');
      await step('{ArrowDown}', 'House, position 2 of 3.');
      await userEvent.keyboard('{Escape}');

      expect(
        await screen.findByText('Cancelled. House is back at position 1 of 3.')
      ).toBeInTheDocument();
      expect(listNames()).toEqual(['House', 'Groceries', 'Errands']);
      expect(moveCalls(fetchMock)).toHaveLength(0);
    });

    it('drops the list where it is on Tab', async () => {
      const fetchMock = await showThreeLists(
        () => new Promise(() => undefined)
      );

      await pickUp('House');
      await step('{ArrowDown}', 'House, position 2 of 3.');
      await userEvent.keyboard('{Tab}');

      expect(
        await screen.findByText('Dropped House at position 2 of 3.')
      ).toBeInTheDocument();
      await waitFor(() => expect(moveCalls(fetchMock)).toHaveLength(1));
      expect(listNames()).toEqual(['Groceries', 'House', 'Errands']);
    });

    it('still names its own place after the lists are re-read mid-drag', async () => {
      let reads = 0;
      answerWith({
        listing: () => {
          reads += 1;
          const house = createMockTaskListSummary({
            ...HOUSE.attributes,
            id: HOUSE.id,
            open_task_count: reads,
          });
          return mockApiResponse(listing(house, GROCERIES, ERRANDS));
        },
        tasks: TASKS,
      });
      const queryClient = renderOverview();
      await screen.findByTestId('task-list-card-9');

      await pickUp('House');
      await step('{ArrowDown}', 'House, position 2 of 3.');
      await act(() =>
        queryClient.refetchQueries({ queryKey: taskListKeys.listings() })
      );
      expect(reads).toBe(2);
      await step('{ArrowUp}', 'House, position 1 of 3.');
      await userEvent.keyboard('{Escape}');
    });

    it('puts the order back when a move fails, and moves again', async () => {
      const failure = deferred();
      const moves: string[] = [];
      await showThreeLists(listId => {
        moves.push(listId);
        return moves.length === 1
          ? failure.promise
          : Promise.resolve(moveAnswer(GROCERIES, HOUSE, ERRANDS));
      });

      await pickUp('House');
      await step('{ArrowDown}', 'House, position 2 of 3.');
      await userEvent.keyboard(' ');
      await waitFor(() => expect(moves).toEqual(['7']));
      expect(listNames()).toEqual(['Groceries', 'House', 'Errands']);

      failure.resolve(serverError());
      await waitFor(() =>
        expect(listNames()).toEqual(['House', 'Groceries', 'Errands'])
      );

      await pickUp('House');
      await step('{ArrowDown}', 'House, position 2 of 3.');
      await userEvent.keyboard(' ');

      await waitFor(() => expect(moves).toEqual(['7', '7']));
      await waitFor(() =>
        expect(listNames()).toEqual(['Groceries', 'House', 'Errands'])
      );
    });
  });
});
