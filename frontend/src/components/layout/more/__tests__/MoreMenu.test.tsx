/**
 * @jest-environment jsdom
 */

import type { ReactElement } from 'react';
import { Mountain, Star, Tag } from 'lucide-react';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useAuth } from '@/lib/auth/AuthProvider';
import type { AuthContextValue } from '@/types/auth';
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import { MoreMenu } from '../MoreMenu';
import type { MoreGroup } from '../types';

jest.mock('@/lib/auth/AuthProvider', () => ({ useAuth: jest.fn() }));

const mockUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;

function StubTagsSheet({ trigger }: { readonly trigger: ReactElement }) {
  return (
    <Sheet>
      <SheetTrigger asChild>{trigger}</SheetTrigger>
      <SheetContent>
        <SheetTitle>Stub tags</SheetTitle>
      </SheetContent>
    </Sheet>
  );
}

const GROUPS: readonly MoreGroup[] = [
  {
    title: 'Journals',
    items: [
      { kind: 'sheet', label: 'Journal tags', icon: Tag, Sheet: StubTagsSheet },
      {
        kind: 'link',
        label: 'Outdoor logbook',
        icon: Mountain,
        href: '/journals/outdoor-logbook',
      },
    ],
  },
  {
    title: 'Contacts',
    items: [
      {
        kind: 'link',
        label: 'Favourites',
        icon: Star,
        href: '/contacts/favourites',
      },
    ],
  },
];

function signedInAs(name: string, email: string) {
  mockUseAuth.mockReturnValue({
    state: {
      user: { id: '1', name, email },
      isLoading: false,
      isAuthenticated: true,
    },
  } as unknown as AuthContextValue);
}

describe('MoreMenu', () => {
  beforeEach(() => {
    document.documentElement.classList.remove('dark');
    localStorage.clear();
    signedInAs('Alex Taylor', 'alex@example.com');
  });

  it('heads the page More', () => {
    render(<MoreMenu groups={GROUPS} />);

    expect(
      screen.getByRole('heading', { level: 1, name: 'More' })
    ).toBeInTheDocument();
  });

  it('links the account card to Settings with the user and their initials', () => {
    render(<MoreMenu groups={GROUPS} />);

    const card = screen.getByRole('link', { name: /Account and settings/ });
    expect(card).toHaveAttribute('href', '/settings');
    expect(card).toHaveTextContent('Alex Taylor');
    expect(card).toHaveTextContent('AT');
  });

  it('lists each group under its heading, in order', () => {
    render(<MoreMenu groups={GROUPS} />);

    const journals = screen.getByRole('region', { name: 'Journals' });
    expect(
      within(journals)
        .getAllByRole('listitem')
        .map(item => item.textContent)
    ).toEqual(['Journal tags', 'Outdoor logbook']);
    expect(
      within(journals).getByRole('link', { name: 'Outdoor logbook' })
    ).toHaveAttribute('href', '/journals/outdoor-logbook');

    const contacts = screen.getByRole('region', { name: 'Contacts' });
    expect(
      within(contacts).getByRole('link', { name: 'Favourites' })
    ).toHaveAttribute('href', '/contacts/favourites');
  });

  it('opens a sheet row in its sheet', async () => {
    render(<MoreMenu groups={GROUPS} />);

    const row = screen.getByRole('button', { name: 'Journal tags' });
    expect(row).toHaveAttribute('aria-haspopup', 'dialog');
    await userEvent.setup().click(row);

    expect(
      await screen.findByRole('dialog', { name: 'Stub tags' })
    ).toBeInTheDocument();
  });

  it('shows the dark theme switch in the current mode', () => {
    document.documentElement.classList.add('dark');

    render(<MoreMenu groups={GROUPS} />);

    expect(screen.getByRole('switch', { name: 'Dark theme' })).toBeChecked();
  });

  it('switches dark mode on and off', async () => {
    const user = userEvent.setup();
    render(<MoreMenu groups={GROUPS} />);
    const darkTheme = screen.getByRole('switch', { name: 'Dark theme' });
    expect(darkTheme).not.toBeChecked();

    await user.click(darkTheme);
    expect(document.documentElement).toHaveClass('dark');
    expect(darkTheme).toBeChecked();

    await user.click(darkTheme);
    expect(document.documentElement).not.toHaveClass('dark');
    expect(darkTheme).not.toBeChecked();
  });
});
