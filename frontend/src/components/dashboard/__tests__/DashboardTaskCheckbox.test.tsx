/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { DashboardTaskCheckbox } from '../DashboardTaskCheckbox';
import { createTestQueryClient } from '@/components/journals/test-helpers';
import {
  dashboardTaskFixture,
  dashboardWithTasks,
  tasksIn,
} from '@/test-utils/home-dashboard';
import { homeDashboardKeys } from '@/lib/api/home-dashboard';
import type { HomeDashboardResponse } from '@/lib/api/home-dashboard';
import { TaskStatus } from '@/types/tasks';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));
jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const TASK_ID = 12;
const TEXT = 'Sleeping bag and liner';

function okResponse(): Response {
  return {
    ok: true,
    status: 200,
    json: jest.fn().mockResolvedValue({
      data: {
        type: 'tasks',
        id: String(TASK_ID),
        attributes: { status: TaskStatus.DONE },
      },
    }),
  } as unknown as Response;
}

function renderCheckbox(onTicked = jest.fn()) {
  const queryClient = createTestQueryClient();
  queryClient.setQueryData(
    homeDashboardKeys.all,
    dashboardWithTasks([
      dashboardTaskFixture({ task_id: TASK_ID, text: TEXT }),
      dashboardTaskFixture({ task_id: 99 }),
    ])
  );
  render(
    <QueryClientProvider client={queryClient}>
      <DashboardTaskCheckbox taskId={TASK_ID} text={TEXT} onTicked={onTicked} />
    </QueryClientProvider>
  );
  const cachedTaskIds = () =>
    tasksIn(
      queryClient.getQueryData<HomeDashboardResponse>(homeDashboardKeys.all)
    ).map(task => task.task_id);
  return { cachedTaskIds, onTicked };
}

function checkbox() {
  return screen.getByRole('checkbox', { name: `Done: ${TEXT}` });
}

describe('DashboardTaskCheckbox', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockFetch.mockReset();
  });

  it('is an unticked checkbox named for the task', () => {
    renderCheckbox();

    expect(checkbox()).not.toBeChecked();
  });

  it('marks the task done and takes it off the card', async () => {
    mockFetch.mockResolvedValue(okResponse());
    const { cachedTaskIds, onTicked } = renderCheckbox();

    await userEvent.click(checkbox());

    await waitFor(() => {
      expect(cachedTaskIds()).toEqual([99]);
    });
    const [url, init] = mockFetch.mock.calls[0] ?? [];
    expect(String(url)).toContain(`/api/tasks/${TASK_ID}`);
    expect(JSON.parse((init as RequestInit).body as string)).toMatchObject({
      data: { attributes: { status: TaskStatus.DONE } },
    });
    expect(onTicked).toHaveBeenCalledTimes(1);
  });

  it('sends no second write while the first is in flight', async () => {
    let release: () => void = () => undefined;
    mockFetch.mockImplementationOnce(
      () =>
        new Promise<Response>(resolve => {
          release = () => resolve(okResponse());
        })
    );
    renderCheckbox();

    await userEvent.click(checkbox());
    await waitFor(() => {
      expect(checkbox()).toHaveAttribute('aria-busy', 'true');
    });
    await userEvent.click(checkbox());

    expect(mockFetch).toHaveBeenCalledTimes(1);
    release();
  });
});
