import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ReviewQueueSidebar } from '../ReviewQueueSidebar';

let mockReturnFocusTo: (() => HTMLElement | null) | undefined;

jest.mock('@/lib/api/journals', () => ({
  useReviewItems: () => ({
    data: {
      data: [
        {
          id: 7,
          attributes: {
            source_journal: {
              id: 1,
              title: 'Morning walk',
              event_date_range: { start: '2026-01-01', end: '2026-01-01' },
            },
            candidate_journal: {
              id: 2,
              title: 'Walk',
              event_date_range: { start: '2026-01-01', end: '2026-01-01' },
            },
            reason: 'duplicate_journal',
            confidence_score: 0.9,
          },
        },
      ],
      meta: { total_count: 1 },
    },
    isLoading: false,
  }),
  useDismissReviewItem: () => ({ mutate: jest.fn(), isPending: false }),
  useAutoMergeReviewItems: () => ({ mutate: jest.fn(), isPending: false }),
}));

jest.mock('../MergeJournalDialog', () => ({
  MergeJournalDialog: ({
    returnFocusTo,
  }: {
    returnFocusTo?: () => HTMLElement | null;
  }) => {
    mockReturnFocusTo = returnFocusTo;
    return null;
  },
}));

function JournalsPage({ queueCount }: { readonly queueCount: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {queueCount > 0 && (
        <button type='button' onClick={() => setOpen(true)}>
          Review Queue
        </button>
      )}
      <button type='button'>Export Logbook</button>
      <ReviewQueueSidebar
        open={open}
        onOpenChange={setOpen}
        returnFocusTo={() =>
          screen.getByRole('button', { name: 'Export Logbook', hidden: true })
        }
      />
    </>
  );
}

describe('ReviewQueueSidebar focus on close', () => {
  it('returns focus to Review Queue when the sheet closes', async () => {
    const user = userEvent.setup();
    render(<JournalsPage queueCount={1} />);
    const opener = screen.getByRole('button', { name: 'Review Queue' });

    await user.click(opener);
    await screen.findByRole('dialog');
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it('gives focus to the fallback once Review Queue has gone', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<JournalsPage queueCount={1} />);

    await user.click(screen.getByRole('button', { name: 'Review Queue' }));
    await screen.findByRole('dialog');
    rerender(<JournalsPage queueCount={0} />);
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: 'Export Logbook' })
      ).toHaveFocus()
    );
  });

  it('sends focus from a finished merge to the queue heading', async () => {
    const user = userEvent.setup();
    render(<JournalsPage queueCount={1} />);
    await user.click(screen.getByRole('button', { name: 'Review Queue' }));
    await user.click(await screen.findByTestId('queue-confirm-match-btn-7'));

    expect(mockReturnFocusTo?.()).toBe(
      screen.getByRole('heading', { name: /Review Queue/ })
    );
  });
});
