/**
 * @jest-environment jsdom
 */

/**
 * Linking a list to a journal: one dialog that links, changes and removes the
 * list's journal. Rendered over a real `QueryClient` with `fetch` mocked,
 * inside a host that owns `open` the way the header's actions do.
 */

import { useRef, useState } from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { toast } from 'sonner';

import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import type { TaskJournalRef } from '@/types/tasks';
import { TaskListJournalDialog } from '../TaskListJournalDialog';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'Australia/Sydney',
}));
jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

const CLUB_MEETING: TaskJournalRef = {
  id: 12,
  title: 'Club meeting',
  date: '2026-11-18',
  cancelled: false,
};

/** Starts at Sydney midnight on Wed 18 Nov: Tue 17 Nov in UTC. */
const HUT_TRIP = {
  type: 'journals',
  id: '4',
  attributes: {
    title: 'Hut trip',
    event_date_range: {
      start: '2026-11-17T13:00:00Z',
      end: '2026-11-18T13:00:00Z',
    },
  },
};

const CLUB_RESULT = {
  type: 'journals',
  id: '12',
  attributes: {
    title: 'Club meeting',
    event_date_range: {
      start: '2026-11-18T08:00:00Z',
      end: '2026-11-18T10:00:00Z',
    },
  },
};

function list(journal: TaskJournalRef | null) {
  return createMockTaskList({
    id: '7',
    name: 'House',
    associated_journal_id: journal?.id ?? null,
    associated_journal: journal,
  });
}

type Patch = () => Promise<Response> | Response;

function answer(patch: Patch = () => mockApiResponse({ data: list(null) })) {
  const fetchMock = jest.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/api/journals?search=')) {
      return Promise.resolve(
        mockApiResponse({ data: [HUT_TRIP, CLUB_RESULT], meta: {} })
      );
    }
    if (url === '/api/task-lists/7' && init?.method === 'PATCH') {
      return Promise.resolve(patch());
    }
    return Promise.resolve(mockApiResponse({ data: list(null) }));
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function refusal(status: number, code: string, detail: string, meta?: object) {
  return mockApiResponse(
    { errors: [{ status: String(status), code, detail, meta }] },
    { status }
  );
}

function held(): { respond: Patch; release: (response: Response) => void } {
  let release: (response: Response) => void = () => undefined;
  const pending = new Promise<Response>(resolve => {
    release = resolve;
  });
  return { respond: () => pending, release };
}

function patchBodies(fetchMock: jest.Mock): unknown[] {
  return fetchMock.mock.calls
    .filter(([, init]) => (init as RequestInit | undefined)?.method === 'PATCH')
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
}

function Host({ journal }: { readonly journal: TaskJournalRef | null }) {
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={opener} type='button' onClick={() => setOpen(true)}>
        Open
      </button>
      <TaskListJournalDialog
        list={list(journal)}
        open={open}
        onOpenChange={setOpen}
        returnFocusTo={() => opener.current}
      />
    </>
  );
}

function finishExitAnimation() {
  const content = document.querySelector('[role="dialog"]');
  const end = new Event('animationend');
  Object.defineProperty(end, 'animationName', { value: 'exit' });
  act(() => {
    content?.dispatchEvent(end);
  });
}

async function renderOpen(journal: TaskJournalRef | null = null) {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <Host journal={journal} />
    </QueryClientProvider>
  );
  await user.click(screen.getByRole('button', { name: 'Open' }));
  await screen.findByRole('dialog');
  return user;
}

const search = () => screen.getByRole('combobox', { name: 'Journal' });
const linkButton = () => screen.getByRole('button', { name: 'Link journal' });

async function choose(title: string) {
  fireEvent.change(search(), { target: { value: title.slice(0, 3) } });
  const option = await screen.findByRole('option', {
    name: new RegExp(title),
  });
  fireEvent.click(within(option).getByRole('button'));
}

