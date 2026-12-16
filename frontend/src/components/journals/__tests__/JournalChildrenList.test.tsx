/**
 * Tests for JournalChildrenList component.
 *
 * Tests child journals list display and navigation.
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalChildrenList } from '../JournalChildrenList';
import { JournalType, type ChildJournalSummary } from '@/types/journals';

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
  ).mockJournalPickerModule({ id: 'picked-7' })
);

describe('JournalChildrenList', () => {
  const mockChildren: ChildJournalSummary[] = [
    {
      id: 'child-1',
      title: 'Child Journal 1',
      types: [JournalType.NOTE],
      date: '2025-01-15T00:00:00Z',
    },
    {
      id: 'child-2',
      title: 'Child Journal 2',
      types: [JournalType.EVENT, JournalType.PLAN],
      date: '2025-01-16T00:00:00Z',
    },
  ];

  describe('Rendering', () => {
    it('renders children list with title', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      expect(screen.getByText('Child Journals')).toBeInTheDocument();
      expect(screen.getByTestId('children-list')).toBeInTheDocument();
    });

    it('renders all child journals', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      expect(screen.getByText('Child Journal 1')).toBeInTheDocument();
      expect(screen.getByText('Child Journal 2')).toBeInTheDocument();
    });

    it('renders nothing when children array is empty and no parentId', () => {
      const { container } = render(<JournalChildrenList childJournals={[]} />);

      expect(container.firstChild).toBeNull();
    });

    it('displays dates for each child', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      expect(screen.getByText('Jan 15, 2025')).toBeInTheDocument();
      expect(screen.getByText('Jan 16, 2025')).toBeInTheDocument();
    });

    it('displays type badges for each child', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      expect(screen.getByText('Note')).toBeInTheDocument();
      expect(screen.getByText('Event')).toBeInTheDocument();
      expect(screen.getByText('Plan')).toBeInTheDocument();
    });
  });

  describe('Navigation', () => {
    it('renders links to child journals', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      const link1 = screen.getByText('Child Journal 1').closest('a');
      expect(link1).toHaveAttribute('href', '/journals/child-1');

      const link2 = screen.getByText('Child Journal 2').closest('a');
      expect(link2).toHaveAttribute('href', '/journals/child-2');
    });
  });

  describe('Add Child Button', () => {
    it('renders "Add Child" link with correct href when parentId is provided', () => {
      render(
        <JournalChildrenList childJournals={mockChildren} parentId='42' />
      );

      const addButton = screen.getByRole('link', {
        name: /add child/i,
      });
      expect(addButton).toBeInTheDocument();
      expect(addButton).toHaveAttribute('href', '/journals/new?parentId=42');
    });

    it('renders card with add button even when children array is empty', () => {
      render(<JournalChildrenList childJournals={[]} parentId='42' />);

      expect(screen.getByTestId('children-list')).toBeInTheDocument();
      expect(
        screen.getByRole('link', { name: /add child/i })
      ).toBeInTheDocument();
    });

    it('does not render add button when parentId is not provided', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      expect(
        screen.queryByRole('link', { name: /add child/i })
      ).not.toBeInTheDocument();
    });
  });

  describe('Accessibility', () => {
    it('applies custom className', () => {
      render(
        <JournalChildrenList
          childJournals={mockChildren}
          className='custom-class'
        />
      );

      expect(screen.getByTestId('children-list')).toHaveClass('custom-class');
    });

    it('has proper test ids', () => {
      render(<JournalChildrenList childJournals={mockChildren} />);

      expect(screen.getByTestId('children-list')).toBeInTheDocument();
    });
  });

  describe('Edge Cases', () => {
    it('handles child without date', () => {
      const childWithoutDate: ChildJournalSummary = {
        id: 'child-3',
        title: 'Child Without Date',
        types: [JournalType.NOTE],
        date: null,
      };

      render(<JournalChildrenList childJournals={[childWithoutDate]} />);

      expect(screen.getByText('Child Without Date')).toBeInTheDocument();
    });

    it('handles child with multiple types', () => {
      const childWithManyTypes: ChildJournalSummary = {
        id: 'child-4',
        title: 'Multi-type Child',
        types: [
          JournalType.NOTE,
          JournalType.EVENT,
          JournalType.MOOD_RATING,
          JournalType.PLAN,
        ],
        date: null,
      };

      render(<JournalChildrenList childJournals={[childWithManyTypes]} />);

      expect(screen.getByText('Multi-type Child')).toBeInTheDocument();
      expect(screen.getByText('Note')).toBeInTheDocument();
      expect(screen.getByText('Event')).toBeInTheDocument();
      expect(screen.getByText('Mood Rating')).toBeInTheDocument();
      expect(screen.getByText('Plan')).toBeInTheDocument();
    });
  });

  describe('Add Existing Button', () => {
    it('renders "Add Existing" button when parentId and onAddExisting are provided', () => {
      render(
        <JournalChildrenList
          childJournals={mockChildren}
          parentId='42'
          onAddExisting={jest.fn()}
        />
      );

      expect(
        screen.getByRole('button', { name: /add existing/i })
      ).toBeInTheDocument();
    });

    it('does not render "Add Existing" button when onAddExisting is not provided', () => {
      render(
        <JournalChildrenList childJournals={mockChildren} parentId='42' />
      );

      expect(
        screen.queryByRole('button', { name: /add existing/i })
      ).not.toBeInTheDocument();
    });

    it('does not render "Add Existing" button when parentId is not provided', () => {
      render(
        <JournalChildrenList
          childJournals={mockChildren}
          onAddExisting={jest.fn()}
        />
      );

      // Without parentId, neither Add Child nor Add Existing should appear
      expect(
        screen.queryByRole('button', { name: /add existing/i })
      ).not.toBeInTheDocument();
    });

    it('adds the journal chosen in the picker, never offering this one', async () => {
      const user = userEvent.setup();
      const onAddExisting = jest.fn().mockResolvedValue(undefined);
      render(
        <JournalChildrenList
          childJournals={mockChildren}
          parentId='42'
          onAddExisting={onAddExisting}
        />
      );

      const picker = screen.getByRole('button', { name: /add existing/i });
      expect(picker).toHaveAttribute('data-exclude-id', '42');
      expect(picker).toHaveAttribute('data-title', 'Choose a child journal');
      await user.click(picker);

      expect(onAddExisting).toHaveBeenCalledWith('picked-7');
    });
  });
});
