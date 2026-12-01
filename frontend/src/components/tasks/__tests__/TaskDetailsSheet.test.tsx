/**
 * @jest-environment jsdom
 */

/**
 * The task details panel: what it opens on, the one `PATCH` a Save sends, and
 * the Cancel task button.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';

import {
  createMockJournal,
  createMockTaskJournalRef,
  createTestQueryClient,
} from '@/components/journals/test-helpers';
import { addDaysToIsoDate, todayIn } from '@/lib/future-journals';
import { mockApiResponse } from '@/test-utils';
import { createMockListTaskRead, createMockTaskRead } from '@/test-utils/tasks';
import { TaskStatus, type TaskReadResource } from '@/types/tasks';

import { TaskDetailsSheet } from '../TaskDetailsSheet';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

// `jest.setup.ts` trims `@/lib/constants` to the auth endpoints.
jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const ok = (status: number, body: unknown) => mockApiResponse(body, { status });

const CLUB_NIGHT = 42;
const clubNightDate = addDaysToIsoDate(todayIn('UTC'), 3);
const FUTURE_JOURNALS = {
  data: [
    {
      ...createMockJournal({
        title: 'Club night',
        event_date_range: {
          start: `${clubNightDate}T12:00:00Z`,
          end: `${clubNightDate}T13:00:00Z`,
        },
      }),
      id: String(CLUB_NIGHT),
    },
  ],
  meta: { total: 1 },
};

const DATED = createMockListTaskRead({
  id: '11',
  text: 'Pack the tent',
  due_date: '2030-02-14',
  flagged: true,
  icon: 'tent',
});

function setup(
  task: TaskReadResource,
  { patchResponse }: { readonly patchResponse?: Promise<Response> } = {}
) {
  const patches: unknown[] = [];

  mockFetch.mockImplementation(async (input, init) => {
    const url = String(input);
    if (init?.method === 'PATCH') {
      patches.push(JSON.parse(String(init.body)).data.attributes);
      return patchResponse ?? ok(200, { data: task });
    }
    if (url.includes('/api/user-settings')) {
      return ok(200, { data: { attributes: { timezone: 'UTC' } } });
    }
    if (url.includes('/api/journals')) return ok(200, FUTURE_JOURNALS);
    return ok(200, { data: [] });
  });

  const queryClient = createTestQueryClient();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <TaskDetailsSheet task={task} disabled={false} />
    </QueryClientProvider>
  );
  const rerender = (next: TaskReadResource) =>
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <TaskDetailsSheet task={next} disabled={false} />
      </QueryClientProvider>
    );

  return { user: userEvent.setup(), patches, rerender };
}

type User = ReturnType<typeof userEvent.setup>;

const trigger = () => screen.getByRole('button', { name: /^Task details: / });
const panel = () => screen.getByRole('dialog', { name: 'Task' });
const flag = () => within(panel()).getByRole('switch', { name: 'Flag' });
const save = () => within(panel()).getByRole('button', { name: 'Save' });

async function open(user: User) {
  await user.click(trigger());
  return panel();
}

describe('TaskDetailsSheet', () => {
  beforeEach(() => mockFetch.mockReset());

  it('opens on the task’s due, flag and icon', async () => {
    const { user } = setup(DATED);

    const details = await open(user);

    expect(
      screen.getByRole('button', { name: /^Task details: /, hidden: true })
    ).toHaveAttribute('aria-expanded', 'true');
    expect(details).toHaveAccessibleDescription('Pack the tent');
    expect(
      within(details).getByRole('button', { name: 'On a date' })
    ).toHaveAttribute('aria-pressed', 'true');
    expect(within(details).getByLabelText('Due date')).toHaveValue(
      '2030-02-14'
    );
    expect(flag()).toBeChecked();
    expect(within(details).getByRole('radio', { name: 'Tent' })).toBeChecked();
  });

  it('offers no due on a journal-only task', async () => {
    const { user } = setup(
      createMockTaskRead({
        id: '12',
        due_journal_id: 5,
        due_journal: createMockTaskJournalRef({ id: 5 }),
      })
    );

    const details = await open(user);

    expect(
      within(details).queryByRole('group', { name: 'Due (optional)' })
    ).not.toBeInTheDocument();
    expect(flag()).not.toBeChecked();
  });

  it('saves only the flag and icon it changed, then closes', async () => {
    const { user, patches } = setup(DATED);
    const details = await open(user);

    await user.click(flag());
    await user.click(within(details).getByRole('radio', { name: 'No icon' }));
    await user.click(save());

    await waitFor(() =>
      expect(patches).toEqual([{ flagged: false, icon: null }])
    );
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(trigger()).toHaveFocus();
  });

  it('saves only what the user changed when the task is refetched while open', async () => {
    const { user, patches, rerender } = setup(DATED);
    const details = await open(user);

    rerender({
      ...DATED,
      attributes: { ...DATED.attributes, flagged: false },
    });
    await user.click(within(details).getByRole('radio', { name: 'No icon' }));
    await user.click(save());

    await waitFor(() => expect(patches).toEqual([{ icon: null }]));
  });

  it('saves a journal chosen in place of a day', async () => {
    const { user, patches } = setup(DATED);
    const details = await open(user);

    await user.click(
      within(details).getByRole('button', { name: 'In a journal' })
    );
    await user.click(
      await screen.findByTestId(`future-journal-option-${CLUB_NIGHT}`)
    );
    await user.click(save());

    await waitFor(() =>
      expect(patches).toEqual([{ due_journal_id: CLUB_NIGHT }])
    );
  });

  it('names an overdue task’s past journal, and saves a flag alone', async () => {
    const pastJournal = createMockTaskJournalRef({
      id: 5,
      title: 'Hut trip',
      date: '2020-03-02',
    });
    const { user, patches } = setup(
      createMockListTaskRead({
        id: '13',
        due_journal_id: 5,
        due_journal: pastJournal,
        overdue: true,
      })
    );
    const details = await open(user);

    expect(within(details).getByText(/Currently due in/)).toHaveTextContent(
      'Currently due in Hut trip · Mon 2 Mar'
    );

    await user.click(flag());
    await user.click(save());

    await waitFor(() => expect(patches).toEqual([{ flagged: true }]));
  });

  it('closes without a request when nothing changed', async () => {
    const { user } = setup(DATED);
    await open(user);

    await user.click(save());

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(
      mockFetch.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    ).toHaveLength(0);
  });

  it('stays open with the edits when the save is refused', async () => {
    const { user } = setup(DATED, {
      patchResponse: Promise.resolve(
        ok(400, { errors: [{ detail: 'Refused.' }] })
      ),
    });
    await open(user);

    await user.click(flag());
    await user.click(save());

    await waitFor(() => expect(save()).toBeEnabled());
    expect(panel()).toBeInTheDocument();
    expect(flag()).not.toBeChecked();
  });

  it('holds its fields while the save is out', async () => {
    let answer: (response: Response) => void = () => undefined;
    const { user } = setup(DATED, {
      patchResponse: new Promise<Response>(resolve => {
        answer = resolve;
      }),
    });
    const details = await open(user);

    await user.click(flag());
    await user.click(save());

    await waitFor(() => expect(save()).toBeDisabled());
    expect(flag()).toBeDisabled();
    expect(
      within(details).getByRole('button', { name: 'Cancel task' })
    ).toBeDisabled();

    await user.keyboard('{Escape}');
    expect(panel()).toBeInTheDocument();
    expect(
      within(details).getByRole('button', { name: 'Close' })
    ).toBeDisabled();

    answer(ok(200, { data: DATED }));
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
  });

  it('forgets unsaved edits once closed', async () => {
    const { user } = setup(DATED);
    await open(user);

    await user.click(flag());
    await user.click(within(panel()).getByRole('button', { name: 'Close' }));
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(trigger()).toHaveFocus();
    await open(user);

    expect(flag()).toBeChecked();
  });

  it('cancels an open task, then closes', async () => {
    const { user, patches } = setup(DATED);
    const details = await open(user);

    await user.click(
      within(details).getByRole('button', { name: 'Cancel task' })
    );

    await waitFor(() =>
      expect(patches).toEqual([{ status: TaskStatus.CANCELLED }])
    );
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
  });

  it('cancels with the edits it holds rather than dropping them', async () => {
    const { user, patches } = setup(DATED);
    const details = await open(user);

    await user.click(flag());
    await user.click(
      within(details).getByRole('button', { name: 'Cancel task' })
    );

    await waitFor(() =>
      expect(patches).toEqual([
        { flagged: false, status: TaskStatus.CANCELLED },
      ])
    );
  });

  it.each([TaskStatus.DONE, TaskStatus.CANCELLED])(
    'offers no Cancel task on a %s task',
    async status => {
      const { user } = setup(createMockListTaskRead({ id: '14', status }));

      const details = await open(user);

      expect(
        within(details).queryByRole('button', { name: 'Cancel task' })
      ).not.toBeInTheDocument();
    }
  );

  it('cannot be opened while the task is being written', () => {
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskDetailsSheet task={DATED} disabled />
      </QueryClientProvider>
    );

    expect(trigger()).toBeDisabled();
  });
});
