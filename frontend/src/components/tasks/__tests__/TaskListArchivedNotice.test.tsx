/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { TaskListArchivedNotice } from '../TaskListArchivedNotice';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

let mockTimeZone = 'UTC';
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => mockTimeZone,
}));

/** 31 Oct in UTC, 1 Nov in Sydney. */
const ARCHIVED_AT = '2026-10-31T14:00:00Z';

function renderNotice() {
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <TaskListArchivedNotice listId='7' archivedAt={ARCHIVED_AT} />
    </QueryClientProvider>
  );
}

function neverAnswers(): Promise<Response> {
  return new Promise(() => undefined);
}

describe('TaskListArchivedNotice', () => {
  let fetchMock: jest.Mock;

  beforeEach(() => {
    mockTimeZone = 'UTC';
    fetchMock = jest.fn(neverAnswers);
    globalThis.fetch = fetchMock;
  });

  it('says when the list was archived and that it is read-only', () => {
    renderNotice();

    expect(screen.getByTestId('task-list-archived-notice')).toHaveTextContent(
      'Archived 31 Oct 2026. This list is read-only until you unarchive it.'
    );
  });

  it('dates the archive in the user’s timezone', () => {
    mockTimeZone = 'Australia/Sydney';
    renderNotice();

    expect(screen.getByTestId('task-list-archived-notice')).toHaveTextContent(
      'Archived 1 Nov 2026.'
    );
  });

  it('unarchives the list, busy while the request is out', async () => {
    renderNotice();

    const unarchive = screen.getByRole('button', { name: 'Unarchive' });
    await userEvent.click(unarchive);

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/task-lists/7/unarchive',
      expect.objectContaining({ method: 'POST' })
    );
    expect(unarchive).toHaveAttribute('aria-busy', 'true');
    expect(unarchive).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(unarchive);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('is ready again after a refused unarchive', async () => {
    fetchMock.mockImplementation(async () =>
      mockApiResponse(
        { errors: [{ status: '404', code: 'TASK_LIST_NOT_FOUND' }] },
        { status: 404 }
      )
    );
    renderNotice();

    const unarchive = screen.getByRole('button', { name: 'Unarchive' });
    await userEvent.click(unarchive);

    await waitFor(() =>
      expect(unarchive).toHaveAttribute('aria-busy', 'false')
    );
    expect(unarchive).not.toHaveAttribute('aria-disabled');
  });
});
