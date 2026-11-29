/**
 * @jest-environment jsdom
 */

import { createRef } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockListTaskRead } from '@/test-utils/tasks';
import { TaskListAddRow } from '../TaskListAddRow';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

const LIST_ID = '7';

function renderAddRow() {
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <TaskListAddRow
        listId={LIST_ID}
        listName='House'
        inputRef={createRef<HTMLInputElement>()}
      />
    </QueryClientProvider>
  );
  return screen.getByRole('textbox', { name: 'Add a task to House' });
}

function createdTexts(fetchMock: jest.Mock): unknown[] {
  return fetchMock.mock.calls
    .filter(([, init]) => init?.method === 'POST')
    .map(([, init]) => JSON.parse(String(init.body)).data.attributes.text);
}

function created() {
  return mockApiResponse(
    { data: createMockListTaskRead({ id: '90', text: 'Clean the gutters' }) },
    { status: 201 }
  );
}

function held() {
  let answer: (response: Response) => void = () => undefined;
  const response = new Promise<Response>(resolve => {
    answer = resolve;
  });
  return { response, answer };
}

describe('TaskListAddRow', () => {
  let fetchMock: jest.Mock;

  beforeEach(() => {
    fetchMock = jest.fn().mockResolvedValue(created());
    globalThis.fetch = fetchMock;
  });

  it('adds the trimmed text when Enter is pressed', async () => {
    const input = renderAddRow();

    await userEvent.type(input, '  Clean the gutters  {Enter}');

    await waitFor(() =>
      expect(createdTexts(fetchMock)).toEqual(['Clean the gutters'])
    );
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/task-lists/${LIST_ID}/tasks`,
      expect.objectContaining({ method: 'POST' })
    );
  });

  it('clears the row and keeps focus there once the task is added', async () => {
    const input = renderAddRow();

    await userEvent.type(input, 'Clean the gutters{Enter}');

    await waitFor(() => expect(input).toHaveValue(''));
    expect(input).toHaveFocus();
  });

  it('keeps what was typed while the task was being added', async () => {
    const { response, answer } = held();
    fetchMock.mockReturnValueOnce(response);
    const input = renderAddRow();

    await userEvent.type(input, 'Clean the gutters{Enter}');
    await waitFor(() => expect(input).toHaveAttribute('aria-busy', 'true'));
    await userEvent.clear(input);
    await userEvent.type(input, 'Sweep the deck');
    answer(created());

    await waitFor(() => expect(input).not.toHaveAttribute('aria-busy', 'true'));
    expect(input).toHaveValue('Sweep the deck');
  });

  it('keeps the text when the task could not be added', async () => {
    fetchMock.mockResolvedValue(
      mockApiResponse({ errors: [{ detail: 'Server error' }] }, { status: 500 })
    );
    const input = renderAddRow();

    await userEvent.type(input, 'Clean the gutters{Enter}');

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await waitFor(() => expect(input).not.toHaveAttribute('aria-busy', 'true'));
    expect(input).toHaveValue('Clean the gutters');
  });

  it('sends nothing for an Enter on blank text', async () => {
    const input = renderAddRow();

    await userEvent.type(input, '   {Enter}');

    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('adds once when Enter is pressed again before the first add answers', async () => {
    const { response } = held();
    fetchMock.mockReturnValue(response);
    const input = renderAddRow();

    await userEvent.type(input, 'Clean the gutters{Enter}');
    await waitFor(() => expect(input).toHaveAttribute('aria-busy', 'true'));
    await userEvent.type(input, '{Enter}');

    expect(createdTexts(fetchMock)).toEqual(['Clean the gutters']);
  });
});
