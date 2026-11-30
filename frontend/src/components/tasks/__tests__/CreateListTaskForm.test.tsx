/**
 * @jest-environment jsdom
 */

/**
 * The list-task create form: the request it sends for an existing list, what
 * it requires before sending, and what it tells its host.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';

import { CreateListTaskForm } from '../CreateListTaskForm';
import {
  createMockJournal,
  createTestQueryClient,
} from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import { addDaysToIsoDate, todayIn } from '@/lib/future-journals';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

// `jest.setup.ts` trims `@/lib/constants` to the auth endpoints.
jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const ok = (status: number, body: unknown) => mockApiResponse(body, { status });

const LISTS = {
  data: [
    createMockTaskList({ id: '3', name: 'Packing' }),
    createMockTaskList({ id: '7', name: 'Errands' }),
  ],
};

const DUE_JOURNAL = 42;
const dueJournalDate = addDaysToIsoDate(todayIn('UTC'), 3);
const FUTURE_JOURNALS = {
  data: [
    {
      ...createMockJournal({
        title: 'Weekly review',
        event_date_range: {
          start: `${dueJournalDate}T12:00:00Z`,
          end: `${dueJournalDate}T13:00:00Z`,
        },
      }),
      id: String(DUE_JOURNAL),
    },
  ],
  meta: { total: 1 },
};

const CONTACTS = {
  data: [
    {
      type: 'contacts',
      id: '9',
      attributes: { first_name: 'Ada', last_name: 'Lovelace' },
    },
  ],
};

const CREATED = {
  data: {
    type: 'tasks',
    id: '99',
    attributes: { text: 'Tent', status: 'not_done', task_list_id: 3 },
  },
};

interface Post {
  readonly url: string;
  readonly body: unknown;
  /** `onBusyChange` calls made by the time the request left. */
  readonly busyCalls: readonly boolean[];
}

function setup({
  createResponse,
}: { readonly createResponse?: Promise<Response> | Response } = {}) {
  const onCreated = jest.fn<void, []>();
  const onCancel = jest.fn<void, []>();
  const onBusyChange = jest.fn<void, [boolean]>();
  const posts: Post[] = [];

  mockFetch.mockImplementation(async (input, init) => {
    const url = String(input);
    if (init?.method === 'POST') {
      posts.push({
        url,
        body: JSON.parse(String(init.body)),
        busyCalls: onBusyChange.mock.calls.map(([busy]) => busy),
      });
      return createResponse ?? ok(201, CREATED);
    }
    if (url.includes('/api/user-settings')) {
      return ok(200, { data: { attributes: { timezone: 'UTC' } } });
    }
    if (url.includes('/api/search/contacts')) return ok(200, CONTACTS);
    if (url.includes('/api/task-lists')) return ok(200, LISTS);
    if (url.includes('/api/journals')) return ok(200, FUTURE_JOURNALS);
    throw new Error(`unexpected request: ${url}`);
  });

  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <CreateListTaskForm
        onCreated={onCreated}
        onCancel={onCancel}
        onBusyChange={onBusyChange}
      />
    </QueryClientProvider>
  );

  return { user: userEvent.setup(), onCreated, onCancel, onBusyChange, posts };
}

type User = ReturnType<typeof userEvent.setup>;

async function chooseList(user: User, name: string) {
  const trigger = screen.getByRole('combobox', { name: 'List' });
  await waitFor(() => expect(trigger).toBeEnabled());
  await user.click(trigger);
  await user.click(screen.getByRole('option', { name }));
}

const submit = (user: User) =>
  user.click(screen.getByRole('button', { name: 'Create task' }));

const attributesOf = (post: Post | undefined) =>
  (post?.body as { data: { attributes: unknown } }).data.attributes;

