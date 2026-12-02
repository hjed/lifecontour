/**
 * @jest-environment jsdom
 */

/**
 * The journal binding of the phone Tags sheet: its tree comes from
 * `GET /api/journals/tags` through the real React Query hook, so `fetch` is
 * the only thing mocked below the component (and the router, which has no
 * jsdom implementation).
 */

import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalTagsSheet } from '../JournalTagsSheet';
import { renderWithQueryClient } from '../test-helpers';
import { mockApiResponse } from '@/test-utils';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

jest.mock('next/navigation', () => ({
  usePathname: () => '/journals',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: jest.fn() }),
}));

const TAGS_BODY = {
  data: [
    {
      id: 'club',
      type: 'journal-tags',
      attributes: { name: 'Club', color: '#FF0000', parent_id: null },
    },
    {
      id: 'trips',
      type: 'journal-tags',
      attributes: { name: 'Trips', color: '#00FF00', parent_id: 'club' },
    },
  ],
};

async function openSheet(): Promise<{
  user: ReturnType<typeof userEvent.setup>;
  sheet: HTMLElement;
}> {
  const user = userEvent.setup();
  await user.click(screen.getByRole('button', { name: 'Tags' }));
  return {
    user,
    sheet: await screen.findByRole('dialog', { name: 'Journal tags' }),
  };
}

describe('JournalTagsSheet', () => {
  beforeEach(() => {
    mockFetch.mockReset();
  });

  it('nests the journal tags by their parent', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<JournalTagsSheet />);
    const { user, sheet } = await openSheet();

    expect(
      await within(sheet).findByRole('link', { name: 'Club' })
    ).toHaveAttribute('href', '/journals?tag=club');
    expect(within(sheet).queryByRole('link', { name: 'Trips' })).toBeNull();

    await user.click(
      within(sheet).getByRole('button', { name: 'Expand Club' })
    );

    expect(within(sheet).getByRole('link', { name: 'Trips' })).toHaveAttribute(
      'href',
      '/journals?tag=trips'
    );
    expect(sheet).toHaveAccessibleDescription(
      'Tap a tag to filter journals. Press and hold to rename, move or delete it.'
    );
  });

  it('retries a failed listing', async () => {
    mockFetch.mockResolvedValue(
      mockApiResponse({ errors: [{ detail: 'Unavailable' }] }, { status: 503 })
    );
    renderWithQueryClient(<JournalTagsSheet />);
    const { user, sheet } = await openSheet();

    expect(await within(sheet).findByRole('alert')).toHaveTextContent(
      "Couldn't load journal tags."
    );
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    await user.click(within(sheet).getByRole('button', { name: 'Retry' }));

    expect(
      await within(sheet).findByRole('link', { name: 'Club' })
    ).toBeInTheDocument();
  });

  it('creates a journal tag from New tag, with a parent to choose', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<JournalTagsSheet />);
    const { user, sheet } = await openSheet();
    await within(sheet).findByRole('link', { name: 'Club' });

    await user.click(within(sheet).getByRole('button', { name: 'New tag' }));

    const dialog = await screen.findByRole('dialog', { name: 'Create Tag' });
    expect(within(dialog).getByLabelText('Parent Tag')).toBeInTheDocument();
    expect(sheet).toBeInTheDocument();
  });

  it('returns focus to New tag when the create dialog is dismissed', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<JournalTagsSheet />);
    const { user, sheet } = await openSheet();
    await within(sheet).findByRole('link', { name: 'Club' });
    const newTag = within(sheet).getByRole('button', { name: 'New tag' });

    await user.click(newTag);
    await screen.findByRole('dialog', { name: 'Create Tag' });
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Create Tag' })).toBeNull()
    );
    expect(newTag).toHaveFocus();
  });

  it('opens Edit Tag from the tag menu and returns to the tag when it is dismissed', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<JournalTagsSheet />);
    const { user, sheet } = await openSheet();

    const club = await within(sheet).findByRole('link', { name: 'Club' });
    fireEvent.contextMenu(club);
    await user.click(await screen.findByRole('menuitem', { name: 'Edit Tag' }));

    const dialog = await screen.findByRole('dialog', { name: 'Edit Tag' });
    expect(within(dialog).getByLabelText('Name')).toHaveValue('Club');
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Edit Tag' })).toBeNull()
    );
    expect(
      screen.getByRole('dialog', { name: 'Journal tags' })
    ).toBeInTheDocument();
    expect(club).toHaveFocus();
  });
});
