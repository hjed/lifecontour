/**
 * @jest-environment jsdom
 *
 * One task as the dashboard draws it (**W22**–**W27**).
 *
 * A pure function of a payload row — no query, no clock, and the action it
 * carries arrives as a slot — so these render it directly and assert its
 * *content*: the commitment, the chip, where the journal link points, who is
 * named on it, and the several things that must **not** appear.
 *
 * The near-midnight non-UTC case the phase asks for lives in
 * `DashboardTaskRow.timezone.test.tsx`, which needs a pinned process zone.
 */

import type { ComponentProps } from 'react';
import { render, screen, within } from '@testing-library/react';
import { DashboardTaskRow } from '../DashboardTaskRow';
import type { HomeDashboardTask } from '@/lib/api/home-dashboard';
import { expectWrapsLongWords } from '@/test-utils/home-dashboard';
import {
  dueAccentClassName,
  dueChipClassName,
  taskTextId,
} from '@/lib/dashboard-tasks-display';
import { OVERDUE_MARKER } from '@/lib/task-display';
import type { TaskListRef } from '@/types/task-lists';

/** The window's first day — a Wednesday — that `days_away` counts from. */
const WINDOW_START = '2026-07-29';

/** The row, in a window starting on {@link WINDOW_START}. */
function Row(
  props: Omit<ComponentProps<typeof DashboardTaskRow>, 'windowStart'>
) {
  return <DashboardTaskRow windowStart={WINDOW_START} {...props} />;
}

const HOUSE: TaskListRef = {
  id: 5,
  name: 'House',
  icon: 'house',
  archived: false,
};

function dashboardTask(
  overrides: Partial<HomeDashboardTask> = {}
): HomeDashboardTask {
  return {
    task_id: 12,
    text: 'Send Priya the deposit receipt',
    due_journal: { id: 44, title: 'Friday planning', date: '2026-07-31' },
    days_away: 2,
    contacts: [],
    flagged: false,
    icon: null,
    task_list: null,
    overdue: false,
    surfacing_journal: null,
    ...overrides,
  };
}

