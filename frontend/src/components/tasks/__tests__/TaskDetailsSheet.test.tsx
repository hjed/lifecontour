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
import {
  createMockListTaskRead,
  createMockTaskListSummary,
  createMockTaskRead,
} from '@/test-utils/tasks';
import { toast } from 'sonner';
import type { HistoryResource } from '@/types/history';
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

const FLAGGED_ENTRY: HistoryResource = {
  type: 'task_history',
  id: '51',
  attributes: {
    entity_type: 'task',
    entity_id: 11,
    field_name: 'flagged',
    old_value: 'False',
    new_value: 'True',
    changed_by: 'ui',
    source: 'ui',
    created_at: '2026-11-20T00:00:00Z',
  },
};

const CONTACT_SEARCH = {
  data: [
    {
      type: 'contacts',
      id: '9',
      attributes: { first_name: 'Ada', last_name: 'Lovelace' },
    },
    {
      type: 'contacts',
      id: '10',
      attributes: { first_name: 'Ben', last_name: 'Ito' },
    },
  ],
};

const LISTING = {
  data: [
    createMockTaskListSummary({ id: '7', name: 'Packing' }),
    createMockTaskListSummary({ id: '8', name: 'Groceries' }),
  ],
};

function setup(
  task: TaskReadResource,
  {
    patchResponse,
    moveResponse,
    moveAnswers = [],
    removeResponse,
    contactAnswers = [],
    listing = LISTING,
  }: {
    readonly patchResponse?: Promise<Response>;
    readonly moveResponse?: Promise<Response>;
    /** One answer per move, in order, before `moveResponse` applies. */
    readonly moveAnswers?: (() => Response)[];
    readonly removeResponse?: Promise<Response>;
    /** One answer per contact link or unlink, in order; 204 after them. */
    readonly contactAnswers?: (() => Response | Promise<Response>)[];
    readonly listing?: { readonly data: readonly unknown[] };
  } = {}
) {
  const patches: unknown[] = [];
  /** Every write, in the order it was sent: `PATCH`, or the move's path. */
  const writes: string[] = [];
  const moves: unknown[] = [];

  mockFetch.mockImplementation(async (input, init) => {
    const url = String(input);
    if (init?.method === 'PATCH') {
      writes.push('PATCH');
      patches.push(JSON.parse(String(init.body)).data.attributes);
      return patchResponse ?? ok(200, { data: task });
    }
    if (init?.method === 'POST' && url.endsWith('/move')) {
      writes.push(url);
      moves.push(JSON.parse(String(init.body)).data);
      return moveAnswers.shift()?.() ?? moveResponse ?? ok(200, { data: task });
    }
    if (init?.method === 'POST' && url.endsWith('/remove-from-list')) {
      writes.push(url);
      return removeResponse ?? ok(200, { data: task });
    }
    if (init?.method === 'POST' && url.endsWith('/relationships/contacts')) {
      writes.push(`link ${JSON.parse(String(init.body)).data.id}`);
      return contactAnswers.shift()?.() ?? ok(204, null);
    }
    if (init?.method === 'DELETE' && url.includes('/relationships/contacts/')) {
      writes.push(`unlink ${url.slice(url.lastIndexOf('/') + 1)}`);
      return contactAnswers.shift()?.() ?? ok(204, null);
    }
    if (url.includes('/api/search/contacts')) return ok(200, CONTACT_SEARCH);
    if (url.startsWith(`/api/tasks/${task.id}/history`)) {
      return ok(200, {
        data: [FLAGGED_ENTRY],
        meta: { total_count: 1, page: 1, limit: 10, total_pages: 1 },
      });
    }
    if (url.includes('/api/user-settings')) {
      return ok(200, { data: { attributes: { timezone: 'UTC' } } });
    }
    if (url.includes('/api/task-lists')) return ok(200, listing);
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

  return { user: userEvent.setup(), patches, writes, moves, rerender };
}

type User = ReturnType<typeof userEvent.setup>;

const trigger = () => screen.getByRole('button', { name: /^Task details: / });
const panel = () => screen.getByRole('dialog', { name: 'Task' });
const flag = () => within(panel()).getByRole('switch', { name: 'Flag' });
const save = () => within(panel()).getByRole('button', { name: 'Save' });

const listField = () => within(panel()).getByRole('combobox', { name: 'List' });

async function open(user: User) {
  await user.click(trigger());
  return panel();
}

async function chooseList(user: User, name: string) {
  await waitFor(() => expect(listField()).toBeEnabled());
  await user.click(listField());
  await user.click(screen.getByRole('option', { name }));
}

const closed = () =>
  waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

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
    expect(
      within(details).getByRole('button', { name: 'History' })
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
  describe('its history', () => {
    const history = () =>
      within(panel()).getByRole('button', { name: 'History' });
    const historyDialog = () =>
      screen.findByRole('dialog', { name: 'History: Pack the tent' });

    it('sits left of Cancel task in the footer', async () => {
      const { user } = setup(DATED);
      const details = await open(user);

      const footer = within(details)
        .getAllByRole('button')
        .map(button => button.textContent);
      expect(footer.slice(-3)).toEqual(['History', 'Cancel task', 'Save']);
    });

    it('opens the task’s own history over the panel', async () => {
      const { user } = setup(DATED);
      await open(user);

      await user.click(history());

      const dialog = await historyDialog();
      expect(await within(dialog).findByText('Flagged')).toBeInTheDocument();
      expect(mockFetch).toHaveBeenCalledWith(
        expect.stringMatching(/^\/api\/tasks\/11\/history\?/),
        expect.anything()
      );
    });

    it('reads nothing until it is opened', async () => {
      const { user } = setup(DATED);
      await open(user);

      expect(
        mockFetch.mock.calls.some(([url]) => String(url).includes('/history'))
      ).toBe(false);
    });

    it('keeps the panel’s unsaved edits, and returns focus to History', async () => {
      const { user, writes } = setup(DATED);
      await open(user);
      await user.click(flag());

      await user.click(history());
      await historyDialog();
      await user.keyboard('{Escape}');

      await waitFor(() =>
        expect(
          screen.queryByRole('dialog', { name: 'History: Pack the tent' })
        ).not.toBeInTheDocument()
      );
      expect(panel()).toBeInTheDocument();
      expect(flag()).not.toBeChecked();
      expect(history()).toHaveFocus();
      expect(writes).toEqual([]);
    });
  });

  describe('its contacts', () => {
    const WITH_GRACE = createMockListTaskRead({
      id: '16',
      text: 'Return the harness',
      contacts: [{ id: 3, display_name: 'Grace Hopper' }],
    });
    const refused = () =>
      ok(409, { errors: [{ status: '409', detail: 'Refused' }] });
    const removeGrace = (user: User) =>
      user.click(
        within(panel()).getByRole('button', { name: 'Remove Grace Hopper' })
      );
    async function addAda(user: User) {
      await user.type(
        within(panel()).getByLabelText('Contacts (optional)'),
        'Ada'
      );
      await user.click(
        await screen.findByRole('button', { name: /Ada Lovelace/ })
      );
    }

    it('opens on the task’s contacts', async () => {
      const { user } = setup(WITH_GRACE);

      const details = await open(user);

      expect(
        within(details).getByRole('button', { name: 'Remove Grace Hopper' })
      ).toBeInTheDocument();
    });

    it('links a contact added, alone, then closes', async () => {
      const { user, writes } = setup(WITH_GRACE);
      await open(user);

      await addAda(user);
      await user.click(save());

      await closed();
      expect(writes).toEqual(['link 9']);
      expect(trigger()).toHaveFocus();
    });

    it('unlinks a contact removed', async () => {
      const { user, writes } = setup(WITH_GRACE);
      await open(user);

      await removeGrace(user);
      await user.click(save());

      await closed();
      expect(writes).toEqual(['unlink 3']);
    });

    it('hands focus to the search once a contact is removed', async () => {
      const { user } = setup(WITH_GRACE);
      await open(user);

      await removeGrace(user);

      expect(
        within(panel()).getByLabelText('Contacts (optional)')
      ).toHaveFocus();
    });

    it('sends nothing for contacts left as they were', async () => {
      const { user, writes } = setup(WITH_GRACE);
      await open(user);

      await addAda(user);
      await user.click(
        within(panel()).getByRole('button', { name: 'Remove Ada Lovelace' })
      );
      await user.click(save());

      await closed();
      expect(writes).toEqual([]);
    });

    it('sends the contact writes before the PATCH', async () => {
      const { user, writes, patches } = setup(WITH_GRACE);
      await open(user);

      await removeGrace(user);
      await addAda(user);
      await user.click(flag());
      await user.click(save());

      await closed();
      expect(writes).toEqual(['unlink 3', 'link 9', 'PATCH']);
      expect(patches).toEqual([{ flagged: true }]);
    });

    it('sends a contact change before Cancel task’s PATCH', async () => {
      const { user, writes, patches } = setup(WITH_GRACE);
      await open(user);

      await addAda(user);
      await user.click(
        within(panel()).getByRole('button', { name: 'Cancel task' })
      );

      await closed();
      expect(writes).toEqual(['link 9', 'PATCH']);
      expect(patches).toEqual([{ status: TaskStatus.CANCELLED }]);
    });

    it('stops at a refused link, keeping the panel and the choice', async () => {
      const { user, writes } = setup(WITH_GRACE, {
        contactAnswers: [refused],
      });
      await open(user);

      await addAda(user);
      await user.click(flag());
      await user.click(save());

      await waitFor(() => expect(save()).toBeEnabled());
      expect(writes).toEqual(['link 9']);
      expect(
        within(panel()).getByRole('button', { name: 'Remove Ada Lovelace' })
      ).toBeInTheDocument();
    });

    it('sends only what is still outstanding on a retry', async () => {
      const { user, writes } = setup(WITH_GRACE, {
        contactAnswers: [() => ok(204, null), refused],
      });
      await open(user);

      await removeGrace(user);
      await addAda(user);
      await user.click(save());
      await waitFor(() => expect(writes).toEqual(['unlink 3', 'link 9']));
      await waitFor(() => expect(save()).toBeEnabled());

      await user.click(save());

      await closed();
      expect(writes).toEqual(['unlink 3', 'link 9', 'link 9']);
    });

    it('sends only the PATCH on a retry once the links have landed', async () => {
      const { user, writes } = setup(WITH_GRACE, {
        patchResponse: Promise.resolve(refused()),
      });
      await open(user);

      await addAda(user);
      await user.click(flag());
      await user.click(save());
      await waitFor(() => expect(writes).toEqual(['link 9', 'PATCH']));
      await waitFor(() => expect(save()).toBeEnabled());

      await user.click(save());

      await waitFor(() => expect(writes).toEqual(['link 9', 'PATCH', 'PATCH']));
    });

    it('holds the panel for the whole chain of writes', async () => {
      let answer: (response: Response) => void = () => undefined;
      const { user } = setup(WITH_GRACE, {
        contactAnswers: [
          () =>
            new Promise<Response>(resolve => {
              answer = resolve;
            }),
        ],
      });
      const details = await open(user);

      await addAda(user);
      await user.click(save());

      await waitFor(() => expect(save()).toBeDisabled());
      expect(
        within(details).getByRole('button', { name: 'Remove Ada Lovelace' })
      ).toBeDisabled();
      await user.keyboard('{Escape}');
      expect(panel()).toBeInTheDocument();
      expect(
        within(details).getByRole('button', { name: 'Close' })
      ).toBeDisabled();

      answer(ok(204, null));
      await closed();
    });

    it('reports several links in one Save as one toast', async () => {
      const { user, writes } = setup(
        createMockListTaskRead({ id: '17', text: 'Book the hut' })
      );
      const success = jest.mocked(toast.success);
      success.mockClear();
      await open(user);

      await addAda(user);
      await user.type(
        within(panel()).getByLabelText('Contacts (optional)'),
        'Ben'
      );
      await user.click(await screen.findByRole('button', { name: /Ben Ito/ }));
      await user.click(save());
      await closed();

      expect(writes).toEqual(['link 9', 'link 10']);
      const ids = success.mock.calls.map(([, options]) => options?.id);
      expect(ids).toHaveLength(2);
      expect(ids[0]).toBeDefined();
      expect(ids[1]).toBe(ids[0]);
    });
  });

  describe('moving the task', () => {
    it('opens on the task’s list', async () => {
      const { user } = setup(DATED);
      await open(user);

      await waitFor(() => expect(listField()).toHaveTextContent('Packing'));
    });

    it('moves the task to another list, with no PATCH, then closes', async () => {
      const { user, writes, moves } = setup(DATED);
      await open(user);

      await chooseList(user, 'Groceries');
      await user.click(save());

      await closed();
      expect(writes).toEqual(['/api/tasks/11/move']);
      expect(moves).toEqual([
        { type: 'task-moves', attributes: { task_list_id: 8 } },
      ]);
      expect(trigger()).toHaveFocus();
    });

    it('saves its edits first, then moves the task', async () => {
      const { user, writes, patches } = setup(DATED);
      await open(user);

      await chooseList(user, 'Groceries');
      await user.click(flag());
      await user.click(save());

      await closed();
      expect(writes).toEqual(['PATCH', '/api/tasks/11/move']);
      expect(patches).toEqual([{ flagged: false }]);
    });

    it('sends no move when the PATCH is refused', async () => {
      const { user, writes } = setup(DATED, {
        patchResponse: Promise.resolve(
          ok(400, { errors: [{ detail: 'Refused.' }] })
        ),
      });
      await open(user);

      await chooseList(user, 'Groceries');
      await user.click(flag());
      await user.click(save());

      await waitFor(() => expect(save()).toBeEnabled());
      expect(writes).toEqual(['PATCH']);
      expect(listField()).toHaveTextContent('Groceries');
    });

    it('stays open with the list chosen when the move is refused', async () => {
      const { user, writes } = setup(DATED, {
        moveResponse: Promise.resolve(
          ok(409, { errors: [{ detail: 'Archived.' }] })
        ),
      });
      await open(user);

      await chooseList(user, 'Groceries');
      await user.click(save());

      await waitFor(() => expect(save()).toBeEnabled());
      expect(writes).toEqual(['/api/tasks/11/move']);
      expect(panel()).toBeInTheDocument();
      expect(listField()).toHaveTextContent('Groceries');
    });

    it('retries against what the refused Save already patched', async () => {
      const { user, writes, patches } = setup(DATED, {
        moveAnswers: [() => ok(409, { errors: [{ detail: 'Archived.' }] })],
      });
      await open(user);

      await user.click(flag());
      await chooseList(user, 'Groceries');
      await user.click(save());
      await waitFor(() => expect(save()).toBeEnabled());

      await user.click(flag());
      await user.click(save());

      await closed();
      expect(writes).toEqual([
        'PATCH',
        '/api/tasks/11/move',
        'PATCH',
        '/api/tasks/11/move',
      ]);
      expect(patches).toEqual([{ flagged: false }, { flagged: true }]);
    });

    it('cannot be dismissed while the move is out', async () => {
      let answer: (response: Response) => void = () => undefined;
      const { user } = setup(DATED, {
        moveResponse: new Promise<Response>(resolve => {
          answer = resolve;
        }),
      });
      await open(user);

      await chooseList(user, 'Groceries');
      await user.click(save());
      await waitFor(() => expect(save()).toBeDisabled());
      expect(listField()).toBeDisabled();

      await user.keyboard('{Escape}');
      expect(panel()).toBeInTheDocument();

      answer(ok(200, { data: DATED }));
      await closed();
    });

    it('offers the task’s own list when the listing lacks it', async () => {
      const { user } = setup(DATED, {
        listing: {
          data: [createMockTaskListSummary({ id: '8', name: 'Groceries' })],
        },
      });
      await open(user);

      await waitFor(() => expect(listField()).toBeEnabled());
      await user.click(listField());
      expect(
        screen.getAllByRole('option').map(option => option.textContent)
      ).toEqual(['Groceries', 'Packing', 'No list (journal task)']);
    });

    it('offers next copies, telling lists with one name apart', async () => {
      const { user } = setup(DATED, {
        listing: {
          data: [
            createMockTaskListSummary({
              id: '8',
              name: 'Packing',
              associated_journal: createMockTaskJournalRef({
                title: 'Hut trip',
                date: '2027-01-09',
              }),
            }),
          ],
        },
      });
      await open(user);

      await waitFor(() => expect(listField()).toBeEnabled());
      expect(listField()).toHaveTextContent('Packing — current list');
      await user.click(listField());
      expect(
        screen.getAllByRole('option').map(option => option.textContent)
      ).toEqual([
        'Packing — Hut trip · Sat 9 Jan',
        'Packing — current list',
        'No list (journal task)',
      ]);
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/task-lists?archived=active&include_next_copies=true',
        expect.anything()
      );
    });

    it('puts a journal-only task on a list, offering it no due', async () => {
      const { user, writes, moves } = setup(
        createMockTaskRead({
          id: '12',
          due_journal_id: 5,
          due_journal: createMockTaskJournalRef({ id: 5 }),
        })
      );
      const details = await open(user);
      expect(listField()).toHaveTextContent('No list (journal task)');

      await chooseList(user, 'Groceries');
      expect(
        within(details).queryByRole('group', { name: 'Due (optional)' })
      ).not.toBeInTheDocument();
      await user.click(save());

      await closed();
      expect(writes).toEqual(['/api/tasks/12/move']);
      expect(moves).toEqual([
        { type: 'task-moves', attributes: { task_list_id: 8 } },
      ]);
    });
  });

  describe('removing the task from its list', () => {
    const planning = createMockTaskJournalRef({ id: 3, title: 'Planning' });
    const hutTrip = createMockTaskJournalRef({
      id: 5,
      title: 'Hut trip',
      date: '2030-03-02',
    });
    const REMOVABLE = createMockListTaskRead({
      id: '15',
      text: 'Book the hut',
      creating_journal_id: 3,
      creating_journal: planning,
      due_journal_id: 5,
      due_journal: hutTrip,
    });
    const OVERDUE = {
      ...REMOVABLE,
      attributes: { ...REMOVABLE.attributes, overdue: true },
    };
    const confirm = () =>
      screen.getByRole('alertdialog', { name: 'Remove from its list?' });
    const LAPSE = /lapsed as soon as it leaves/;
    const NO_LIST = 'No list (journal task)';
    const removeFromList = (user: User) =>
      user.click(
        within(confirm()).getByRole('button', { name: 'Remove from list' })
      );

    it('asks first, and keeps the task on its list when told to', async () => {
      const { user, writes } = setup(REMOVABLE);
      const details = await open(user);

      await chooseList(user, NO_LIST);
      expect(
        within(details).queryByRole('group', { name: 'Due (optional)' })
      ).not.toBeInTheDocument();
      await user.click(save());

      expect(confirm()).toHaveTextContent(
        'It becomes a journal task, due in Hut trip.'
      );
      await user.click(
        within(confirm()).getByRole('button', { name: 'Keep on list' })
      );
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
      expect(panel()).toBeInTheDocument();
      expect(writes).toEqual([]);

      await user.click(save());
      await removeFromList(user);

      await closed();
      expect(writes).toEqual(['/api/tasks/15/remove-from-list']);
    });

    it('confirms first, then links a contact chosen with it, then removes', async () => {
      const { user, writes } = setup(REMOVABLE);
      await open(user);

      await user.type(
        within(panel()).getByLabelText('Contacts (optional)'),
        'Ada'
      );
      await user.click(
        await screen.findByRole('button', { name: /Ada Lovelace/ })
      );
      await chooseList(user, NO_LIST);
      await user.click(save());

      expect(confirm()).toBeInTheDocument();
      expect(writes).toEqual([]);
      await removeFromList(user);

      await closed();
      expect(writes).toEqual(['link 9', '/api/tasks/15/remove-from-list']);
    });

    it('asks nothing of the due it hides once No list is chosen', async () => {
      const { user, writes } = setup(REMOVABLE);
      const details = await open(user);

      await user.click(
        within(details).getByRole('button', { name: 'On a date' })
      );
      await chooseList(user, NO_LIST);
      await user.click(save());

      expect(confirm()).toBeInTheDocument();
      await removeFromList(user);
      await closed();
      expect(writes).toEqual(['/api/tasks/15/remove-from-list']);
    });

    it('still sends a due edit after a refused removal puts the task back', async () => {
      const { user, writes, patches } = setup(REMOVABLE, {
        removeResponse: Promise.resolve(
          ok(409, { errors: [{ detail: 'Not removable.' }] })
        ),
      });
      const details = await open(user);

      await user.click(
        within(details).getByRole('button', { name: 'No date' })
      );
      await user.click(flag());
      await chooseList(user, NO_LIST);
      await user.click(save());
      await removeFromList(user);
      await waitFor(() => expect(save()).toBeEnabled());

      await chooseList(user, 'Packing');
      await user.click(save());

      await closed();
      expect(writes).toEqual([
        'PATCH',
        '/api/tasks/15/remove-from-list',
        'PATCH',
      ]);
      expect(patches).toEqual([{ flagged: true }, { due_journal_id: null }]);
    });

    it('warns that a task past its due journal will lapse', async () => {
      const { user } = setup(OVERDUE);
      await open(user);

      await chooseList(user, NO_LIST);
      await user.click(save());

      expect(confirm()).toHaveTextContent(LAPSE);
    });

    it('gives no lapse warning for a due journal still ahead', async () => {
      const { user } = setup(REMOVABLE);
      await open(user);

      await chooseList(user, NO_LIST);
      await user.click(save());

      expect(confirm()).not.toHaveTextContent(LAPSE);
    });

    it('cancels the task, then removes it, with no lapse warning', async () => {
      const { user, writes, patches } = setup(OVERDUE);
      const details = await open(user);

      await chooseList(user, NO_LIST);
      await user.click(
        within(details).getByRole('button', { name: 'Cancel task' })
      );
      expect(confirm()).not.toHaveTextContent(LAPSE);
      await removeFromList(user);

      await closed();
      expect(writes).toEqual(['PATCH', '/api/tasks/15/remove-from-list']);
      expect(patches).toEqual([{ status: TaskStatus.CANCELLED }]);
    });

    it('cannot be dismissed while the removal is out', async () => {
      let answer: (response: Response) => void = () => undefined;
      const { user } = setup(REMOVABLE, {
        removeResponse: new Promise<Response>(resolve => {
          answer = resolve;
        }),
      });
      await open(user);

      await chooseList(user, NO_LIST);
      await user.click(save());
      await removeFromList(user);
      await waitFor(() => expect(save()).toBeDisabled());

      await user.keyboard('{Escape}');
      expect(panel()).toBeInTheDocument();

      answer(
        ok(200, {
          data: {
            ...REMOVABLE,
            attributes: {
              ...REMOVABLE.attributes,
              task_list_id: null,
              task_list: null,
            },
          },
        })
      );
      await closed();
    });

    it('says why a task without both journals cannot leave, and still offers the rest', async () => {
      const { user } = setup(DATED);
      const details = await open(user);

      await waitFor(() => expect(listField()).toBeEnabled());
      expect(listField()).toHaveAccessibleDescription(
        'Only a task with both a creating and a due journal can leave its list.'
      );
      await user.click(listField());
      expect(
        screen.getByRole('option', { name: 'No list (journal task)' })
      ).toHaveAttribute('aria-disabled', 'true');
      expect(
        screen.getByRole('option', { name: 'Groceries' })
      ).not.toHaveAttribute('aria-disabled');
      await user.keyboard('{Escape}');
      expect(
        within(details).getByRole('button', { name: 'Cancel task' })
      ).toBeEnabled();
    });
  });
});
