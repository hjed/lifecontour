/**
 * @jest-environment jsdom
 *
 * The sidebar's *New list*: the list form in create mode, over a real
 * `QueryClient`, going to the new list once it exists.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockAppRouter } from '@/test-utils/mock-router';
import { createMockTaskList } from '@/test-utils/tasks';
import { SidebarNewList } from '../SidebarNewList';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const calls: string[] = [];
const mockRouter = {
  ...createMockAppRouter(),
  push: jest.fn((href: string) => calls.push(`push ${href}`)),
};

jest.mock('next/navigation', () => ({
  useRouter: () => mockRouter,
}));

function answerCreate(): jest.Mock {
  const fetchMock = jest.fn((url: string, init?: RequestInit) => {
    if (init?.method === 'POST' && url === '/api/task-lists') {
      calls.push('POST');
      return Promise.resolve(
        mockApiResponse(
          { data: createMockTaskList({ id: '12', name: 'Camping' }) },
          { status: 201 }
        )
      );
    }
    return Promise.resolve(mockApiResponse({ data: [] }));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function renderNewList(onNavigate?: () => void) {
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <h2 id='section-tasks-header'>Tasks</h2>
      <SidebarNewList
        describedBy='section-tasks-header'
        onNavigate={onNavigate}
      />
    </QueryClientProvider>
  );
}

const newList = () => screen.getByRole('button', { name: 'New list' });

describe('SidebarNewList', () => {
  beforeEach(() => {
    calls.length = 0;
    mockRouter.push.mockClear();
  });

  it('says which section it acts on, without changing its name', () => {
    answerCreate();
    renderNewList();

    expect(newList()).toHaveAccessibleDescription('Tasks');
  });

  it('opens the list form with the name field focused', async () => {
    answerCreate();
    renderNewList();

    await userEvent.click(newList());

    expect(screen.getByRole('dialog', { name: 'New list' })).toBeVisible();
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveFocus();
  });

  it('creates the list, closes the form and the sheet, then goes to it', async () => {
    const fetchMock = answerCreate();
    const onNavigate = jest.fn(() => calls.push('navigate'));
    renderNewList(onNavigate);

    await userEvent.click(newList());
    const dialog = screen.getByRole('dialog', { name: 'New list' });
    await userEvent.type(
      within(dialog).getByRole('textbox', { name: 'Name' }),
      'Camping'
    );
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Create list' })
    );

    await waitFor(() =>
      expect(mockRouter.push).toHaveBeenCalledWith('/tasks/12')
    );
    expect(calls).toEqual(['POST', 'navigate', 'push /tasks/12']);
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'New list' })
      ).not.toBeInTheDocument()
    );
    const post = fetchMock.mock.calls.find(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST'
    );
    expect(JSON.parse(String((post?.[1] as RequestInit).body))).toEqual({
      data: { type: 'task-lists', attributes: { name: 'Camping' } },
    });
  });

  it('gives focus back to New list when the form is cancelled, and sends nothing', async () => {
    const fetchMock = answerCreate();
    const onNavigate = jest.fn();
    renderNewList(onNavigate);

    await userEvent.click(newList());
    await userEvent.click(
      within(screen.getByRole('dialog', { name: 'New list' })).getByRole(
        'button',
        { name: 'Cancel' }
      )
    );

    await waitFor(() => expect(newList()).toHaveFocus());
    expect(fetchMock).not.toHaveBeenCalled();
    expect(onNavigate).not.toHaveBeenCalled();
    expect(mockRouter.push).not.toHaveBeenCalled();
  });
});
