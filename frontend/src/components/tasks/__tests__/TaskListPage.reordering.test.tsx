/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { toast } from 'sonner';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { INFO_MESSAGES } from '@/lib/constants';
import { mockApiResponse } from '@/test-utils';
import { createMockListTaskRead, createMockTaskList } from '@/test-utils/tasks';
import type { TaskListResponse } from '@/types/task-lists';
import {
  TaskStatus,
  type CompletedListTasksResponse,
  type ListTaskReadResource,
  type ListTasksResponse,
  type TaskCollectionResponse,
} from '@/types/tasks';
import { TaskListPage } from '../TaskListPage';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'UTC',
}));
jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn(), info: jest.fn() },
}));

const GUTTERS = createMockListTaskRead({ id: '1', text: 'Clean the gutters' });
const PLUMBER = createMockListTaskRead({ id: '2', text: 'Book the plumber' });
const PAINT = createMockListTaskRead({ id: '3', text: 'Buy paint' });
const FENCE = createMockListTaskRead({ id: '4', text: 'Fix the fence' });
const done = (task: ListTaskReadResource): ListTaskReadResource => ({
  ...task,
  attributes: { ...task.attributes, status: TaskStatus.DONE },
});

function listResponse(archived: boolean): TaskListResponse {
  return {
    data: createMockTaskList({
      id: '7',
      name: 'House',
      archived,
      archived_at: archived ? '2026-10-02T03:00:00Z' : null,
    }),
  };
}

const NO_COMPLETED: CompletedListTasksResponse = {
  data: [],
  meta: { total_count: 0, page_count: 0, current_page: 1, per_page: 20 },
};

/** The reorder's answer: the list's open tasks in their new order. */
function reorderAnswer(...tasks: ListTaskReadResource[]): Response {
  const answer: TaskCollectionResponse = {
    data: tasks.map(task => ({
      type: 'tasks',
      id: task.id,
      attributes: {
        text: task.attributes.text,
        status: task.attributes.status,
        creating_journal_id: null,
        due_journal_id: null,
        intermediate_journal_ids: [],
        task_list_id: 7,
        due_date: null,
        flagged: false,
        icon: null,
      },
    })),
  };
  return mockApiResponse(answer);
}

function failure(status: number, code?: string): Response {
  return mockApiResponse(
    {
      errors: [
        { status: String(status), detail: 'No', ...(code ? { code } : {}) },
      ],
    },
    { status }
  );
}

interface Reorder {
  readonly taskId: string;
  readonly body: unknown;
}

function deferred() {
  let resolve: (response: Response) => void = () => undefined;
  const promise = new Promise<Response>(settle => {
    resolve = settle;
  });
  return { promise, resolve };
}

function answerWith({
  tasks,
  archived = false,
  reorder = () => new Promise<Response>(() => undefined),
}: {
  readonly tasks: readonly ListTaskReadResource[];
  readonly archived?: boolean;
  readonly reorder?: (taskId: string) => Promise<Response>;
}) {
  const reorders: Reorder[] = [];
  const reads = { openTasks: 0 };
  globalThis.fetch = jest.fn((url: string, init?: RequestInit) => {
    const reordered = /^\/api\/tasks\/(\d+)\/reorder$/.exec(url);
    if (init?.method === 'POST' && reordered?.[1]) {
      reorders.push({
        taskId: reordered[1],
        body: JSON.parse(String(init.body)),
      });
      return reorder(reordered[1]);
    }
    if (url === '/api/task-lists/7') {
      return Promise.resolve(mockApiResponse(listResponse(archived)));
    }
    if (url === '/api/task-lists/7/tasks') {
      reads.openTasks += 1;
      const answer: ListTasksResponse = {
        data: [...tasks],
        meta: { total: tasks.length },
      };
      return Promise.resolve(mockApiResponse(answer));
    }
    if (url.startsWith('/api/task-lists/7/tasks/completed')) {
      return Promise.resolve(mockApiResponse(NO_COMPLETED));
    }
    return Promise.resolve(mockApiResponse({ data: [] }));
  }) as jest.Mock;
  return { reorders, reads };
}

