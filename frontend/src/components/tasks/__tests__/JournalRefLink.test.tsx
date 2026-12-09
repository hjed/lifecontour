/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import type { TaskJournalRef } from '@/types/tasks';
import { JournalRefLink } from '../JournalRefLink';

const CLUB_MEETING: TaskJournalRef = {
  id: 12,
  title: 'Club meeting',
  date: '2026-11-18',
  cancelled: false,
};

describe('JournalRefLink', () => {
  it('links to the journal, named by its title and day', () => {
    render(<JournalRefLink journal={CLUB_MEETING} testId='some-journal' />);

    const link = screen.getByRole('link', {
      name: 'Club meeting · Wed 18 Nov',
    });
    expect(link).toHaveAttribute('href', '/journals/12');
    expect(link).toHaveAttribute('data-testid', 'some-journal');
    expect(link.querySelector('time')).toHaveAttribute(
      'datetime',
      '2026-11-18'
    );
    expect(link.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });

  it('says a cancelled journal is cancelled instead of dating it', () => {
    render(
      <JournalRefLink
        journal={{ ...CLUB_MEETING, cancelled: true }}
        testId='some-journal'
      />
    );

    expect(
      screen.getByRole('link', { name: 'Club meeting · journal cancelled' })
    ).toBeInTheDocument();
    expect(screen.getByTestId('some-journal').querySelector('time')).toBeNull();
  });
});
