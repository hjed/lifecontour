/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { taskListKeys } from '@/lib/api/task-list-keys';
import { taskKeys } from '@/lib/api/tasks';
import {
  createMockListTaskRead,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import type { TaskListResponse } from '@/types/task-lists';
import {
  TaskStatus,
  type CompletedListTasksResponse,
  type ListTaskReadResource,
  type ListTasksResponse,
} from '@/types/tasks';
import { TaskListPage } from '../TaskListPage';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'UTC',
}));

const HOUSE: TaskListResponse = {
  data: {
    type: 'task-lists',
    id: '7',
    attributes: {
      name: 'House',
      icon: 'house',
      position: 0,
      archived: false,
      archived_at: null,
      associated_journal_id: null,
      associated_journal: null,
      created_at: '2026-11-20T00:00:00Z',
      updated_at: '2026-11-20T00:00:00Z',
    },
  },
};

const ARCHIVED_HOUSE: TaskListResponse = {
  data: {
    ...HOUSE.data,
    attributes: {
      ...HOUSE.data.attributes,
      archived: true,
      archived_at: '2026-10-02T03:00:00Z',
    },
  },
};

const CLUB_MEETING = {
  id: 12,
  title: 'Club meeting',
  date: '2026-11-18',
  cancelled: false,
};

function linked(list: TaskListResponse): TaskListResponse {
  return {
    data: {
      ...list.data,
      attributes: {
        ...list.data.attributes,
        associated_journal_id: CLUB_MEETING.id,
        associated_journal: CLUB_MEETING,
      },
    },
  };
}

const GUTTERS = createMockListTaskRead({ id: '1', text: 'Clean the gutters' });
const PLUMBER = createMockListTaskRead({ id: '2', text: 'Book the plumber' });

function openTasks(...tasks: ListTaskReadResource[]): ListTasksResponse {
  return { data: tasks, meta: { total: tasks.length } };
}

function notFound(): Response {
  return mockApiResponse(
    {
      errors: [
        {
          status: '404',
          code: 'TASK_LIST_NOT_FOUND',
          detail: 'Task list not found',
        },
      ],
    },
    { status: 404 }
  );
}

interface Answers {
  readonly list: () => Response;
  readonly openTasks: () => Response;
  readonly completed?: () => Response;
  readonly patch?: () => Promise<Response>;
  readonly unarchive?: () => Response | Promise<Response>;
  /** A move or removal from the task details panel, by its path. */
  readonly post?: (url: string) => Promise<Response>;
}

function completedTasks(
  ...tasks: ListTaskReadResource[]
): CompletedListTasksResponse {
  return {
    data: tasks,
    meta: {
      total_count: tasks.length,
      page_count: tasks.length === 0 ? 0 : 1,
      current_page: 1,
      per_page: 20,
    },
  };
}

function serverError(): Response {
  return mockApiResponse(
    { errors: [{ status: '500', detail: 'Boom' }] },
    { status: 500 }
  );
}