describe('DashboardTaskRow', () => {
  describe('icon and flag', () => {
    it('draws the task’s icon, named for assistive technology', () => {
      render(<Row task={dashboardTask({ icon: 'tent' })} />);

      const icon = screen.getByTestId('dashboard-task-icon');
      expect(icon.querySelector('svg.lucide-tent')).toBeInTheDocument();
      expect(icon).toHaveTextContent('Tent icon');
    });

    it('draws no icon when the task has none', () => {
      render(<Row task={dashboardTask({ icon: null })} />);

      expect(screen.queryByTestId('dashboard-task-icon')).toBeNull();
    });

    it('marks a flagged task', () => {
      render(<Row task={dashboardTask({ flagged: true })} />);

      expect(screen.getByRole('img', { name: 'Flagged' })).toBeInTheDocument();
    });

    it('does not mark a task that is not flagged', () => {
      render(<Row task={dashboardTask({ flagged: false })} />);

      expect(screen.queryByRole('img', { name: 'Flagged' })).toBeNull();
    });

    it('keeps the icon and flag out of the text the actions are described by', () => {
      const { container } = render(
        <Row
          task={dashboardTask({ task_id: 12, icon: 'tent', flagged: true })}
        />
      );

      expect(
        container.querySelector(`[id="${taskTextId(12)}"]`)
      ).toHaveTextContent(/^Send Priya the deposit receipt$/);
    });
  });

  it('draws the commitment as a prominent line that is not a link (W23)', () => {
    render(<Row task={dashboardTask()} />);

    const text = screen.getByText('Send Priya the deposit receipt');
    expect(text).toBeInTheDocument();
    expect(text).toHaveClass('font-medium');
    // W23 says so in terms: "The task text as a prominent non-link line. The
    // task itself has no detail route."
    expect(text.closest('a')).toBeNull();
  });

  it('gives the text the id the row’s actions are described by', () => {
    render(<Row task={dashboardTask({ task_id: 12 })} />);

    expect(screen.getByText('Send Priya the deposit receipt')).toHaveAttribute(
      'id',
      taskTextId(12)
    );
  });

  it.each([
    [0, 'Today'],
    [1, 'Tomorrow'],
    [3, 'Sat 1 Aug'],
    [7, 'Wed 5 Aug'],
  ])(
    'writes the due chip relatively first at %i days away (W25)',
    (days_away, expected) => {
      render(<Row task={dashboardTask({ days_away })} />);

      expect(screen.getByTestId('dashboard-task-chip')).toHaveTextContent(
        expected
      );
    }
  );

  /**
   * **W25**'s one explicit prohibition: the chip's colour follows the *due
   * journal*, not how soon the task falls due. Two tasks a week apart in the
   * same journal therefore match, and two due today in different journals do
   * not — which is the pair of assertions a proximity scale would fail.
   */
  it('colours the chip by the due journal, not by proximity (W25)', () => {
    const { rerender } = render(<Row task={dashboardTask({ days_away: 0 })} />);
    const near = screen.getByTestId('dashboard-task-chip').className;

    rerender(<Row task={dashboardTask({ days_away: 7 })} />);
    expect(screen.getByTestId('dashboard-task-chip').className).toBe(near);

    rerender(
      <Row
        task={dashboardTask({
          days_away: 0,
          due_journal: { id: 45, title: 'Saturday', date: '2026-08-02' },
        })}
      />
    );
    expect(screen.getByTestId('dashboard-task-chip').className).not.toBe(near);
  });

  it('keys the accent bar to the same journal as the chip (W22)', () => {
    const { container } = render(
      <Row
        task={dashboardTask({
          due_journal: { id: 44, title: 'Friday planning', date: '2026-07-31' },
        })}
      />
    );

    const accent = container.querySelector(
      '[data-testid="dashboard-task-accent"]'
    );
    expect(accent).toHaveClass(dueAccentClassName(44));
    expect(screen.getByTestId('dashboard-task-chip')).toHaveClass(
      ...dueChipClassName(44).split(' ')
    );
  });

  /**
   * **W25** makes the visible label relative for the first two days, so the
   * day is carried in the markup: a row reading `Today` still says which day
   * it means. That day is the one the server **placed** the task on — the
   * window's first day plus `days_away` — so a task due in a journal that is
   * already under way says today, not the day the journal started.
   */
  it('carries the placed day in the markup even when the words are relative', () => {
    render(
      <Row
        task={dashboardTask({
          days_away: 0,
          due_journal: { id: 44, title: 'Hut trip', date: '2026-07-27' },
        })}
      />
    );

    const chip = screen.getByTestId('dashboard-task-chip');
    expect(chip).toHaveTextContent('Today');
    expect(chip.tagName).toBe('TIME');
    expect(chip).toHaveAttribute('datetime', WINDOW_START);
  });

  it('links to the due journal under muted "Due in" text (W26)', () => {
    render(<Row task={dashboardTask()} />);

    const link = screen.getByRole('link', { name: 'Friday planning' });
    expect(link).toHaveAttribute('href', '/journals/44');
    expect(screen.getByTestId('dashboard-task-due')).toHaveTextContent(
      'Due in Friday planning'
    );
  });

  it('names each linked contact beside an avatar (W27)', () => {
    render(
      <Row
        task={dashboardTask({
          contacts: [
            { contact_id: 3, name: 'Priya Raman', photo_url: null },
            { contact_id: 9, name: 'Tom Ellis', photo_url: null },
          ],
        })}
      />
    );

    const contacts = screen.getByTestId('dashboard-task-contacts');
    expect(within(contacts).getByText('Priya Raman')).toBeInTheDocument();
    expect(within(contacts).getByText('Tom Ellis')).toBeInTheDocument();
    expect(within(contacts).getAllByRole('listitem')).toHaveLength(2);
  });

  /**
   * `ContactAvatar` carries `role="img"` with the contact's name as its
   * accessible name, and **W27** puts that same name in text right beside it —
   * so without this a screen reader reads every contact twice ("Priya Raman,
   * image, Priya Raman"). The avatar is the decorative half of the pair here,
   * because the text is the thing the sighted reader is reading too.
   *
   * Found by the PR review. Two more instances of the same pairing exist on
   * other phases' surfaces and are recorded as a follow-up rather than swept
   * up here.
   */
  it('announces each contact once, not once per avatar (W27)', () => {
    render(
      <Row
        task={dashboardTask({
          contacts: [{ contact_id: 3, name: 'Priya Raman', photo_url: null }],
        })}
      />
    );

    expect(screen.getAllByText('Priya Raman')).toHaveLength(1);
    expect(
      screen.queryByRole('img', { name: 'Priya Raman' })
    ).not.toBeInTheDocument();
    // The avatar is still drawn — hidden from assistive tech, not removed.
    expect(screen.getByTestId('avatar-contact')).toBeInTheDocument();
  });

  it('renders nothing at all where a task names nobody (W27)', () => {
    render(<Row task={dashboardTask({ contacts: [] })} />);

    expect(
      screen.queryByTestId('dashboard-task-contacts')
    ).not.toBeInTheDocument();
  });

  it('mounts the action it is handed, top-right of the text row (W24)', () => {
    render(
      <Row
        task={dashboardTask()}
        actions={<button type='button'>Done</button>}
      />
    );

    expect(screen.getByRole('button', { name: 'Done' })).toBeInTheDocument();
  });

  /**
   * A journal-only task lapses rather than going overdue, and a lapsed task is
   * never on the card, so its row carries no status, lapse or overdue marker.
   * These assertions keep a later change from reintroducing one by copying
   * the journal row, which draws them.
   */
  it('marks a task that is not overdue with no status, lapse or overdue language', () => {
    render(<Row task={dashboardTask({ days_away: 0 })} />);

    expect(screen.queryByText(/overdue/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/lapsed/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not done/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId('journal-task-lapsed')).not.toBeInTheDocument();
    expect(screen.queryByTestId('dashboard-task-list')).not.toBeInTheDocument();
  });

  describe('a task on a list', () => {
    it('names its list and links to the list’s page', () => {
      render(<Row task={dashboardTask({ task_list: HOUSE })} />);

      expect(screen.getByTestId('dashboard-task-list')).toHaveTextContent(
        'On House'
      );
      expect(screen.getByRole('link', { name: 'House' })).toHaveAttribute(
        'href',
        '/tasks/5'
      );
    });

    it('still links its due journal when it is due in one', () => {
      render(<Row task={dashboardTask({ task_list: HOUSE })} />);

      expect(
        screen.getByRole('link', { name: 'Friday planning' })
      ).toHaveAttribute('href', '/journals/44');
    });

    /**
     * A list task with a due date and no due journal still has a day, so it
     * has a chip; it has no journal to name or to key a colour to.
     */
    it('with a due date: draws a neutral chip for its day and no due line', () => {
      render(
        <Row
          task={dashboardTask({
            due_journal: null,
            task_list: HOUSE,
            days_away: 3,
            contacts: [{ contact_id: 3, name: 'Priya Patel', photo_url: null }],
          })}
          actions={<button type='button'>Done</button>}
        />
      );

      const chip = screen.getByTestId('dashboard-task-chip');
      expect(chip).toHaveTextContent('Sat 1 Aug');
      expect(chip).toHaveAttribute('datetime', '2026-08-01');
      expect(chip).toHaveClass('border-border', 'text-muted-foreground');
      expect(screen.getByTestId('dashboard-task-accent')).toHaveClass(
        'bg-muted-foreground/40'
      );
      expect(
        screen.queryByTestId('dashboard-task-due')
      ).not.toBeInTheDocument();
      expect(screen.getByTestId('dashboard-task-contacts')).toHaveTextContent(
        'Priya Patel'
      );
      expect(screen.getByRole('button', { name: 'Done' })).toBeInTheDocument();
    });

    it('lets a long list name break', () => {
      const UNBROKEN = 'Supercalifragilistic' + 'x'.repeat(120);
      render(
        <Row
          task={dashboardTask({ task_list: { ...HOUSE, name: UNBROKEN } })}
        />
      );

      expectWrapsLongWords(screen.getByText(UNBROKEN));
    });
  });

  describe('an overdue task', () => {
    const OVERDUE = dashboardTask({
      task_list: HOUSE,
      due_journal: null,
      overdue: true,
      days_away: -4,
    });

    it('is marked overdue, with the reason as its description', () => {
      render(<Row task={OVERDUE} />);

      const marker = screen.getByTestId('dashboard-task-overdue');
      expect(marker).toHaveTextContent(OVERDUE_MARKER.label);
      expect(marker).toHaveAttribute('title', OVERDUE_MARKER.description);
    });

    it('names the day it was due rather than a relative one', () => {
      render(<Row task={OVERDUE} />);

      const chip = screen.getByTestId('dashboard-task-chip');
      expect(chip).toHaveTextContent('Sat 25 Jul');
      expect(chip).toHaveAttribute('datetime', '2026-07-25');
    });

    it('draws its bar and chip as destructive, even when due in a journal', () => {
      render(
        <Row
          task={{
            ...OVERDUE,
            due_journal: { id: 44, title: 'Offsite', date: '2026-07-25' },
          }}
        />
      );

      expect(screen.getByTestId('dashboard-task-accent')).toHaveClass(
        'bg-destructive'
      );
      expect(screen.getByTestId('dashboard-task-chip')).toHaveClass(
        'border-destructive',
        'text-destructive'
      );
    });
  });

  it('marks its decorative icons as hidden from assistive tech', () => {
    const { container } = render(<Row task={dashboardTask()} />);

    const icons = container.querySelectorAll('svg');
    expect(icons.length).toBeGreaterThan(0);
    icons.forEach(icon => {
      expect(icon).toHaveAttribute('aria-hidden', 'true');
    });
  });

  it('is a list item, so the card’s labelled list holds real entries (W4)', () => {
    render(
      <ul>
        <Row task={dashboardTask()} />
      </ul>
    );

    expect(screen.getAllByRole('listitem')[0]).toHaveAttribute(
      'data-testid',
      'dashboard-task-12'
    );
  });

  /** See `expectWrapsLongWords`; the real measurement is in the e2e (W3). */
  describe('long unbroken content (W3)', () => {
    const UNBROKEN = 'Supercalifragilistic' + 'x'.repeat(120);

    it('lets a long commitment break rather than widen the column', () => {
      render(<Row task={dashboardTask({ text: UNBROKEN })} />);

      expectWrapsLongWords(screen.getByText(UNBROKEN));
    });

    it('lets a long due-journal title break', () => {
      render(
        <Row
          task={dashboardTask({
            due_journal: { id: 44, title: UNBROKEN, date: '2026-07-31' },
          })}
        />
      );

      expectWrapsLongWords(screen.getByTestId('dashboard-task-due'));
    });

    it('lets a long contact name break', () => {
      render(
        <Row
          task={dashboardTask({
            contacts: [{ contact_id: 7, name: UNBROKEN, photo_url: null }],
          })}
        />
      );

      expectWrapsLongWords(screen.getByText(UNBROKEN));
    });
  });
});
