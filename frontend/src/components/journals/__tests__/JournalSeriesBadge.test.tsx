/**
 * Tests for JournalSeriesBadge component.
 *
 * Tests series badge display, membership management and inline creation.
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalSeriesBadge } from '../JournalSeriesBadge';
import type { JournalSeriesRef } from '@/types/journals';

jest.mock('@/lib/api/journals', () => ({
  useJournalSeries: () => ({
    data: {
      data: [
        { id: 'series-1', name: 'Physio appointments', is_active: true },
        { id: 'series-3', name: 'Book club', is_active: false },
      ],
    },
    isError: false,
  }),
}));

describe('JournalSeriesBadge', () => {
  const mockSeries: JournalSeriesRef[] = [
    { id: 'series-1', name: 'Physio appointments' },
    { id: 'series-2', name: 'Weekly standup' },
  ];

  const mockOnSeriesAdd = jest.fn();
  const mockOnSeriesRemove = jest.fn();
  const mockOnSeriesCreate = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
  });

  describe('Display Mode', () => {
    it('renders series badges with links to the series page', () => {
      render(<JournalSeriesBadge series={mockSeries} />);

      expect(screen.getByText('Physio appointments')).toBeInTheDocument();
      expect(screen.getByText('Weekly standup')).toBeInTheDocument();

      const link = screen.getByRole('link', { name: /Physio appointments/ });
      expect(link).toHaveAttribute('href', '/journals/series/series-1');
    });

    it('renders empty container when no series', () => {
      render(<JournalSeriesBadge series={[]} />);

      expect(screen.getByTestId('series-badges')).toBeInTheDocument();
      expect(screen.queryByText(/Physio|standup/)).not.toBeInTheDocument();
    });

    it('has proper test ids for each series', () => {
      render(<JournalSeriesBadge series={mockSeries} />);

      expect(screen.getByTestId('series-badge-series-1')).toBeInTheDocument();
      expect(screen.getByTestId('series-badge-series-2')).toBeInTheDocument();
    });
  });

  describe('Add to Series', () => {
    async function openPicker(
      props: Partial<React.ComponentProps<typeof JournalSeriesBadge>> = {}
    ) {
      const user = userEvent.setup();
      render(
        <JournalSeriesBadge
          series={mockSeries}
          onSeriesAdd={mockOnSeriesAdd}
          {...props}
        />
      );
      await user.click(screen.getByTestId('series-picker-trigger'));
      const search = await screen.findByRole('combobox', {
        name: 'Add to series',
      });
      return { user, search };
    }

    it('does not offer to add when onSeriesAdd is not provided', () => {
      render(<JournalSeriesBadge series={mockSeries} />);

      expect(
        screen.queryByTestId('series-picker-trigger')
      ).not.toBeInTheDocument();
    });

    it('adds the chosen series', async () => {
      const { user } = await openPicker();

      await user.click(screen.getByRole('option', { name: /Book club/ }));

      expect(mockOnSeriesAdd).toHaveBeenCalledWith('series-3');
    });

    it('does not offer a series the journal is already in', async () => {
      const { user, search } = await openPicker({
        onSeriesCreate: mockOnSeriesCreate,
      });
      expect(
        screen.queryByRole('option', { name: /Physio/ })
      ).not.toBeInTheDocument();

      await user.type(search, 'Physio appointments');

      expect(screen.getByText('Already in this series')).toBeInTheDocument();
    });

    it('creates a series from the typed name', async () => {
      const { user } = await openPicker({ onSeriesCreate: mockOnSeriesCreate });

      await user.keyboard('Dentist visits{Enter}');

      expect(mockOnSeriesCreate).toHaveBeenCalledWith('Dentist visits');
    });
  });

  describe('Remove from Series', () => {
    it('calls onSeriesRemove when remove button is clicked', async () => {
      const user = userEvent.setup();
      render(
        <JournalSeriesBadge
          series={mockSeries}
          onSeriesRemove={mockOnSeriesRemove}
        />
      );

      await user.click(
        screen.getByLabelText('Remove from series Physio appointments')
      );

      expect(mockOnSeriesRemove).toHaveBeenCalledWith('series-1');
    });

    it('disables remove buttons when disabled prop is true', () => {
      render(
        <JournalSeriesBadge
          series={mockSeries}
          onSeriesRemove={mockOnSeriesRemove}
          disabled={true}
        />
      );

      const removeButtons = screen.getAllByLabelText(/Remove from series .+/);
      removeButtons.forEach(button => {
        expect(button).toBeDisabled();
      });
    });
  });
});
