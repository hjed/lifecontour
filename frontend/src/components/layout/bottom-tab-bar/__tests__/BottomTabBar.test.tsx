/**
 * @jest-environment jsdom
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { usePathname } from 'next/navigation';

import { useAuth } from '@/lib/auth/AuthProvider';

import { BottomTabBar } from '../BottomTabBar';

jest.mock('next/navigation', () => ({
  usePathname: jest.fn(),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock('@/lib/auth/AuthProvider', () => ({ useAuth: jest.fn() }));

const idleMutation = () => ({ mutateAsync: jest.fn(), isPending: false });
const noTags = () => ({ data: { data: [] }, isLoading: false, error: null });

jest.mock('@/lib/api/contacts', () => ({
  useTags: jest.fn(() => noTags()),
  useUpdateTag: jest.fn(() => idleMutation()),
  useDeleteTag: jest.fn(() => idleMutation()),
  useCreateTag: jest.fn(() => idleMutation()),
  useMergeTag: jest.fn(() => idleMutation()),
}));

jest.mock('@/lib/api/journals', () => ({
  useJournalTags: jest.fn(() => noTags()),
  useCreateJournalTag: jest.fn(() => idleMutation()),
  useUpdateJournalTag: jest.fn(() => idleMutation()),
}));

jest.mock('@/lib/api/task-lists');

const mockUsePathname = usePathname as jest.MockedFunction<typeof usePathname>;
const mockUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;

function signIn(isAuthenticated: boolean) {
  mockUseAuth.mockReturnValue({
    state: { isAuthenticated, isLoading: false, user: null, error: null },
  } as unknown as ReturnType<typeof useAuth>);
}

function tabBar() {
  return screen.getByRole('navigation', { name: 'Main sections' });
}

describe('BottomTabBar', () => {
  beforeEach(() => {
    mockUsePathname.mockReturnValue('/');
    signIn(true);
  });

  it('renders nothing for a signed-out visitor', () => {
    signIn(false);
    const { container } = render(<BottomTabBar />);

    expect(
      screen.queryByRole('navigation', { name: 'Main sections' })
    ).not.toBeInTheDocument();
    expect(container).toBeEmptyDOMElement();
  });

  it('offers the four sections as links, then More, in order', () => {
    render(<BottomTabBar />);

    const items = within(tabBar()).getAllByRole('listitem');
    expect(items.map(item => item.textContent)).toEqual([
      'Home',
      'Journals',
      'Tasks',
      'Contacts',
      'More',
    ]);
    expect(
      within(tabBar())
        .getAllByRole('link')
        .map(link => link.getAttribute('href'))
    ).toEqual(['/', '/journals', '/tasks', '/contacts']);
    expect(
      within(tabBar()).getByRole('button', { name: 'More' })
    ).toBeInTheDocument();
  });

  it.each([
    ['/', 'Home', 'page'],
    ['/journals', 'Journals', 'page'],
    ['/journals/abc', 'Journals', 'true'],
    ['/tasks/abc', 'Tasks', 'true'],
    ['/contacts/favourites', 'Contacts', 'true'],
  ])('marks only the current section on %s', (pathname, current, mark) => {
    mockUsePathname.mockReturnValue(pathname);
    render(<BottomTabBar />);

    const marked = within(tabBar())
      .getAllByRole('link')
      .filter(link => link.hasAttribute('aria-current'));
    expect(marked.map(link => link.textContent)).toEqual([current]);
    expect(marked[0]).toHaveAttribute('aria-current', mark);
  });

  it('marks no section on a page outside the four', () => {
    mockUsePathname.mockReturnValue('/settings');
    render(<BottomTabBar />);

    for (const link of within(tabBar()).getAllByRole('link')) {
      expect(link).not.toHaveAttribute('aria-current');
    }
  });

  it('opens the existing navigation sheet from More', async () => {
    const user = userEvent.setup();
    render(<BottomTabBar />);

    const more = within(tabBar()).getByRole('button', { name: 'More' });
    expect(more).toHaveAttribute('aria-haspopup', 'dialog');
    expect(more).toHaveAttribute('aria-expanded', 'false');

    await user.click(more);

    const sheet = screen.getByRole('dialog', { name: 'Navigation' });
    expect(
      within(sheet).getByRole('link', { name: 'Favourites' })
    ).toBeInTheDocument();
    expect(more).toHaveAttribute('aria-expanded', 'true');
  });

  it('closes the sheet when a destination in it is chosen', async () => {
    const user = userEvent.setup();
    render(<BottomTabBar />);

    await user.click(within(tabBar()).getByRole('button', { name: 'More' }));
    await user.click(
      within(screen.getByRole('dialog', { name: 'Navigation' })).getByRole(
        'link',
        { name: 'Favourites' }
      )
    );

    expect(
      screen.queryByRole('dialog', { name: 'Navigation' })
    ).not.toBeInTheDocument();
  });
});