const ROW = { width: 600, height: 56 };

/**
 * jsdom has no layout. Lays each task row out by its place in its list, one
 * under another, and gives the list the box around them.
 */
beforeEach(() => {
  jest.clearAllMocks();
  jest
    .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
    .mockImplementation(function (this: HTMLElement) {
      if (this.matches('ul') && this.querySelector(':scope > [data-task-id]')) {
        return DOMRect.fromRect({
          x: 0,
          y: 0,
          width: ROW.width,
          height: this.children.length * ROW.height,
        });
      }
      const list = this.parentElement;
      if (!this.matches('[data-task-id]') || !list) {
        return DOMRect.fromRect({ x: 0, y: 0, width: 0, height: 0 });
      }
      const place = Array.from(list.children).indexOf(this);
      return DOMRect.fromRect({
        x: 0,
        y: place * ROW.height,
        width: ROW.width,
        height: ROW.height,
      });
    });
});
afterEach(() => jest.restoreAllMocks());

async function renderPage() {
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <TaskListPage rawId='7' />
    </QueryClientProvider>
  );
  await screen.findByRole('region', { name: 'Open tasks' });
}

const openRegion = () => screen.getByRole('region', { name: 'Open tasks' });
const handle = (text: string) =>
  screen.getByRole('button', { name: `Reorder ${text}` });
const handles = () =>
  within(openRegion()).queryAllByRole('button', { name: /^Reorder / });
const order = () =>
  within(openRegion())
    .getAllByRole('listitem')
    .map(row => row.dataset.taskId);
const afterTask = (afterTaskId: number | null) => ({
  data: {
    type: 'task-reorders',
    attributes: { after_task_id: afterTaskId },
  },
});

async function pickUp(text: string) {
  handle(text).focus();
  await userEvent.keyboard(' ');
  await screen.findByText(new RegExp(`^Grabbed ${text}, `));
}

async function step(key: string, said: string) {
  await userEvent.keyboard(key);
  await screen.findByText(said);
}

