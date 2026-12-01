/**
 * @jest-environment jsdom
 */

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { usePathname } from 'next/navigation';

import { useAuth } from '@/lib/auth/AuthProvider';

import { BottomTabBar } from '../BottomTabBar';

jest.mock('next/navigation', () => ({
  usePathname: jest.fn(),
  useSearchParams: jest.fn(() => new URLSearchParams()),
  useRouter: jest.fn(() => ({ push: jest.fn() })),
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

  describe('while the on-screen keyboard is open', () => {
    function Page({ children }: { readonly children?: React.ReactNode }) {
      return (
        <>
          {children}
          <BottomTabBar />
        </>
      );
    }

    function hiddenBar() {
      return screen.getByTestId('bottom-tab-bar');
    }

    function spacer() {
      return hiddenBar().previousElementSibling;
    }

    it('hides the bar while a text field has focus, and brings it back', async () => {
      const user = userEvent.setup();
      render(
        <Page>
          <input aria-label='Name' />
          <button type='button'>Elsewhere</button>
        </Page>
      );

      await user.click(screen.getByRole('textbox', { name: 'Name' }));
      expect(hiddenBar()).not.toBeVisible();
      expect(spacer()).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Elsewhere' }));
      expect(tabBar()).toBeVisible();
    });

    it('hides the bar while an editor (contenteditable) has focus', () => {
      render(
        <Page>
          <div
            contentEditable
            suppressContentEditableWarning
            data-testid='editor'
          >
            Notes
          </div>
        </Page>
      );

      act(() => screen.getByTestId('editor').focus());
      expect(hiddenBar()).not.toBeVisible();
    });

    type PressEvent = 'pointerDown' | 'pointerUp' | 'mouseDown' | 'mouseUp';

    it.each<[string, PressEvent[], PressEvent[]]>([
      // A mouse moves focus at pointer-down.
      ['a mouse press', ['pointerDown', 'mouseDown'], ['pointerUp', 'mouseUp']],
      // A touch moves focus only at the mousedown sent after pointer-up.
      ['a touch', ['pointerDown', 'pointerUp', 'mouseDown'], ['mouseUp']],
    ])(
      'waits for %s that ends the typing to finish before returning',
      async (_press, beforeFocus, afterFocus) => {
        const onSave = jest.fn();
        render(
          <Page>
            <input aria-label='Name' />
            <button type='button' onClick={onSave}>
              Save
            </button>
          </Page>
        );
        act(() => screen.getByRole('textbox', { name: 'Name' }).focus());
        const save = screen.getByRole('button', { name: 'Save' });

        for (const event of beforeFocus) fireEvent[event](save);
        act(() => save.focus());
        await act(() => new Promise(resolve => setTimeout(resolve, 0)));
        expect(hiddenBar()).not.toBeVisible();

        for (const event of afterFocus) fireEvent[event](save);
        fireEvent.click(save);
        expect(onSave).toHaveBeenCalledTimes(1);
        expect(
          await screen.findByRole('navigation', { name: 'Main sections' })
        ).toBeVisible();
      }
    );

    it('hides the bar while typing in a popover, which covers nothing', () => {
      render(
        <Page>
          <div role='dialog' aria-label='Tags' data-slot='popover-content'>
            <input aria-label='Tag name' />
          </div>
        </Page>
      );

      act(() => screen.getByRole('textbox', { name: 'Tag name' }).focus());
      expect(hiddenBar()).not.toBeVisible();
    });

    it('keeps the bar while a checkbox has focus', async () => {
      const user = userEvent.setup();
      render(
        <Page>
          <input type='checkbox' aria-label='Done' />
        </Page>
      );

      await user.click(screen.getByRole('checkbox', { name: 'Done' }));
      expect(tabBar()).toBeVisible();
    });

    it('brings the bar back when the focused field is removed', async () => {
      const user = userEvent.setup();
      const { rerender } = render(
        <Page>
          <input aria-label='Name' />
        </Page>
      );
      await user.click(screen.getByRole('textbox', { name: 'Name' }));
      expect(hiddenBar()).not.toBeVisible();

      // jsdom, like Firefox, fires no focusout for a focused element that is
      // removed: only the DOM change says the keyboard has gone.
      rerender(<Page />);

      expect(
        await screen.findByRole('navigation', { name: 'Main sections' })
      ).toBeVisible();
    });

    it('stays, with More able to take focus back, while typing in the More sheet', async () => {
      const user = userEvent.setup();
      render(<Page />);
      const more = within(tabBar()).getByRole('button', { name: 'More' });
      await user.click(more);
      const sheet = screen.getByRole('dialog', { name: 'Navigation' });

      const field = document.createElement('input');
      field.setAttribute('aria-label', 'Tag name');
      sheet.appendChild(field);
      act(() => field.focus());

      expect(hiddenBar()).toBeVisible();
      expect(screen.getByRole('dialog', { name: 'Navigation' })).toBeVisible();

      await user.keyboard('{Escape}');
      expect(
        screen.queryByRole('dialog', { name: 'Navigation' })
      ).not.toBeInTheDocument();
      expect(more).toHaveFocus();
    });
  });
});
