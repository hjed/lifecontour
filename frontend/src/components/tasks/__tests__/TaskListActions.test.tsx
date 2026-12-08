/**
 * @jest-environment jsdom
 */

/**
 * The list page header's actions menu: Rename and Change icon open the one
 * list form, each with focus where its action starts; Archive archives the
 * list at once; Delete… asks first; History opens the list's own history. An
 * archived list is read-only, so its menu offers History alone.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';

import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import { TooltipProvider } from '@/components/ui/tooltip';
import type { HistoryResource } from '@/types/history';
import { TaskListActions } from '../TaskListActions';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const PACKING = createMockTaskList({ name: 'Packing', icon: 'luggage' });

const RENAMED: HistoryResource = {
  type: 'task_list_history',
  id: '31',
  attributes: {
    entity_type: 'task_list',
    entity_id: 7,
    field_name: 'name',
    old_value: 'Packing list',
    new_value: 'Packing',
    changed_by: 'ui',
    source: 'ui',
    created_at: '2026-11-20T00:00:00Z',
  },
};

function renderActions({
  readOnly = false,
  list = PACKING,
}: { readOnly?: boolean; list?: typeof PACKING } = {}) {
  const fetchMock = jest.fn((url: string) =>
    Promise.resolve(
      url.startsWith('/api/task-lists/7/history')
        ? mockApiResponse({
            data: [RENAMED],
            meta: { total_count: 1, page: 1, limit: 10, total_pages: 1 },
          })
        : mockApiResponse({ data: createMockTaskList({ name: 'Camping' }) })
    )
  );
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  const user = userEvent.setup();
  const queryClient = createTestQueryClient();
  const actions = (isReadOnly: boolean) => (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <TaskListActions list={list} readOnly={isReadOnly} />
      </TooltipProvider>
    </QueryClientProvider>
  );
  const { rerender } = render(actions(readOnly));
  const becomeReadOnly = () => rerender(actions(true));
  const becomeEditable = () => rerender(actions(false));
  return { user, fetchMock, becomeReadOnly, becomeEditable };
}

const trigger = () => screen.getByRole('button', { name: 'List actions' });

async function choose(
  user: ReturnType<typeof userEvent.setup>,
  item: 'Rename' | 'Change icon'
) {
  await user.click(trigger());
  await user.click(await screen.findByRole('menuitem', { name: item }));
  await screen.findByRole('dialog', { name: 'Edit list' });
}

describe('TaskListActions', () => {
  it('offers Rename, Change icon, Link to a journal…, Archive, Delete… and History from a menu named List actions', async () => {
    const { user } = renderActions();

    expect(trigger()).toHaveAttribute('aria-haspopup', 'menu');
    await user.click(trigger());

    expect(
      screen.getAllByRole('menuitem').map(item => item.textContent?.trim())
    ).toEqual([
      'Rename',
      'Change icon',
      'Link to a journal…',
      'Archive',
      'Delete…',
      'History',
    ]);
  });

  async function openDelete(user: ReturnType<typeof userEvent.setup>) {
    await user.click(trigger());
    await user.click(await screen.findByRole('menuitem', { name: 'Delete…' }));
    return screen.findByRole('alertdialog', { name: 'Delete “Packing”?' });
  }

  it.each([
    [
      'Cancel',
      (user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) =>
        user.click(within(dialog).getByRole('button', { name: 'Cancel' })),
    ],
    [
      'Escape',
      (user: ReturnType<typeof userEvent.setup>) => user.keyboard('{Escape}'),
    ],
  ])(
    'asks before deleting, and %s sends nothing and gives focus back',
    async (_, dismiss) => {
      const { user, fetchMock } = renderActions();

      await dismiss(user, await openDelete(user));

      await waitFor(() =>
        expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      );
      expect(fetchMock).not.toHaveBeenCalled();
      expect(trigger()).toHaveFocus();
    }
  );

  it('offers an archived list its History alone', async () => {
    const { user } = renderActions({ readOnly: true });

    await user.click(trigger());

    expect(
      screen.getAllByRole('menuitem').map(item => item.textContent?.trim())
    ).toEqual(['History']);
    expect(
      screen.queryByRole('button', { name: 'Link to a journal' })
    ).not.toBeInTheDocument();
  });

  it('opens the list’s own history, worded as a list’s', async () => {
    const { user, fetchMock } = renderActions();

    await user.click(trigger());
    await user.click(await screen.findByRole('menuitem', { name: 'History' }));

    const dialog = await screen.findByRole('dialog', {
      name: 'History: Packing',
    });
    expect(
      await within(dialog).findByText(
        'Renamed from “Packing list” to “Packing”'
      )
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/^\/api\/task-lists\/7\/history\?/),
      expect.anything()
    );
  });

  it('reads nothing until History is opened', async () => {
    const { user, fetchMock } = renderActions();

    await user.click(trigger());

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('gives focus back to List actions when the history is closed', async () => {
    const { user } = renderActions({ readOnly: true });

    await user.click(trigger());
    await user.click(await screen.findByRole('menuitem', { name: 'History' }));
    await screen.findByRole('dialog', { name: 'History: Packing' });
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(trigger()).toHaveFocus();
  });

  it('opens the list form on the name to rename', async () => {
    const { user } = renderActions();

    await choose(user, 'Rename');

    const name = screen.getByRole('textbox', { name: 'Name' });
    expect(name).toHaveValue('Packing');
    await waitFor(() => expect(name).toHaveFocus());
  });

  it('opens the same form on the chosen icon to change it', async () => {
    const { user } = renderActions();

    await choose(user, 'Change icon');

    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue(
      'Packing'
    );
    await waitFor(() =>
      expect(screen.getByRole('radio', { name: 'Luggage' })).toHaveFocus()
    );
  });

  it('gives focus back to List actions when the form is dismissed', async () => {
    const { user } = renderActions();

    await choose(user, 'Rename');
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(trigger()).toHaveFocus();
  });

  it('gives focus back to List actions when the list turns read-only under the form', async () => {
    const { user, becomeReadOnly } = renderActions();

    await choose(user, 'Rename');
    becomeReadOnly();

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    await waitFor(() => expect(trigger()).toHaveFocus());
  });

  it('does not reopen the form when the list is unarchived again', async () => {
    const { user, becomeReadOnly, becomeEditable } = renderActions();

    await choose(user, 'Rename');
    becomeReadOnly();
    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    becomeEditable();

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('gives focus back to List actions after a save', async () => {
    const { user, fetchMock } = renderActions();

    await choose(user, 'Change icon');
    await user.click(screen.getByRole('radio', { name: 'Tent' }));
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(trigger()).toHaveFocus();
  });

  describe('the journal link', () => {
    const LINKED = createMockTaskList({
      name: 'Packing',
      associated_journal_id: 12,
      associated_journal: {
        id: 12,
        title: 'Club meeting',
        date: '2026-11-18',
        cancelled: false,
      },
    });

    it('offers Change journal once the list is linked, beside the menu and in it', async () => {
      const { user } = renderActions({ list: LINKED });

      expect(
        screen.getByRole('button', { name: 'Change journal' })
      ).toBeInTheDocument();
      await user.click(trigger());
      expect(
        screen.getByRole('menuitem', { name: 'Change journal…' })
      ).toBeInTheDocument();
    });

    it('opens from the header button and gives focus back to it', async () => {
      const { user } = renderActions();
      const button = screen.getByRole('button', { name: 'Link to a journal' });

      await user.click(button);
      await screen.findByRole('dialog', {
        name: 'Link “Packing” to a journal',
      });
      await user.keyboard('{Escape}');

      await waitFor(() =>
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      );
      expect(button).toHaveFocus();
    });

    it('opens from the menu and gives focus back to List actions', async () => {
      const { user } = renderActions();

      await user.click(trigger());
      await user.click(
        await screen.findByRole('menuitem', { name: 'Link to a journal…' })
      );
      await screen.findByRole('dialog', {
        name: 'Link “Packing” to a journal',
      });
      await user.keyboard('{Escape}');

      await waitFor(() =>
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      );
      expect(trigger()).toHaveFocus();
    });

    it('does not reopen the picker when the list is unarchived again', async () => {
      const { user, becomeReadOnly, becomeEditable } = renderActions();

      await user.click(
        screen.getByRole('button', { name: 'Link to a journal' })
      );
      await screen.findByRole('dialog', {
        name: 'Link “Packing” to a journal',
      });
      becomeReadOnly();
      await waitFor(() =>
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      );
      becomeEditable();

      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('hands focus to List actions when the list turns read-only under the header button', () => {
      const { becomeReadOnly } = renderActions();
      screen.getByRole('button', { name: 'Link to a journal' }).focus();

      becomeReadOnly();

      expect(
        screen.queryByRole('button', { name: 'Link to a journal' })
      ).not.toBeInTheDocument();
      expect(trigger()).toHaveFocus();
    });
  });
});