describe('TaskListPage reordering', () => {
  it('gives each open task a handle to reorder it', async () => {
    answerWith({ tasks: [GUTTERS, PLUMBER, PAINT] });
    await renderPage();

    expect(handles()).toHaveLength(3);
    expect(handle('Book the plumber')).toHaveAttribute(
      'aria-roledescription',
      'sortable'
    );
  });

  it('offers no handle while there is only one open task', async () => {
    answerWith({ tasks: [GUTTERS] });
    await renderPage();

    expect(handles()).toEqual([]);
  });

  it('offers no handle on an archived list', async () => {
    answerWith({ tasks: [GUTTERS, PLUMBER], archived: true });
    await renderPage();

    await screen.findByText('Clean the gutters');
    expect(handles()).toEqual([]);
  });

  it('offers no handle on a ticked row still waiting to leave', async () => {
    answerWith({ tasks: [GUTTERS, done(PLUMBER), PAINT] });
    await renderPage();

    expect(handles().map(button => button.getAttribute('aria-label'))).toEqual([
      'Reorder Clean the gutters',
      'Reorder Buy paint',
    ]);
  });

  it('moves a task down by keyboard, after the task it now follows, showing it at once', async () => {
    const answer = deferred();
    const { reorders } = answerWith({
      tasks: [GUTTERS, PLUMBER, PAINT],
      reorder: () => answer.promise,
    });
    await renderPage();

    await pickUp('Clean the gutters');
    await step('{ArrowDown}', 'Clean the gutters, position 2 of 3.');
    await userEvent.keyboard(' ');

    expect(
      await screen.findByText('Dropped Clean the gutters at position 2 of 3.')
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(reorders).toEqual([{ taskId: '1', body: afterTask(2) }])
    );
    expect(order()).toEqual(['2', '1', '3']);
    await waitFor(() => expect(handle('Clean the gutters')).toHaveFocus());

    answer.resolve(reorderAnswer(PLUMBER, GUTTERS, PAINT));
    await waitFor(() => expect(order()).toEqual(['2', '1', '3']));
    expect(handle('Clean the gutters')).toHaveFocus();
  });

  it('moves a task to the top, dropped with Tab, after no task', async () => {
    const { reorders } = answerWith({ tasks: [GUTTERS, PLUMBER, PAINT] });
    await renderPage();

    await pickUp('Buy paint');
    await step('{ArrowUp}', 'Buy paint, position 2 of 3.');
    await step('{ArrowUp}', 'Buy paint, position 1 of 3.');
    await userEvent.keyboard('{Tab}');

    await waitFor(() =>
      expect(reorders).toEqual([{ taskId: '3', body: afterTask(null) }])
    );
    expect(order()).toEqual(['3', '1', '2']);
  });

  it('leaves the order alone when the move is cancelled with Escape', async () => {
    const { reorders } = answerWith({ tasks: [GUTTERS, PLUMBER, PAINT] });
    await renderPage();

    await pickUp('Clean the gutters');
    await step('{ArrowDown}', 'Clean the gutters, position 2 of 3.');
    await userEvent.keyboard('{Escape}');

    expect(
      await screen.findByText(
        'Cancelled. Clean the gutters is back at position 1 of 3.'
      )
    ).toBeInTheDocument();
    expect(order()).toEqual(['1', '2', '3']);
    expect(reorders).toEqual([]);
  });

  it('places a task after the open task above a ticked row it is dropped under', async () => {
    const { reorders } = answerWith({
      tasks: [GUTTERS, PLUMBER, done(PAINT), FENCE],
    });
    await renderPage();

    await pickUp('Clean the gutters');
    await step('{ArrowDown}', 'Clean the gutters, position 2 of 4.');
    await step('{ArrowDown}', 'Clean the gutters, position 3 of 4.');
    await userEvent.keyboard(' ');

    expect(
      await screen.findByText('Dropped Clean the gutters at position 2 of 4.')
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(reorders).toEqual([{ taskId: '1', body: afterTask(2) }])
    );
    expect(order()).toEqual(['2', '1', '3', '4']);
  });

  it('sends nothing for a drop that only passes a ticked row', async () => {
    const { reorders } = answerWith({
      tasks: [GUTTERS, done(PLUMBER), PAINT],
    });
    await renderPage();

    await pickUp('Buy paint');
    await step('{ArrowUp}', 'Buy paint, position 2 of 3.');
    await userEvent.keyboard(' ');

    expect(
      await screen.findByText('Dropped Buy paint. It stays at position 3 of 3.')
    ).toBeInTheDocument();
    expect(order()).toEqual(['1', '2', '3']);
    expect(reorders).toEqual([]);
  });

  it('shows the moved order until a failed reorder answers, then puts it back', async () => {
    const answer = deferred();
    answerWith({
      tasks: [GUTTERS, PLUMBER, PAINT],
      reorder: () => answer.promise,
    });
    await renderPage();

    await pickUp('Clean the gutters');
    await step('{ArrowDown}', 'Clean the gutters, position 2 of 3.');
    await userEvent.keyboard(' ');
    await screen.findByText('Dropped Clean the gutters at position 2 of 3.');
    expect(order()).toEqual(['2', '1', '3']);

    answer.resolve(failure(500));

    await waitFor(() => expect(order()).toEqual(['1', '2', '3']));
    expect(toast.error).toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('says to try again when the list changed while the task was moving', async () => {
    const { reads } = answerWith({
      tasks: [GUTTERS, PLUMBER, PAINT],
      reorder: () => Promise.resolve(failure(409, 'TASK_LIST_CHANGED')),
    });
    await renderPage();
    const readsBefore = reads.openTasks;

    await pickUp('Clean the gutters');
    await step('{ArrowDown}', 'Clean the gutters, position 2 of 3.');
    await userEvent.keyboard(' ');

    await waitFor(() =>
      expect(toast.info).toHaveBeenCalledWith(
        INFO_MESSAGES.TASK_LIST_CHANGED_WHILE_MOVING
      )
    );
    expect(toast.error).not.toHaveBeenCalled();
    await waitFor(() => expect(reads.openTasks).toBeGreaterThan(readsBefore));
  });
});