describe('CreateListTaskForm', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('creates an undated task at the bottom of the chosen list', async () => {
    const { user, posts } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Errands');
    await submit(user);

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]?.url).toMatch(/\/api\/task-lists\/7\/tasks$/);
    expect(attributesOf(posts[0])).toEqual({ text: 'Tent' });
  });

  it('sends a due date, the flag and the icon', async () => {
    const { user, posts } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Packing');
    await user.click(screen.getByRole('button', { name: 'On a date' }));
    fireEvent.change(screen.getByLabelText('Due date'), {
      target: { value: '2030-02-14' },
    });
    await user.click(screen.getByRole('button', { name: 'Flag' }));
    await user.click(screen.getByRole('button', { name: 'Icon' }));
    await user.click(screen.getByRole('radio', { name: 'Luggage' }));
    await user.keyboard('{Escape}');
    await submit(user);

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]?.url).toMatch(/\/api\/task-lists\/3\/tasks$/);
    expect(attributesOf(posts[0])).toEqual({
      text: 'Tent',
      due_date: '2030-02-14',
      flagged: true,
      icon: 'luggage',
    });
  });

  it('sends a due journal', async () => {
    const { user, posts } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Packing');
    await user.click(screen.getByRole('button', { name: 'In a journal' }));
    await user.click(
      await screen.findByTestId(`future-journal-option-${DUE_JOURNAL}`)
    );
    await submit(user);

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(attributesOf(posts[0])).toEqual({
      text: 'Tent',
      due_journal_id: DUE_JOURNAL,
    });
  });

  it('sends the contacts chosen', async () => {
    const { user, posts } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Packing');
    await user.type(screen.getByLabelText('Contacts (optional)'), 'Ada');
    await user.click(
      await screen.findByRole('button', { name: /Ada Lovelace/ })
    );
    await submit(user);

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(attributesOf(posts[0])).toEqual({
      text: 'Tent',
      contact_ids: [9],
    });
  });

  it('requires the text and a list, and sends nothing without them', async () => {
    const { user, posts } = setup();

    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'List' })).toBeEnabled()
    );
    await submit(user);

    expect(await screen.findByText('Say what needs doing.')).toBeVisible();
    expect(screen.getByText('Choose a list.')).toBeVisible();
    expect(posts).toHaveLength(0);
  });

  it.each([
    ['On a date', 'Choose the day this task is due.'],
    ['In a journal', 'Choose the journal this task is due in.'],
  ])('requires what %s needs', async (kind, message) => {
    const { user, posts } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Packing');
    await user.click(screen.getByRole('button', { name: kind }));
    await submit(user);

    expect(await screen.findByText(message)).toBeVisible();
    expect(posts).toHaveLength(0);
    // Focus moves into the field, so its message is announced.
    expect(
      screen.getByLabelText(kind === 'On a date' ? 'Due date' : 'Due journal')
    ).toHaveFocus();
  });

  it('moves focus to the list when it is the first field missing', async () => {
    const { user } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'List' })).toBeEnabled()
    );
    await submit(user);

    expect(await screen.findByText('Choose a list.')).toBeVisible();
    expect(screen.getByRole('combobox', { name: 'List' })).toHaveFocus();
  });

  /**
   * Reported before the request leaves, not on the render after: a host that
   * refuses to close while busy would otherwise have a moment in which it
   * closes over a write that is already on its way.
   */
  it('reports busy before the request leaves, then tells its host', async () => {
    const { user, posts, onBusyChange, onCreated } = setup();

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Packing');
    await submit(user);

    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(posts[0]?.busyCalls).toEqual([true]);
    expect(onBusyChange).toHaveBeenLastCalledWith(false);
  });

  it('does not report a refused create as created', async () => {
    const { user, onCreated, onBusyChange } = setup({
      createResponse: ok(422, {
        errors: [{ status: '422', code: 'SOMETHING_ELSE', detail: 'No.' }],
      }),
    });

    await user.type(screen.getByLabelText('What needs doing'), 'Tent');
    await chooseList(user, 'Packing');
    await submit(user);

    await waitFor(() => expect(onBusyChange).toHaveBeenLastCalledWith(false));
    expect(onCreated).not.toHaveBeenCalled();
    expect(screen.getByLabelText('What needs doing')).toHaveValue('Tent');
  });

  it('hands Cancel to its host and writes nothing', async () => {
    const { user, onCancel, posts } = setup();

    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(posts).toHaveLength(0);
  });
});
