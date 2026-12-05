/**
 * @jest-environment jsdom
 */

/**
 * Each section's binding of the phone Tags sheet (journal tags, contact tags):
 * its tree comes from the section's tag listing through the real React Query
 * hook, so `fetch` is the only thing mocked below the component (and the
 * router, which has no jsdom implementation).
 */

import type { ComponentType, ReactElement } from 'react';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ContactTagsSheet } from '@/components/contacts/ContactTagsSheet';
import { JournalTagsSheet } from '@/components/journals/JournalTagsSheet';
import { renderWithQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';

globalThis.fetch = jest.fn();
const mockFetch = globalThis.fetch as jest.MockedFunction<typeof fetch>;

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

jest.mock('next/navigation', () => ({
  usePathname: () => '/',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: jest.fn() }),
}));

/** A section's sheet and the listing that feeds it: a parent with a child. */
interface SectionCase {
  readonly section: string;
  readonly Sheet: ComponentType<{ readonly trigger?: ReactElement }>;
  readonly sheetTitle: string;
  readonly description: string;
  readonly errorLabel: string;
  readonly tagsBody: unknown;
  readonly parent: { readonly name: string; readonly href: string };
  readonly child: { readonly name: string; readonly href: string };
}

const SECTIONS: readonly SectionCase[] = [
  {
    section: 'journals',
    Sheet: JournalTagsSheet,
    sheetTitle: 'Journal tags',
    description:
      'Tap a tag to filter journals. Press and hold to rename, move or delete it.',
    errorLabel: "Couldn't load journal tags.",
    tagsBody: {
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
    },
    parent: { name: 'Club', href: '/journals?tag=club' },
    child: { name: 'Trips', href: '/journals?tag=trips' },
  },
  {
    section: 'contacts',
    Sheet: ContactTagsSheet,
    sheetTitle: 'Contact tags',
    description:
      'Tap a tag to filter contacts. Press and hold to rename, move or delete it.',
    errorLabel: "Couldn't load contact tags.",
    tagsBody: {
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
    },
    parent: { name: 'Family', href: '/contacts?tag=7' },
    child: { name: 'Cousins', href: '/contacts?tag=12' },
  },
];

async function openSheet(sheetTitle: string): Promise<{
  user: ReturnType<typeof userEvent.setup>;
  sheet: HTMLElement;
}> {
  const user = userEvent.setup();
  await user.click(screen.getByRole('button', { name: 'Tags' }));
  return {
    user,
    sheet: await screen.findByRole('dialog', { name: sheetTitle }),
  };
}

describe.each(SECTIONS)('$section Tags sheet', testCase => {
  const { Sheet, sheetTitle, parent, child } = testCase;

  beforeEach(() => {
    mockFetch.mockReset();
  });

  async function renderOpenSheet(): ReturnType<typeof openSheet> {
    mockFetch.mockResolvedValue(mockApiResponse(testCase.tagsBody));
    renderWithQueryClient(<Sheet />);
    const opened = await openSheet(sheetTitle);
    await within(opened.sheet).findByRole('link', { name: parent.name });
    return opened;
  }

  it('nests the tags by their parent, each filtering the section', async () => {
    const { user, sheet } = await renderOpenSheet();

    expect(
      within(sheet).getByRole('link', { name: parent.name })
    ).toHaveAttribute('href', parent.href);
    expect(within(sheet).queryByRole('link', { name: child.name })).toBeNull();

    await user.click(
      within(sheet).getByRole('button', { name: `Expand ${parent.name}` })
    );

    expect(
      within(sheet).getByRole('link', { name: child.name })
    ).toHaveAttribute('href', child.href);
    expect(sheet).toHaveAccessibleDescription(testCase.description);
  });

  it('opens from a trigger the caller supplies', async () => {
    mockFetch.mockResolvedValue(mockApiResponse(testCase.tagsBody));
    renderWithQueryClient(
      <Sheet trigger={<button type='button'>Browse {sheetTitle}</button>} />
    );
    expect(screen.queryByRole('button', { name: 'Tags' })).toBeNull();

    await userEvent
      .setup()
      .click(screen.getByRole('button', { name: `Browse ${sheetTitle}` }));

    const sheet = await screen.findByRole('dialog', { name: sheetTitle });
    expect(
      await within(sheet).findByRole('link', { name: parent.name })
    ).toHaveAttribute('href', parent.href);
  });

  it('retries a failed listing', async () => {
    mockFetch.mockResolvedValue(
      mockApiResponse({ errors: [{ detail: 'Unavailable' }] }, { status: 503 })
    );
    renderWithQueryClient(<Sheet />);
    const { user, sheet } = await openSheet(sheetTitle);

    expect(await within(sheet).findByRole('alert')).toHaveTextContent(
      testCase.errorLabel
    );
    mockFetch.mockResolvedValue(mockApiResponse(testCase.tagsBody));
    await user.click(within(sheet).getByRole('button', { name: 'Retry' }));

    expect(
      await within(sheet).findByRole('link', { name: parent.name })
    ).toBeInTheDocument();
  });

  it('returns focus to New tag when the create dialog is dismissed', async () => {
    const { user, sheet } = await renderOpenSheet();
    const newTag = within(sheet).getByRole('button', { name: 'New tag' });

    await user.click(newTag);
    await screen.findByRole('dialog', { name: 'Create Tag' });
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Create Tag' })).toBeNull()
    );
    expect(sheet).toBeInTheDocument();
    expect(newTag).toHaveFocus();
  });

  it('opens Edit Tag from the tag menu and returns to the tag when it is dismissed', async () => {
    const { user, sheet } = await renderOpenSheet();

    const link = within(sheet).getByRole('link', { name: parent.name });
    fireEvent.contextMenu(link);
    await user.click(await screen.findByRole('menuitem', { name: 'Edit Tag' }));

    const dialog = await screen.findByRole('dialog', { name: 'Edit Tag' });
    expect(within(dialog).getByLabelText('Name')).toHaveValue(parent.name);
    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Edit Tag' })).toBeNull()
    );
    expect(
      screen.getByRole('dialog', { name: sheetTitle })
    ).toBeInTheDocument();
    expect(link).toHaveFocus();
  });
});

describe('New tag', () => {
  beforeEach(() => {
    mockFetch.mockReset();
  });

  it('offers journal tags a parent to choose', async () => {
    const [journals] = SECTIONS;
    mockFetch.mockResolvedValue(mockApiResponse(journals.tagsBody));
    renderWithQueryClient(<JournalTagsSheet />);
    const { user, sheet } = await openSheet(journals.sheetTitle);
    await within(sheet).findByRole('link', { name: journals.parent.name });

    await user.click(within(sheet).getByRole('button', { name: 'New tag' }));

    const dialog = await screen.findByRole('dialog', { name: 'Create Tag' });
    expect(within(dialog).getByLabelText('Parent Tag')).toBeInTheDocument();
  });

  it('opens the contact create dialog for contact tags', async () => {
    const [, contacts] = SECTIONS;
    mockFetch.mockResolvedValue(mockApiResponse(contacts.tagsBody));
    renderWithQueryClient(<ContactTagsSheet />);
    const { user, sheet } = await openSheet(contacts.sheetTitle);
    await within(sheet).findByRole('link', { name: contacts.parent.name });

    await user.click(within(sheet).getByRole('button', { name: 'New tag' }));

    expect(
      await screen.findByRole('dialog', { name: 'Create Tag' })
    ).toHaveAccessibleDescription('Add a new tag to organize your contacts.');
  });
});
