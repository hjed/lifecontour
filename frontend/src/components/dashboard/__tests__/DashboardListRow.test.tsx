/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import { DashboardListRow } from '../DashboardListRow';
import {
  groupDashboardEntries,
  type SurfacedListEntry,
} from '@/lib/dashboard-task-entries';
import {
  dueAccentClassName,
  dueChipClassName,
} from '@/lib/dashboard-tasks-display';
import { surfacedTaskFixture } from '@/test-utils/home-dashboard';

/** A Wednesday, which `days_away` counts from. */
const WINDOW_START = '2026-07-29';
const PACKING = {
  id: 7,
  name: 'Hut trip packing',
  icon: null,
  archived: false,
};
const TRIP = { id: 40, title: 'Feathertop hut trip', date: '2026-08-01' };

function packingRow(count: number, daysAway = 3): SurfacedListEntry {
  const tasks = Array.from({ length: count }, (_, index) =>
    surfacedTaskFixture({
      task_id: index + 1,
      list: PACKING,
      journal: TRIP,
      days_away: daysAway,
    })
  );
  const [entry] = groupDashboardEntries(tasks);
  if (entry?.kind !== 'surfaced-list') throw new Error('not grouped');
  return entry;
}

function renderRow(entry: SurfacedListEntry) {
  return render(
    <ul>
      <DashboardListRow entry={entry} windowStart={WINDOW_START} />
    </ul>
  );
}

describe('DashboardListRow', () => {
  it('names the list, linked to its page', () => {
    renderRow(packingRow(2));

    expect(
      screen.getByRole('link', { name: 'Hut trip packing' })
    ).toHaveAttribute('href', '/tasks/7');
  });

  it('names the journal it is for, linked to it, and how many tasks are open', () => {
    renderRow(packingRow(12));

    const summary = screen.getByTestId('dashboard-list-summary');
    expect(summary).toHaveTextContent('List for Feathertop hut trip · 12 open');
    expect(
      screen.getByRole('link', { name: 'Feathertop hut trip' })
    ).toHaveAttribute('href', '/journals/40');
  });

  it('dates the row on the day its tasks were placed', () => {
    renderRow(packingRow(2, 3));

    const chip = screen.getByTestId('dashboard-list-chip');
    expect(chip).toHaveAttribute('datetime', '2026-08-01');
    expect(chip).toHaveTextContent('Sat 1 Aug');
  });

  it('says Today for a journal under way', () => {
    renderRow(packingRow(1, 0));

    expect(screen.getByTestId('dashboard-list-chip')).toHaveTextContent(
      'Today'
    );
  });

  it('is coloured by its journal, bar and chip together', () => {
    renderRow(packingRow(2));

    expect(screen.getByTestId('dashboard-list-accent')).toHaveClass(
      dueAccentClassName(TRIP.id)
    );
    expect(screen.getByTestId('dashboard-list-chip')).toHaveClass(
      ...dueChipClassName(TRIP.id).split(' ')
    );
  });

  it('draws none of its tasks while collapsed', () => {
    renderRow(packingRow(2));

    expect(screen.queryByText('Commitment 1')).toBeNull();
  });
});
