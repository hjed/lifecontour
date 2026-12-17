/**
 * @jest-environment jsdom
 */

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithProviders } from '@/test-utils';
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

// A tick's write is held open: these assert where focus goes as it starts.
globalThis.fetch = jest.fn(() => new Promise<Response>(() => undefined));
jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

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

function renderRow(entry: SurfacedListEntry, onEmptied = jest.fn()) {
  return renderWithProviders(
    <ul>
      <DashboardListRow
        entry={entry}
        windowStart={WINDOW_START}
        onEmptied={onEmptied}
      />
    </ul>
  );
}

function toggle() {
  return screen.getByRole('button', { name: /show|hide/i });
}

function taskCheckboxes() {
  return screen.queryAllByRole('checkbox');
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
  describe('expanded in place', () => {
    it('starts collapsed, offering to show its tasks', () => {
      renderRow(packingRow(2));

      expect(toggle()).toHaveTextContent('Show');
      expect(toggle()).toHaveAttribute('aria-expanded', 'false');
      expect(taskCheckboxes()).toHaveLength(0);
    });

    it('is described by the list it opens, so two rows’ toggles differ', () => {
      renderRow(packingRow(2));

      expect(toggle()).toHaveAccessibleDescription('Hut trip packing');
    });

    it('shows each open task with a checkbox to tick it off, and hides them again', async () => {
      const user = userEvent.setup();
      renderRow(packingRow(2));

      await user.click(toggle());

      expect(toggle()).toHaveTextContent('Hide');
      expect(toggle()).toHaveAttribute('aria-expanded', 'true');
      expect(
        screen.getByRole('checkbox', { name: 'Done: Commitment 1' })
      ).not.toBeChecked();
      expect(
        screen.getByRole('checkbox', { name: 'Done: Commitment 2' })
      ).toBeInTheDocument();
      expect(screen.queryByText(/more on the list/)).toBeNull();

      await user.click(toggle());

      expect(taskCheckboxes()).toHaveLength(0);
    });

    it('shows the first five and links the rest to the list', async () => {
      const user = userEvent.setup();
      renderRow(packingRow(8));

      await user.click(toggle());

      expect(taskCheckboxes()).toHaveLength(5);
      expect(
        screen.getByRole('link', { name: '3 more on the list' })
      ).toHaveAttribute('href', '/tasks/7');
    });

    it('keeps the keyboard in the list when a task is ticked off', async () => {
      const user = userEvent.setup();
      renderRow(packingRow(3));
      await user.click(toggle());
      const panel = screen.getByTestId('dashboard-list-tasks');

      await user.click(
        within(panel).getByRole('checkbox', { name: 'Done: Commitment 2' })
      );

      expect(
        within(panel).getByRole('checkbox', { name: 'Done: Commitment 3' })
      ).toHaveFocus();
    });

    it('moves to the task before when the last one shown is ticked off', async () => {
      const user = userEvent.setup();
      renderRow(packingRow(2));
      await user.click(toggle());

      await user.click(
        screen.getByRole('checkbox', { name: 'Done: Commitment 2' })
      );

      expect(
        screen.getByRole('checkbox', { name: 'Done: Commitment 1' })
      ).toHaveFocus();
    });

    it('hands the keyboard back to the card when its only task is ticked off', async () => {
      const user = userEvent.setup();
      const onEmptied = jest.fn();
      renderRow(packingRow(1), onEmptied);
      await user.click(toggle());

      await user.click(
        screen.getByRole('checkbox', { name: 'Done: Commitment 1' })
      );

      expect(onEmptied).toHaveBeenCalledTimes(1);
    });
  });
});
