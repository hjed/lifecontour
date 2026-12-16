/**
 * Tests for JournalParentSelector component.
 *
 * Tests the parent journal selection, display, and removal.
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalParentSelector } from '../JournalParentSelector';
import type { ParentJournalSummary } from '@/types/journals';

// Mock next/link
jest.mock('next/link', () => {
  const MockLink = ({
    children,
    href,
  }: {
    children: React.ReactNode;
    href: string;
  }) => <a href={href}>{children}</a>;
  MockLink.displayName = 'MockLink';
  return MockLink;
});

jest.mock('../JournalPicker', () =>
  (
    jest.requireActual(
      '@/test-utils/mock-journal-picker'
    ) as typeof import('@/test-utils/mock-journal-picker')
  ).mockJournalPickerModule({
    id: '99',
    attributes: { title: 'Selected Parent' },
  })
);

describe('JournalParentSelector', () => {
  const mockParent: ParentJournalSummary = {
    id: '42',
    title: 'Parent Journal Title',
  };

  const mockOnParentChange = jest.fn().mockResolvedValue(undefined);
  const mockOnParentRemove = jest.fn().mockResolvedValue(undefined);

  beforeEach(() => {
    jest.clearAllMocks();
  });

  describe('When parent is set', () => {
    it('renders the parent journal title as a link', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          parent={mockParent}
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      const link = screen.getByText('Parent Journal Title');
      expect(link.closest('a')).toHaveAttribute('href', '/journals/42');
    });

    it('renders a disabled remove button (temp limitation)', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          parent={mockParent}
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      const removeBtn = screen.getByRole('button', { name: /remove parent/i });
      expect(removeBtn).toBeInTheDocument();
      expect(removeBtn).toBeDisabled();
    });

    it('renders a change parent button', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          parent={mockParent}
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      expect(
        screen.getByRole('button', { name: /change parent/i })
      ).toBeInTheDocument();
    });
  });

  describe('When no parent is set', () => {
    it('renders a "Set Parent" button', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      expect(
        screen.getByRole('button', { name: /set parent/i })
      ).toBeInTheDocument();
    });

    it('does not render a parent link', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      expect(
        screen.queryByText('Parent Journal Title')
      ).not.toBeInTheDocument();
    });
  });

  describe('Choosing a parent', () => {
    it('searches every journal but this one', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      const picker = screen.getByRole('button', { name: /set parent/i });
      expect(picker).toHaveAttribute('data-exclude-id', '10');
      expect(picker).toHaveAttribute('data-title', 'Choose parent journal');
    });

    it('saves the chosen journal as the parent', async () => {
      const user = userEvent.setup();
      render(
        <JournalParentSelector
          currentJournalId='10'
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      await user.click(screen.getByRole('button', { name: /set parent/i }));

      expect(mockOnParentChange).toHaveBeenCalledWith('99');
    });

    it('keeps the picker, and its focus, when the new parent arrives', async () => {
      const user = userEvent.setup();
      const { rerender } = render(
        <JournalParentSelector
          currentJournalId='10'
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );
      await user.click(screen.getByRole('button', { name: /set parent/i }));

      rerender(
        <JournalParentSelector
          currentJournalId='10'
          parent={mockParent}
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      expect(
        screen.getByRole('button', { name: /change parent/i })
      ).toHaveFocus();
    });
  });

  describe('Accessibility', () => {
    it('has proper test id', () => {
      render(
        <JournalParentSelector
          currentJournalId='10'
          parent={mockParent}
          onParentChange={mockOnParentChange}
          onParentRemove={mockOnParentRemove}
        />
      );

      expect(screen.getByTestId('parent-selector')).toBeInTheDocument();
    });
  });
});
