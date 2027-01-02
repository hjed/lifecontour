/**
 * Linking an existing list to a journal from the journal's own page, over the
 * real hooks and a stubbed `fetch`.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import { createQueryTestHarness, mockApiResponse } from '@/test-utils';
import {
  createMockTaskList,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import { createMockTaskJournalRef } from '../test-helpers';
import { LinkTaskListDialog } from '../LinkTaskListDialog';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const PACKING = createMockTaskListSummary({ id: '7', name: 'Packing' });
const HERE = createMockTaskListSummary({
  id: '8',
  name: 'Already here',
  associated_journal_id: 42,
});
const ELSEWHERE = createMockTaskListSummary({
  id: '9',
  name: 'Meeting prep',
  associated_journal_id: 12,
  associated_journal: createMockTaskJournalRef({
    id: 12,
    title: 'Club meeting',
    date: '2026-11-18',
  }),
});

const listing = (...lists: (typeof PACKING)[]) =>
  mockApiResponse({ data: lists, meta: { total: lists.length } });

const refusal = (status: number, code: string) =>
  mockApiResponse(
    { errors: [{ status: String(status), code, detail: 'Refused.' }] },
    { status }
  );

let answerListing: () => Response;
let answerLink: () => Promise<Response> | Response;

beforeEach(() => {
  jest.clearAllMocks();
  answerListing = () => listing(PACKING, HERE, ELSEWHERE);
  answerLink = () => mockApiResponse({ data: createMockTaskList() });
  mockFetch.mockImplementation((_, init) =>
    Promise.resolve(init?.method === 'PATCH' ? answerLink() : answerListing())
  );
});

async function openDialog() {
  const { wrapper } = createQueryTestHarness();
  render(<LinkTaskListDialog journalId='42' />, { wrapper });
  await userEvent.click(screen.getByRole('button', { name: 'Link a list' }));
  return within(await screen.findByRole('dialog', { name: 'Link a list' }));
}

type Dialog = Awaited<ReturnType<typeof openDialog>>;

const field = (dialog: Dialog) =>
  dialog.getByRole('combobox', { name: 'List' });

const submit = (dialog: Dialog) =>
  dialog.getByRole('button', { name: 'Link list' });

async function choose(dialog: Dialog, name: string) {
  await waitFor(() => expect(field(dialog)).toBeEnabled());
  await userEvent.click(field(dialog));
  await userEvent.click(await screen.findByRole('option', { name }));
}

const patches = () =>
  mockFetch.mock.calls
    .filter(([, init]) => init?.method === 'PATCH')
    .map(([url, init]) => [url, JSON.parse(String(init?.body))]);

describe('LinkTaskListDialog', () => {
  it('puts focus on the list field, though the lists arrive late', async () => {
    const dialog = await openDialog();

    await waitFor(() => expect(field(dialog)).toHaveFocus());
  });

  it('offers the active lists not already linked here', async () => {
    const dialog = await openDialog();
    await waitFor(() => expect(field(dialog)).toBeEnabled());

    await userEvent.click(field(dialog));

    const options = await screen.findAllByRole('option');
    expect(options.map(option => option.textContent)).toEqual([
      'Packing',
      'Meeting prep',
    ]);
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/task-lists?archived=active&include_next_copies=true',
      expect.anything()
    );
  });

  it('tells two lists with one name apart by their journals', async () => {
    answerListing = () =>
      listing(
        createMockTaskListSummary({ id: '7', name: 'Meeting prep' }),
        ELSEWHERE
      );
    const dialog = await openDialog();

    await choose(dialog, 'Meeting prep — Club meeting · Wed 18 Nov');
    await userEvent.click(submit(dialog));

    await waitFor(() => expect(patches()).toHaveLength(1));
    expect(patches()[0]?.[0]).toBe('/api/task-lists/9');
  });

  it('links the chosen list, closes and gives focus back', async () => {
    const dialog = await openDialog();
    expect(submit(dialog)).toBeDisabled();
    await choose(dialog, 'Packing');

    await userEvent.click(submit(dialog));

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(patches()).toEqual([
      [
        '/api/task-lists/7',
        {
          data: {
            type: 'task-lists',
            id: '7',
            attributes: { associated_journal_id: 42 },
          },
        },
      ],
    ]);
    expect(screen.getByRole('button', { name: 'Link a list' })).toHaveFocus();
  });

  it('names the journal a list would be taken from', async () => {
    const dialog = await openDialog();
    await choose(dialog, 'Packing');
    expect(dialog.queryByText(/linked to/i)).not.toBeInTheDocument();

    await choose(dialog, 'Meeting prep');

    expect(
      dialog.getByText(
        'Now linked to Club meeting · Wed 18 Nov. Linking it here removes it from there.'
      )
    ).toBeInTheDocument();
  });

  it('says when there is no list left to link', async () => {
    answerListing = () => listing(HERE);
    const dialog = await openDialog();

    expect(
      await dialog.findByText('You have no other active lists to link.')
    ).toBeInTheDocument();
  });

  it('offers to load the lists again after a failure', async () => {
    answerListing = () => refusal(500, 'INTERNAL_ERROR');
    const dialog = await openDialog();
    const retry = await dialog.findByRole('button', { name: 'Try again' });
    expect(dialog.queryByText(/no other active lists/)).not.toBeInTheDocument();

    answerListing = () => listing(PACKING);
    await userEvent.click(retry);

    await waitFor(() => expect(field(dialog)).toHaveFocus());
    await choose(dialog, 'Packing');
    expect(submit(dialog)).toBeEnabled();
  });

  it('marks the field when this journal no longer exists', async () => {
    answerLink = () => refusal(404, 'TASK_LIST_JOURNAL_NOT_FOUND');
    const dialog = await openDialog();
    await choose(dialog, 'Packing');

    await userEvent.click(submit(dialog));

    expect(
      await dialog.findByText('This journal no longer exists.')
    ).toBeInTheDocument();
    await waitFor(() => expect(field(dialog)).toHaveFocus());
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('drops a list archived meanwhile, and stays open to choose another', async () => {
    const dialog = await openDialog();
    await choose(dialog, 'Packing');
    answerListing = () => listing(ELSEWHERE);
    answerLink = () => refusal(409, 'TASK_LIST_ARCHIVED');

    await userEvent.click(submit(dialog));

    await waitFor(() =>
      expect(field(dialog)).toHaveTextContent('Choose a list')
    );
    expect(submit(dialog)).toBeDisabled();
    expect(toast.error).toHaveBeenCalledTimes(1);
  });

  it('cannot be closed while the link is being saved', async () => {
    answerLink = () => new Promise<Response>(() => undefined);
    const dialog = await openDialog();
    await choose(dialog, 'Packing');
    await userEvent.click(submit(dialog));

    await userEvent.keyboard('{Escape}');

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Cancel' })).toBeDisabled();
  });
});