function answerWith(answers: Answers): jest.Mock {
  const fetchMock = jest.fn((url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') {
      return answers.patch?.() ?? Promise.resolve(mockApiResponse({}));
    }
    if (init?.method === 'POST' && url === '/api/task-lists/7/unarchive') {
      return Promise.resolve(answers.unarchive?.() ?? serverError());
    }
    if (init?.method === 'POST' && answers.post) return answers.post(url);
    if (url === '/api/task-lists/7') return Promise.resolve(answers.list());
    if (url === '/api/task-lists/7/tasks') {
      return Promise.resolve(answers.openTasks());
    }
    if (url === '/api/task-lists/7/tasks/completed?page=1&limit=20') {
      return Promise.resolve(
        answers.completed?.() ?? mockApiResponse(completedTasks())
      );
    }
    if (url.includes('/api/user-settings')) {
      return Promise.resolve(
        mockApiResponse({ data: { attributes: { timezone: 'UTC' } } })
      );
    }
    if (url.startsWith('/api/search/contacts')) {
      return Promise.resolve(
        mockApiResponse({
          data: [
            {
              type: 'contacts',
              id: '9',
              attributes: { first_name: 'Ada', last_name: 'Lovelace' },
            },
          ],
        })
      );
    }
    if (url.startsWith('/api/task-lists?')) {
      return Promise.resolve(
        mockApiResponse({
          data: [
            createMockTaskListSummary({ id: '7', name: 'House' }),
            createMockTaskListSummary({ id: '8', name: 'Groceries' }),
          ],
        })
      );
    }
    return Promise.reject(new Error(`Unexpected request: ${url}`));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

/**
 * The list reads retry a server failure whatever the client's default, so the
 * test client spends no time between attempts.
 */
function renderPage(rawId = '7'): QueryClient {
  const queryClient = createTestQueryClient();
  queryClient.setDefaultOptions({
    ...queryClient.getDefaultOptions(),
    queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <TaskListPage rawId={rawId} />
    </QueryClientProvider>
  );
  return queryClient;
}

describe('TaskListPage', () => {
  it('holds a loading skeleton until the list and its tasks arrive', async () => {
    answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(openTasks(GUTTERS)),
    });

    renderPage();

    expect(
      screen.getByRole('status', { name: 'Loading list' })
    ).toHaveAttribute('aria-busy', 'true');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'House' })
    ).toBeInTheDocument();
    expect(screen.queryByTestId('task-list-loading')).not.toBeInTheDocument();
  });

  it('shows the breadcrumb, header and open tasks in order', async () => {
    answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(openTasks(PLUMBER, GUTTERS)),
    });

    renderPage();

    const nav = await screen.findByRole('navigation', { name: 'Breadcrumb' });
    expect(within(nav).getByText('House')).toHaveAttribute(
      'aria-current',
      'page'
    );
    expect(screen.getByTestId('task-list-summary')).toHaveTextContent('2 open');
    const region = screen.getByRole('region', { name: 'Open tasks' });
    expect(
      within(region)
        .getAllByRole('checkbox')
        .map(box => box.getAttribute('aria-label'))
    ).toEqual(['Done: Book the plumber', 'Done: Clean the gutters']);
  });

  it('says the list is not found for an id that cannot be one, without asking', () => {
    const fetchMock = answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(openTasks()),
    });

    renderPage('abc');

    expect(
      screen.getByRole('heading', { level: 1, name: 'List not found' })
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go home' })).toHaveAttribute(
      'href',
      '/'
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('says the list is not found when the server refuses it', async () => {
    answerWith({ list: notFound, openTasks: notFound });

    renderPage();

    expect(
      await screen.findByRole('heading', { level: 1, name: 'List not found' })
    ).toBeInTheDocument();
  });

  it('says the list is not found when only its tasks are refused', async () => {
    answerWith({ list: () => mockApiResponse(HOUSE), openTasks: notFound });

    renderPage();

    expect(
      await screen.findByRole('heading', { level: 1, name: 'List not found' })
    ).toBeInTheDocument();
  });

  it('shows a rename from its header in the heading and the breadcrumb', async () => {
    const fetchMock = answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(openTasks()),
      patch: () =>
        Promise.resolve(
          mockApiResponse({
            data: {
              ...HOUSE.data,
              attributes: { ...HOUSE.data.attributes, name: 'Our house' },
            },
          })
        ),
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { level: 1, name: 'House' });

    await user.click(screen.getByRole('button', { name: 'List actions' }));
    await user.click(await screen.findByRole('menuitem', { name: 'Rename' }));
    const name = await screen.findByRole('textbox', { name: 'Name' });
    await user.clear(name);
    await user.type(name, 'Our house{Enter}');

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Our house' })
    ).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(nav).getByText('Our house')).toHaveAttribute(
      'aria-current',
      'page'
    );
    expect(
      fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    ).toHaveLength(1);
  });

  it('says the list is not found once it is deleted while open', async () => {
    let gone = false;
    answerWith({
      list: () => (gone ? notFound() : mockApiResponse(HOUSE)),
      openTasks: () => (gone ? notFound() : mockApiResponse(openTasks())),
    });
    const queryClient = renderPage();
    await screen.findByRole('heading', { level: 1, name: 'House' });

    gone = true;
    await queryClient.invalidateQueries({ queryKey: taskListKeys.detail('7') });

    expect(
      await screen.findByRole('heading', { level: 1, name: 'List not found' })
    ).toBeInTheDocument();
  });

  it('keeps showing the list when a refetch fails for another reason', async () => {
    let failing = false;
    answerWith({
      list: () => (failing ? serverError() : mockApiResponse(HOUSE)),
      openTasks: () =>
        failing ? serverError() : mockApiResponse(openTasks(GUTTERS)),
    });
    const queryClient = renderPage();
    await screen.findByRole('heading', { level: 1, name: 'House' });

    failing = true;
    await queryClient.invalidateQueries({ queryKey: taskKeys.openOnList('7') });

    await waitFor(() =>
      expect(queryClient.getQueryState(taskKeys.openOnList('7'))?.status).toBe(
        'error'
      )
    );
    expect(
      screen.getByRole('checkbox', { name: 'Done: Clean the gutters' })
    ).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('reports any other failure once its retries are spent', async () => {
    const fetchMock = answerWith({
      list: serverError,
      openTasks: () => mockApiResponse(openTasks()),
    });

    renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Couldn't load this list"
    );
    expect(screen.queryByText('List not found')).not.toBeInTheDocument();
    const listReads = fetchMock.mock.calls.filter(
      ([url]) => url === '/api/task-lists/7'
    );
    expect(listReads).toHaveLength(4);
  });

  it('completes a task in place: the count drops at once and the row leaves on refetch', async () => {
    let tasksAnswer = openTasks(PLUMBER, GUTTERS);
    let answerPatch: () => void = () => undefined;
    answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(tasksAnswer),
      patch: () =>
        new Promise<Response>(resolve => {
          answerPatch = () => {
            tasksAnswer = openTasks(GUTTERS);
            resolve(
              mockApiResponse({
                data: {
                  ...PLUMBER,
                  attributes: {
                    ...PLUMBER.attributes,
                    status: TaskStatus.DONE,
                  },
                },
              })
            );
          };
        }),
    });
    renderPage();
    const checkbox = await screen.findByRole('checkbox', {
      name: 'Done: Book the plumber',
    });

    await userEvent.click(checkbox);

    expect(checkbox).toBeChecked();
    expect(screen.getByTestId('task-list-summary')).toHaveTextContent('1 open');

    answerPatch();

    await waitFor(() =>
      expect(
        screen.queryByRole('checkbox', { name: 'Done: Book the plumber' })
      ).not.toBeInTheDocument()
    );
    expect(
      screen.getByRole('checkbox', { name: 'Done: Clean the gutters' })
    ).toBeInTheDocument();
  });

  /** Open Clean the gutters' details and its List options. */
  async function openGuttersListOptions(
    user: ReturnType<typeof userEvent.setup>
  ) {
    await user.click(
      await screen.findByRole('button', {
        name: 'Task details: Clean the gutters',
      })
    );
    const panel = screen.getByRole('dialog', { name: 'Task' });
    const list = within(panel).getByRole('combobox', { name: 'List' });
    await waitFor(() => expect(list).toBeEnabled());
    await user.click(list);
    return panel;
  }

  it('still moves a task cancelled from its details after its row has left the list', async () => {
    let tasksAnswer = openTasks(GUTTERS, PLUMBER);
    let answerMove: () => void = () => undefined;
    const moves: string[] = [];
    answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(tasksAnswer),
      patch: () => {
        tasksAnswer = openTasks(PLUMBER);
        return Promise.resolve(
          mockApiResponse({
            data: {
              ...GUTTERS,
              attributes: {
                ...GUTTERS.attributes,
                status: TaskStatus.CANCELLED,
              },
            },
          })
        );
      },
      post: url => {
        moves.push(url);
        return new Promise<Response>(resolve => {
          answerMove = () => resolve(mockApiResponse({ data: GUTTERS }));
        });
      },
    });
    const user = userEvent.setup();
    const queryClient = renderPage();

    const panel = await openGuttersListOptions(user);
    await user.click(screen.getByRole('option', { name: 'Groceries' }));
    await user.click(
      within(panel).getByRole('button', { name: 'Cancel task' })
    );

    await waitFor(() => expect(moves).toEqual(['/api/tasks/1/move']));
    await waitFor(() =>
      expect(screen.queryByTestId('task-row-1')).not.toBeInTheDocument()
    );
    answerMove();

    await waitFor(() =>
      expect(
        queryClient
          .getMutationCache()
          .getAll()
          .map(mutation => mutation.state.status)
      ).toEqual(['success', 'success'])
    );
    expect(screen.getByTestId('task-row-2')).toContainElement(
      document.activeElement as HTMLElement
    );
  });

  it('links a contact chosen with Cancel task before the row leaves the list', async () => {
    let tasksAnswer = openTasks(GUTTERS, PLUMBER);
    const writes: string[] = [];
    answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(tasksAnswer),
      patch: () => {
        writes.push('PATCH');
        tasksAnswer = openTasks(PLUMBER);
        return Promise.resolve(
          mockApiResponse({
            data: {
              ...GUTTERS,
              attributes: {
                ...GUTTERS.attributes,
                status: TaskStatus.CANCELLED,
              },
            },
          })
        );
      },
      post: url => {
        writes.push(url);
        return Promise.resolve(mockApiResponse(null, { status: 204 }));
      },
    });
    const user = userEvent.setup();
    renderPage();

    await user.click(
      await screen.findByRole('button', {
        name: 'Task details: Clean the gutters',
      })
    );
    const panel = screen.getByRole('dialog', { name: 'Task' });
    await user.type(within(panel).getByLabelText('Contacts (optional)'), 'Ada');
    await user.click(
      await screen.findByRole('button', { name: /Ada Lovelace/ })
    );
    await user.click(
      within(panel).getByRole('button', { name: 'Cancel task' })
    );

    await waitFor(() =>
      expect(screen.queryByTestId('task-row-1')).not.toBeInTheDocument()
    );
    expect(writes).toEqual(['/api/tasks/1/relationships/contacts', 'PATCH']);
  });

  it('hands focus to the next row once a task is taken off the list from its details', async () => {
    const removals: string[] = [];
    const journal = {
      id: 5,
      title: 'Hut trip',
      date: '2030-03-02',
      cancelled: false,
    };
    const removable = createMockListTaskRead({
      id: '1',
      text: 'Clean the gutters',
      creating_journal_id: 3,
      creating_journal: { ...journal, id: 3, title: 'Planning' },
      due_journal_id: 5,
      due_journal: journal,
    });
    let tasksAnswer = openTasks(removable, PLUMBER);
    answerWith({
      list: () => mockApiResponse(HOUSE),
      openTasks: () => mockApiResponse(tasksAnswer),
      post: url => {
        removals.push(url);
        tasksAnswer = openTasks(PLUMBER);
        return Promise.resolve(
          mockApiResponse({
            data: {
              ...removable,
              attributes: {
                ...removable.attributes,
                task_list_id: null,
                task_list: null,
              },
            },
          })
        );
      },
    });
    const user = userEvent.setup();
    renderPage();

    const panel = await openGuttersListOptions(user);
    await user.click(
      screen.getByRole('option', { name: 'No list (journal task)' })
    );
    await user.click(within(panel).getByRole('button', { name: 'Save' }));
    await user.click(
      within(
        screen.getByRole('alertdialog', { name: 'Remove from its list?' })
      ).getByRole('button', { name: 'Remove from list' })
    );

    await waitFor(() =>
      expect(removals).toEqual(['/api/tasks/1/remove-from-list'])
    );
    await waitFor(() =>
      expect(screen.queryByTestId('task-row-1')).not.toBeInTheDocument()
    );
    await waitFor(() =>
      expect(screen.getByTestId('task-row-2')).toContainElement(
        document.activeElement as HTMLElement
      )
    );
  });

  describe('its associated journal', () => {
    it('links the journal from the header', async () => {
      answerWith({
        list: () => mockApiResponse(linked(HOUSE)),
        openTasks: () => mockApiResponse(openTasks()),
      });

      renderPage();

      expect(
        await screen.findByRole('link', { name: 'Club meeting · Wed 18 Nov' })
      ).toHaveAttribute('href', '/journals/12');
    });

    it('drops the link once a journal write re-reads the list without it', async () => {
      let journalDeleted = false;
      answerWith({
        list: () => mockApiResponse(journalDeleted ? HOUSE : linked(HOUSE)),
        openTasks: () => mockApiResponse(openTasks()),
      });
      const queryClient = renderPage();
      await screen.findByRole('link', { name: 'Club meeting · Wed 18 Nov' });

      journalDeleted = true;
      await queryClient.invalidateQueries({ queryKey: taskListKeys.all });

      await waitFor(() => {
        expect(
          screen.queryByRole('link', { name: /Club meeting/ })
        ).not.toBeInTheDocument();
      });
      expect(screen.getByText('Not linked to a journal')).toBeInTheDocument();
    });

    it('still links it from an archived list, which offers History alone', async () => {
      answerWith({
        list: () => mockApiResponse(linked(ARCHIVED_HOUSE)),
        openTasks: () => mockApiResponse(openTasks()),
      });

      renderPage();

      expect(
        await screen.findByRole('link', { name: 'Club meeting · Wed 18 Nov' })
      ).toBeInTheDocument();
      await userEvent.click(
        screen.getByRole('button', { name: 'List actions' })
      );
      await screen.findByRole('menu');
      expect(
        screen.getAllByRole('menuitem').map(item => item.textContent?.trim())
      ).toEqual(['History']);
    });
  });

  describe('with its Completed group', () => {
    const PAINTED = createMockListTaskRead({
      id: '3',
      text: 'Paint the fence',
      status: TaskStatus.DONE,
    });
    const completedToggle = (count: number) =>
      screen.findByRole('button', { name: `Completed tasks, ${count}` });

    it('sits under the open tasks, even on a list whose tasks are all closed', async () => {
      answerWith({
        list: () => mockApiResponse(HOUSE),
        openTasks: () => mockApiResponse(openTasks()),
        completed: () => mockApiResponse(completedTasks(PAINTED)),
      });
      renderPage();

      const toggle = await completedToggle(1);
      const open = screen.getByRole('region', { name: 'Open tasks' });
      expect(
        within(open).getByText('No open tasks on this list')
      ).toBeInTheDocument();
      expect(
        open.compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });

    it('takes in a task completed on the list once the write is answered', async () => {
      let open = openTasks(PLUMBER, GUTTERS);
      let closed = completedTasks();
      answerWith({
        list: () => mockApiResponse(HOUSE),
        openTasks: () => mockApiResponse(open),
        completed: () => mockApiResponse(closed),
        patch: () => {
          open = openTasks(GUTTERS);
          closed = completedTasks({
            ...PLUMBER,
            attributes: { ...PLUMBER.attributes, status: TaskStatus.DONE },
          });
          return Promise.resolve(mockApiResponse({ data: PLUMBER }));
        },
      });
      renderPage();
      await userEvent.click(await completedToggle(0));

      await userEvent.click(
        within(screen.getByRole('region', { name: 'Open tasks' })).getByRole(
          'checkbox',
          { name: 'Done: Book the plumber' }
        )
      );

      await completedToggle(1);
      const group = screen.getByRole('region', { name: /^Completed tasks/ });
      expect(
        within(group).getByRole('checkbox', { name: 'Done: Book the plumber' })
      ).toBeChecked();
      expect(
        within(screen.getByRole('region', { name: 'Open tasks' })).queryByRole(
          'checkbox',
          { name: 'Done: Book the plumber' }
        )
      ).not.toBeInTheDocument();
    });

    it('hands a reopened task back to the open tasks once the write is answered', async () => {
      let open = openTasks(GUTTERS);
      let closed = completedTasks(PAINTED);
      answerWith({
        list: () => mockApiResponse(HOUSE),
        openTasks: () => mockApiResponse(open),
        completed: () => mockApiResponse(closed),
        patch: () => {
          const reopened = {
            ...PAINTED,
            attributes: { ...PAINTED.attributes, status: TaskStatus.NOT_DONE },
          };
          open = openTasks(reopened, GUTTERS);
          closed = completedTasks();
          return Promise.resolve(mockApiResponse({ data: reopened }));
        },
      });
      renderPage();
      await userEvent.click(await completedToggle(1));
      expect(screen.getByTestId('task-list-summary')).toHaveTextContent(
        '1 open'
      );

      await userEvent.click(
        screen.getByRole('checkbox', { name: 'Done: Paint the fence' })
      );

      await completedToggle(0);
      expect(
        within(screen.getByRole('region', { name: 'Open tasks' })).getByRole(
          'checkbox',
          { name: 'Done: Paint the fence' }
        )
      ).not.toBeChecked();
      expect(screen.getByTestId('task-list-summary')).toHaveTextContent(
        '2 open'
      );
    });
  });

  describe('an archived list', () => {
    const DONE_FENCE = createMockListTaskRead({
      id: '3',
      text: 'Paint the fence',
      status: TaskStatus.DONE,
    });

    function answerArchived(): jest.Mock {
      let archived = true;
      return answerWith({
        list: () => mockApiResponse(archived ? ARCHIVED_HOUSE : HOUSE),
        openTasks: () => mockApiResponse(openTasks(GUTTERS)),
        completed: () => mockApiResponse(completedTasks(DONE_FENCE)),
        unarchive: () => {
          archived = false;
          return mockApiResponse(HOUSE);
        },
      });
    }

    /** Open List actions and read its items, archived or not. */
    async function listActionItems(): Promise<(string | undefined)[]> {
      await userEvent.click(
        await screen.findByRole('button', { name: 'List actions' })
      );
      await screen.findByRole('menu');
      return screen
        .getAllByRole('menuitem')
        .map(item => item.textContent?.trim());
    }

    async function expandCompleted(): Promise<void> {
      await userEvent.click(
        await screen.findByRole('button', { name: 'Completed tasks, 1' })
      );
    }

    it('opens read-only, saying why', async () => {
      answerArchived();
      renderPage();

      expect(
        await screen.findByTestId('task-list-archived-notice')
      ).toHaveTextContent('Archived 2 Oct 2026.');
      expect(await listActionItems()).toEqual(['History']);
      await userEvent.keyboard('{Escape}');
      expect(
        screen.queryByRole('textbox', { name: 'Add a task to House' })
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole('checkbox', { name: 'Done: Clean the gutters' })
      ).toBeDisabled();
      await expandCompleted();
      expect(
        screen.getByRole('checkbox', { name: 'Done: Paint the fence' })
      ).toBeDisabled();
    });

    it('places the list under Archived lists in its breadcrumb', async () => {
      answerArchived();
      renderPage();

      await screen.findByTestId('task-list-archived-notice');
      const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
      expect(
        within(breadcrumb).getByRole('link', { name: 'Archived lists' })
      ).toHaveAttribute('href', '/tasks/archived');
    });

    it('becomes editable again once unarchived, without a reload', async () => {
      answerArchived();
      renderPage();
      await expandCompleted();

      await userEvent.click(
        await screen.findByRole('button', { name: 'Unarchive' })
      );

      await waitFor(() =>
        expect(
          screen.queryByTestId('task-list-archived-notice')
        ).not.toBeInTheDocument()
      );
      expect(await listActionItems()).toEqual([
        'Rename',
        'Change icon',
        'Link to a journal…',
        'Archive',
        'Delete…',
        'History',
      ]);
      await userEvent.keyboard('{Escape}');
      expect(
        screen.queryByTestId('task-list-archived-notice')
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole('textbox', { name: 'Add a task to House' })
      ).toBeInTheDocument();
      expect(
        screen.getByRole('checkbox', { name: 'Done: Clean the gutters' })
      ).toBeEnabled();
      expect(
        screen.getByRole('checkbox', { name: 'Done: Paint the fence' })
      ).toBeEnabled();
    });

    it('puts the cursor in the add row once the notice it was on has gone', async () => {
      answerArchived();
      renderPage();

      await userEvent.click(
        await screen.findByRole('button', { name: 'Unarchive' })
      );

      const addRow = await screen.findByRole('textbox', {
        name: 'Add a task to House',
      });
      await waitFor(() => expect(addRow).toHaveFocus());
    });

    it('leaves focus alone if the user moved away while the unarchive was out', async () => {
      let archived = true;
      let answerUnarchive: () => void = () => {};
      answerWith({
        list: () => mockApiResponse(archived ? ARCHIVED_HOUSE : HOUSE),
        openTasks: () => mockApiResponse(openTasks(GUTTERS)),
        unarchive: () =>
          new Promise<Response>(resolve => {
            answerUnarchive = () => {
              archived = false;
              resolve(mockApiResponse(HOUSE));
            };
          }),
      });
      renderPage();
      await userEvent.click(
        await screen.findByRole('button', { name: 'Unarchive' })
      );

      await userEvent.click(document.body);
      answerUnarchive();

      expect(
        await screen.findByRole('textbox', { name: 'Add a task to House' })
      ).not.toHaveFocus();
      expect(document.body).toHaveFocus();
    });
  });
});
