/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalFiltersSheet } from '../JournalFiltersSheet';
import type { JournalFilters as JournalFiltersType } from '@/types/journals';

jest.mock('../JournalFilters', () => ({
  JournalFilters: ({
    surface,
    onFiltersChange,
  }: {
    surface: string;
    onFiltersChange: (filters: JournalFiltersType) => void;
  }) => (
    <button
      type='button'
      data-testid={`mock-filters-${surface}`}
      onClick={() => onFiltersChange({ calendar_id: 'cal-1' })}
    >
      Pick a calendar
    </button>
  ),
}));

interface RenderOptions {
  activeCount?: number;
  resultCount?: number;
  canClear?: boolean;
}

function renderSheet(options: RenderOptions = {}) {
  const { activeCount = 0, canClear = false } = options;
  const resultCount = 'resultCount' in options ? options.resultCount : 23;
  const handlers = {
    onSearchChange: jest.fn(),
    onFiltersChange: jest.fn(),
    onClearAll: jest.fn(),
  };
  render(
    <JournalFiltersSheet
      searchQuery=''
      filters={{}}
      activeCount={activeCount}
      resultCount={resultCount}
      canClear={canClear}
      {...handlers}
    />
  );
  return handlers;
}

async function openSheet() {
  const user = userEvent.setup();
  await user.click(screen.getByTestId('journal-filters-trigger'));
  await screen.findByRole('dialog', { name: 'Filters' });
  return user;
}

describe('JournalFiltersSheet', () => {
  it('names its trigger plainly while nothing is filtered', () => {
    renderSheet();

    expect(screen.getByTestId('journal-filters-trigger')).toHaveAccessibleName(
      'Filters'
    );
  });

  it('counts what is filtering the list on its trigger', () => {
    renderSheet({ activeCount: 2 });

    expect(screen.getByTestId('journal-filters-trigger')).toHaveAccessibleName(
      'Filters, 2 active'
    );
  });

  it('opens on its title, with the search first', async () => {
    renderSheet();
    await openSheet();

    expect(screen.getByRole('heading', { name: 'Filters' })).toHaveFocus();
    expect(
      screen.getByRole('searchbox', { name: 'Search journals' })
    ).toBeInTheDocument();
    expect(screen.getByTestId('mock-filters-sheet')).toBeInTheDocument();
  });

  it('passes the search and filter edits up', async () => {
    const handlers = renderSheet();
    const user = await openSheet();

    await user.type(
      screen.getByRole('searchbox', { name: 'Search journals' }),
      'h'
    );
    await user.click(screen.getByTestId('mock-filters-sheet'));

    expect(handlers.onSearchChange).toHaveBeenCalledWith('h');
    expect(handlers.onFiltersChange).toHaveBeenCalledWith({
      calendar_id: 'cal-1',
    });
  });

  it('shows the matching count and closes, returning to its trigger', async () => {
    renderSheet({ resultCount: 23 });
    const user = await openSheet();

    await user.click(screen.getByRole('button', { name: 'Show 23 journals' }));

    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'Filters' })
      ).not.toBeInTheDocument()
    );
    expect(screen.getByTestId('journal-filters-trigger')).toHaveFocus();
  });

  it('says one journal, not one journals', async () => {
    renderSheet({ resultCount: 1 });
    await openSheet();

    expect(
      screen.getByRole('button', { name: 'Show 1 journal' })
    ).toBeInTheDocument();
  });

  it('offers to show results while the count is still loading', async () => {
    renderSheet({ resultCount: undefined });
    await openSheet();

    expect(
      screen.getByRole('button', { name: 'Show results' })
    ).toBeInTheDocument();
  });

  it('clears everything from its footer, staying open', async () => {
    const handlers = renderSheet({ activeCount: 1, canClear: true });
    const user = await openSheet();

    await user.click(screen.getByTestId('clear-filters-sheet'));

    expect(handlers.onClearAll).toHaveBeenCalled();
    expect(screen.getByRole('dialog', { name: 'Filters' })).toBeInTheDocument();
  });

  it('cannot clear when nothing is in force', async () => {
    renderSheet({ canClear: false });
    await openSheet();

    expect(screen.getByTestId('clear-filters-sheet')).toBeDisabled();
  });
});