describe('TaskListJournalDialog', () => {
  beforeEach(() => {
    jest.mocked(toast.error).mockClear();
  });

  it('opens on the journal search, described, with Link journal unarmed', async () => {
    answer();
    await renderOpen();

    const dialog = screen.getByRole('dialog', {
      name: 'Link “House” to a journal',
    });
    expect(dialog).toHaveAccessibleDescription(
      'The list shows its journal. Its tasks keep their own dates.'
    );
    expect(search()).toHaveFocus();
    expect(linkButton()).toBeDisabled();
    for (const element of dialog.querySelectorAll('[aria-describedby]')) {
      for (const id of element.getAttribute('aria-describedby')!.split(' ')) {
        expect(document.getElementById(id)).not.toBeNull();
      }
    }
  });

  it('dates each result in the user’s timezone', async () => {
    answer();
    await renderOpen();

    fireEvent.change(search(), { target: { value: 'Hut' } });

    expect(
      await screen.findByRole('option', { name: /Hut trip/ })
    ).toHaveTextContent('Wed 18 Nov');
  });

  it('links the chosen journal, then closes with focus back on the opener', async () => {
    const fetchMock = answer(() =>
      mockApiResponse({ data: list(CLUB_MEETING) })
    );
    const user = await renderOpen();

    await choose('Hut trip');
    expect(linkButton()).toBeEnabled();
    await user.click(linkButton());

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    finishExitAnimation();
    expect(patchBodies(fetchMock)).toEqual([
      {
        data: {
          type: 'task-lists',
          id: '7',
          attributes: { associated_journal_id: 4 },
        },
      },
    ]);
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();
  });

  it('shows the current journal, leaves it out of the results, and removes it', async () => {
    const fetchMock = answer();
    const user = await renderOpen(CLUB_MEETING);

    expect(screen.getByText('Currently linked to')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Club meeting · Wed 18 Nov' })
    ).toHaveAttribute('href', '/journals/12');
    fireEvent.change(search(), { target: { value: 'Clu' } });
    await screen.findByRole('option', { name: /Hut trip/ });
    expect(
      screen.queryByRole('option', { name: /Club meeting/ })
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Remove link' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(patchBodies(fetchMock)).toEqual([
      {
        data: {
          type: 'task-lists',
          id: '7',
          attributes: { associated_journal_id: null },
        },
      },
    ]);
  });

  it('offers no Remove link while nothing is linked', async () => {
    answer();
    await renderOpen();

    expect(
      screen.queryByRole('button', { name: 'Remove link' })
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Currently linked to')).not.toBeInTheDocument();
  });

  it('sends nothing on Cancel or Escape, and gives focus back', async () => {
    const fetchMock = answer();
    const user = await renderOpen();

    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    finishExitAnimation();
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();

    await user.click(screen.getByRole('button', { name: 'Open' }));
    await screen.findByRole('dialog');
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    expect(patchBodies(fetchMock)).toEqual([]);
  });

  it('holds the dialog open and locked while the link is out', async () => {
    const write = held();
    answer(write.respond);
    const user = await renderOpen(CLUB_MEETING);

    await choose('Hut trip');
    await user.click(linkButton());

    expect(linkButton()).toBeDisabled();
    expect(linkButton()).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Remove link' })).toBeDisabled();
    expect(search()).toBeDisabled();
    await user.keyboard('{Escape}');
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    act(() => write.release(mockApiResponse({ data: list(null) })));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('marks the field when the journal has gone, with no toast, and keeps the dialog', async () => {
    answer(() =>
      refusal(404, 'TASK_LIST_JOURNAL_NOT_FOUND', 'Journal not found', {
        field: 'associated_journal_id',
      })
    );
    const user = await renderOpen();

    await choose('Hut trip');
    await user.click(linkButton());

    expect(
      await screen.findByText('That journal no longer exists. Choose another.')
    ).toBeInTheDocument();
    expect(search()).toHaveAttribute('aria-invalid', 'true');
    expect(search()).toHaveFocus();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('closes when the list has been archived, saying so', async () => {
    answer(() =>
      refusal(409, 'TASK_LIST_ARCHIVED', 'Unarchive the list first')
    );
    const user = await renderOpen();

    await choose('Hut trip');
    await user.click(linkButton());

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(toast.error).toHaveBeenCalledWith('Unarchive the list first');
  });

  it('keeps the choice after any other failure', async () => {
    answer(() => refusal(500, 'INTERNAL', 'Something went wrong'));
    const user = await renderOpen();

    await choose('Hut trip');
    await user.click(linkButton());

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Something went wrong')
    );
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(search()).toHaveValue('Hut trip');
    expect(linkButton()).toBeEnabled();
    await waitFor(() => expect(search()).toHaveFocus());
  });

  it('unarms Link journal once the chosen title is typed over', async () => {
    answer();
    await renderOpen();

    await choose('Hut trip');
    fireEvent.change(search(), { target: { value: 'Hut tri' } });

    expect(linkButton()).toBeDisabled();
  });
});
