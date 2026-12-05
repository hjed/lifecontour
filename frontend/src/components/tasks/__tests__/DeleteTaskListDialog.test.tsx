/**
 * @jest-environment jsdom
 */

/**
 * The list delete confirmation: it says what goes and what stays, cannot be
 * closed while the delete is out, answers a concurrent change in place with
 * Try again, and leaves for the Tasks overview once the list is gone.
 */

import { useState } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';

import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import { DeleteTaskListDialog } from '../DeleteTaskListDialog';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

const mockReplace = jest.fn();
jest.mock('next/navigation', () => ({
  useRouter: () => ({ replace: mockReplace, push: jest.fn() }),
}));

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

const PACKING = createMockTaskList({ name: 'Packing' });

/** A 204: the client reads no body from it. */
const noContent = () => mockApiResponse(null, { status: 204 });

function refusal(status: number, code: string, detail: string): Response {
  return mockApiResponse(
    { errors: [{ status: String(status), code, detail }] },
    { status }
  );
}

/** The dialog opened as its menu would open it, its open state owned above. */
function Harness() {
  const [open, setOpen] = useState(true);
  return (
    <DeleteTaskListDialog
      list={PACKING}
      open={open}
      onOpenChange={setOpen}
      onCloseAutoFocus={() => undefined}
    />
  );
}

function renderDialog() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <Harness />
    </QueryClientProvider>
  );
  return { user };
}

const dialog = () =>
  screen.getByRole('alertdialog', { name: 'Delete “Packing”?' });
const confirmButton = (name = 'Delete list') =>
  within(dialog()).getByRole('button', { name });

beforeEach(() => {
  jest.clearAllMocks();
  mockFetch.mockReset();
});

describe('DeleteTaskListDialog', () => {
  it('says what goes with the list, what stays, and the alternative', () => {
    renderDialog();

    expect(dialog()).toHaveTextContent(
      'This can’t be undone. Its tasks, open and completed, are deleted with it — except any task that also has a creating and a due journal, which stays on those journals. To put the list away instead, archive it.'
    );
    expect(
      within(dialog()).getByRole('button', { name: 'Cancel' })
    ).toBeInTheDocument();
    expect(confirmButton()).toBeInTheDocument();
  });

  it('deletes the list and replaces the page with the Tasks overview', async () => {
    mockFetch.mockResolvedValue(noContent());
    const { user } = renderDialog();

    await user.click(confirmButton());

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/tasks'));
    // Left open and locked until the route change takes it away, so the
    // deleted list's page cannot be used in between.
    await user.keyboard('{Escape}');
    expect(dialog()).toBeInTheDocument();
    expect(confirmButton()).toBeDisabled();
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/task-lists/7',
      expect.objectContaining({ method: 'DELETE' })
    );
  });

  it('cannot be closed while the delete is out', async () => {
    let release: () => void = () => undefined;
    mockFetch.mockImplementationOnce(
      () =>
        new Promise<Response>(resolve => {
          release = () => resolve(noContent());
        })
    );
    const { user } = renderDialog();

    await user.click(confirmButton());
    await waitFor(() => expect(confirmButton()).toBeDisabled());
    expect(
      within(dialog()).getByRole('button', { name: 'Cancel' })
    ).toBeDisabled();
    await user.keyboard('{Escape}');
    expect(dialog()).toBeInTheDocument();

    release();
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/tasks'));
  });

  it('answers a concurrent change in place, and tries again', async () => {
    mockFetch
      .mockResolvedValueOnce(
        refusal(409, 'TASK_LIST_CHANGED', 'The list changed; try again')
      )
      .mockResolvedValue(noContent());
    const { user } = renderDialog();

    await user.click(confirmButton());

    expect(await within(dialog()).findByRole('alert')).toHaveTextContent(
      'Someone else was changing this list, so nothing was deleted. Try again.'
    );
    expect(mockReplace).not.toHaveBeenCalled();
    // Disabling the pressed button dropped focus; it is put back on the retry.
    await waitFor(() => expect(confirmButton('Try again')).toHaveFocus());
    await user.click(confirmButton('Try again'));

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/tasks'));
    expect(
      mockFetch.mock.calls.filter(([, init]) => init?.method === 'DELETE')
    ).toHaveLength(2);
  });

  it.each([
    ['for an archived list', refusal(409, 'TASK_LIST_ARCHIVED', 'Archived')],
    ['for any other failure', refusal(500, 'INTERNAL_ERROR', 'Broke')],
  ])('closes on a refusal %s, staying on the page', async (_, answer) => {
    mockFetch.mockResolvedValueOnce(answer);
    mockFetch.mockResolvedValue(mockApiResponse({ data: [] }));
    const { user } = renderDialog();

    await user.click(confirmButton());

    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    );
    expect(mockReplace).not.toHaveBeenCalled();
  });
});
