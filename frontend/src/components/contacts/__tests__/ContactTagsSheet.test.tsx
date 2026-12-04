/**
 * @jest-environment jsdom
 */

/**
 * The contact binding of the phone Tags sheet: its tree comes from
 * `GET /api/tags` through the real React Query hook, so `fetch` is the only
 * thing mocked below the component (and the router, which has no jsdom
 * implementation).
 */

import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ContactTagsSheet } from '../ContactTagsSheet';
import { renderWithQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

jest.mock('next/navigation', () => ({
  usePathname: () => '/contacts',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: jest.fn() }),
}));

const TAGS_BODY = {
  data: [
    {
      id: '7',
      type: 'tags',
      attributes: { name: 'Family', color: '#FF0000', parent_id: null },
    },
    {
      id: '12',
      type: 'tags',
      attributes: { name: 'Cousins', color: '#00FF00', parent_id: 7 },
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
    sheet: await screen.findByRole('dialog', { name: 'Contact tags' }),
  };
}

describe('ContactTagsSheet', () => {
  beforeEach(() => {
    mockFetch.mockReset();
  });

  it('nests the contact tags by their parent, each filtering the contacts', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<ContactTagsSheet />);
    const { user, sheet } = await openSheet();

    expect(
      await within(sheet).findByRole('link', { name: 'Family' })
    ).toHaveAttribute('href', '/contacts?tag=7');
    expect(within(sheet).queryByRole('link', { name: 'Cousins' })).toBeNull();

    await user.click(
      within(sheet).getByRole('button', { name: 'Expand Family' })
    );

    expect(
      within(sheet).getByRole('link', { name: 'Cousins' })
    ).toHaveAttribute('href', '/contacts?tag=12');
    expect(sheet).toHaveAccessibleDescription(
      'Tap a tag to filter contacts. Press and hold to rename, move or delete it.'
    );
  });

  it('retries a failed listing', async () => {
    mockFetch.mockResolvedValue(
      mockApiResponse({ errors: [{ detail: 'Unavailable' }] }, { status: 503 })
    );
    renderWithQueryClient(<ContactTagsSheet />);
    const { user, sheet } = await openSheet();

    expect(await within(sheet).findByRole('alert')).toHaveTextContent(
      "Couldn't load contact tags."
    );
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    await user.click(within(sheet).getByRole('button', { name: 'Retry' }));

    expect(
      await within(sheet).findByRole('link', { name: 'Family' })
    ).toBeInTheDocument();
  });

  it('opens the contact Create Tag dialog from New tag, over the sheet', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<ContactTagsSheet />);
    const { user, sheet } = await openSheet();
    await within(sheet).findByRole('link', { name: 'Family' });

    await user.click(within(sheet).getByRole('button', { name: 'New tag' }));

    expect(
      await screen.findByRole('dialog', { name: 'Create Tag' })
    ).toHaveAccessibleDescription('Add a new tag to organize your contacts.');
    expect(sheet).toBeInTheDocument();
  });

  it('opens Edit Tag from the tag menu and returns to the tag when it is dismissed', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(TAGS_BODY));
    renderWithQueryClient(<ContactTagsSheet />);
    const { user, sheet } = await openSheet();

    const family = await within(sheet).findByRole('link', { name: 'Family' });
    fireEvent.contextMenu(family);
    await user.click(await screen.findByRole('menuitem', { name: 'Edit Tag' }));

    const dialog = await screen.findByRole('dialog', { name: 'Edit Tag' });
    expect(within(dialog).getByLabelText('Name')).toHaveValue('Family');
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Edit Tag' })).toBeNull()
    );
    expect(
      screen.getByRole('dialog', { name: 'Contact tags' })
    ).toBeInTheDocument();
    expect(family).toHaveFocus();
  });
});
