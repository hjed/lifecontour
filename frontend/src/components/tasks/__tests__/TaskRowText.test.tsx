/**
 * @jest-environment jsdom
 */

import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { toast } from 'sonner';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { useTaskListOpenTasks } from '@/lib/api/list-tasks';
import { taskKeys } from '@/lib/api/tasks';
import { mockApiResponse } from '@/test-utils';
import { createMockListTaskRead } from '@/test-utils/tasks';
import {
  TaskStatus,
  isListTask,
  type ListTaskReadResource,
  type ListTasksResponse,
} from '@/types/tasks';
import { TaskRowText } from '../TaskRowText';
import { TaskStatusCheckbox } from '../TaskStatusCheckbox';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

const LIST_ID = '7';
const TASK = createMockListTaskRead({ id: '42', text: 'Fix the door' });

function OpenTaskTexts() {
  const { data } = useTaskListOpenTasks(LIST_ID);
  return (
    <ul>
      {data?.data.filter(isListTask).map(task => (
        <li key={task.id}>
          <TaskStatusCheckbox task={task} />
          <TaskRowText task={task} />
        </li>
      ))}
    </ul>
  );
}

function renderText(task: ListTaskReadResource = TASK) {
  const queryClient = createTestQueryClient();
  const cached: ListTasksResponse = { data: [task], meta: { total: 1 } };
  queryClient.setQueryData(taskKeys.openOnList(LIST_ID), cached);
  render(
    <QueryClientProvider client={queryClient}>
      <OpenTaskTexts />
    </QueryClientProvider>
  );
}

const viewButton = (text = 'Fix the door') =>
  screen.getByRole('button', { name: `Edit: ${text}` });
const editor = () => screen.getByRole('textbox', { name: 'Task text' });

function sentTexts(fetchMock: jest.Mock): unknown[] {
  return fetchMock.mock.calls
    .filter(([, init]) => init?.method === 'PATCH')
    .map(([, init]) => JSON.parse(String(init.body)).data.attributes.text)
    .filter(text => text !== undefined);
}

function held() {
  let answer: (response: Response) => void = () => undefined;
  const response = new Promise<Response>(resolve => {
    answer = resolve;
  });
  return { response, answer };
}

function saved(text: string) {
  return mockApiResponse({
    data: createMockListTaskRead({ id: '42', text }),
  });
}

describe('TaskRowText', () => {
  let fetchMock: jest.Mock;

  beforeEach(() => {
    jest.mocked(toast.error).mockClear();
    fetchMock = jest.fn((_url: string, init?: RequestInit) =>
      Promise.resolve(
        init?.method === 'PATCH'
          ? saved('Fix the back door')
          : mockApiResponse({
              data: [
                createMockListTaskRead({ id: '42', text: 'Fix the back door' }),
              ],
              meta: { total: 1 },
            })
      )
    );
    globalThis.fetch = fetchMock;
  });

  it('shows the text as a button that edits it', () => {
    renderText();

    expect(viewButton()).toHaveTextContent('Fix the door');
    expect(screen.getByTestId('task-row-text')).toHaveTextContent(
      /^Fix the door$/
    );
  });

  it('strikes through the text of a closed task', () => {
    renderText(
      createMockListTaskRead({
        id: '42',
        text: 'Fix the door',
        status: TaskStatus.DONE,
      })
    );

    expect(screen.getByTestId('task-row-text')).toHaveClass('line-through');
  });

  it('opens on a click with the text selected', async () => {
    renderText();

    await userEvent.click(viewButton());

    expect(editor()).toHaveFocus();
    expect(editor()).toHaveValue('Fix the door');
    const input = editor() as HTMLInputElement;
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 12]);
  });

  it('opens from the keyboard', async () => {
    renderText();
    viewButton().focus();

    await userEvent.keyboard('{Enter}');

    expect(editor()).toHaveFocus();
  });

  it('saves the trimmed text on Enter, showing it before the answer', async () => {
    fetchMock.mockReturnValue(held().response);
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), '  Fix the back door  {Enter}');

    expect(sentTexts(fetchMock)).toEqual(['Fix the back door']);
    expect(viewButton('Fix the back door')).toBeInTheDocument();
  });

  it('leaves an Enter that confirms an input-method candidate alone', async () => {
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), 'Fix the');
    fireEvent.keyDown(editor(), { key: 'Enter', isComposing: true });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(editor()).toHaveValue('Fix the');
  });

  it('saves with the Save button', async () => {
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), 'Fix the back door');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(sentTexts(fetchMock)).toEqual(['Fix the back door']);
  });

  it('puts focus back on the text after a save, while the save is out', async () => {
    fetchMock.mockReturnValue(held().response);
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), 'Fix the back door{Enter}');

    expect(viewButton('Fix the back door')).toHaveFocus();
    expect(viewButton('Fix the back door')).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('does not reopen while the save is out', async () => {
    fetchMock.mockReturnValue(held().response);
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), 'Fix the back door{Enter}');
    await userEvent.click(viewButton('Fix the back door'));

    expect(
      screen.queryByRole('textbox', { name: 'Task text' })
    ).not.toBeInTheDocument();
  });

  it('discards the edit on Escape, sending nothing, and puts focus back', async () => {
    renderText();

    await userEvent.click(viewButton());
    await userEvent.type(editor(), ' now{Escape}');

    expect(fetchMock).not.toHaveBeenCalled();
    expect(viewButton()).toHaveFocus();
  });

  it('discards the edit with the Cancel button', async () => {
    renderText();

    await userEvent.click(viewButton());
    await userEvent.type(editor(), ' now');
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(fetchMock).not.toHaveBeenCalled();
    expect(viewButton()).toHaveFocus();
  });

  it('refuses blank text, saying what is needed', async () => {
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), '   {Enter}');

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Say what needs doing.'
    );
    expect(editor()).toHaveAccessibleDescription('Say what needs doing.');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends nothing for text that only gained spaces', async () => {
    renderText();

    await userEvent.click(viewButton());
    await userEvent.type(editor(), '  {Enter}');

    expect(fetchMock).not.toHaveBeenCalled();
    expect(viewButton()).toBeInTheDocument();
  });

  it('puts the text back and keeps the editor open when the save fails', async () => {
    fetchMock.mockResolvedValue(
      mockApiResponse(
        { errors: [{ detail: 'Task not found', code: 'TASK_NOT_FOUND' }] },
        { status: 404 }
      )
    );
    renderText();

    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), 'Fix the back door{Enter}');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Task not found'
    );
    expect(editor()).toHaveFocus();
    expect(editor()).toHaveValue('Fix the door');
    expect(toast.error).toHaveBeenCalledTimes(1);
  });

  it('holds an open edit while a tick on the same task is out', async () => {
    fetchMock.mockReturnValue(held().response);
    renderText();
    await userEvent.click(viewButton());
    await userEvent.clear(editor());
    await userEvent.type(editor(), 'Fix the back door');

    await userEvent.click(
      screen.getByRole('checkbox', { name: 'Done: Fix the door' })
    );
    await userEvent.type(editor(), '{Enter}');
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(save);

    expect(sentTexts(fetchMock)).toEqual([]);
    expect(editor()).toHaveValue('Fix the back door');
  });
});
