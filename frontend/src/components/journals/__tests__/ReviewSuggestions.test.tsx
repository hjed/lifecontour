import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ReviewSuggestions } from '../ReviewSuggestions';
import type { ReviewSuggestion } from '@/types/journals';

const mockMerge = jest.fn();

jest.mock('@/lib/api/journals', () => ({
  useDismissReviewItem: () => ({ mutate: jest.fn(), isPending: false }),
  useMergeJournal: () => ({ mutateAsync: mockMerge, isPending: false }),
  useJournal: (id: string) => ({
    data: id
      ? {
          data: {
            id,
            type: 'journals',
            attributes: {
              title: `Journal ${id}`,
              content: '',
              event_date_range: null,
              types: ['note'],
              contacts: [],
              tags: [],
              type_data: {},
            },
          },
        }
      : null,
    isPending: false,
  }),
}));

jest.mock('../JournalSearchCombobox', () => ({
  JournalSearchCombobox: () => null,
}));

const SUGGESTION: ReviewSuggestion = {
  id: 7,
  reason: 'duplicate_journal',
  confidence_score: 0.9,
  candidate_journal_id: 2,
  candidate_journal_title: 'Possible duplicate',
};

function JournalPage({
  suggestions,
}: {
  readonly suggestions: ReviewSuggestion[];
}) {
  return (
    <>
      <button type='button'>Merge journal</button>
      <ReviewSuggestions
        journalId='1'
        suggestions={suggestions}
        returnFocusTo={() =>
          screen.getByRole('button', { name: 'Merge journal', hidden: true })
        }
      />
    </>
  );
}

describe('ReviewSuggestions focus on close', () => {
  beforeEach(() => {
    mockMerge.mockReset();
  });

  it('returns focus to Confirm Match when the merge is cancelled', async () => {
    const user = userEvent.setup();
    render(<JournalPage suggestions={[SUGGESTION]} />);
    const opener = screen.getByTestId('confirm-match-btn-7');

    await user.click(opener);
    await screen.findByText(/Resolve Merge Conflicts/i);
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it('gives focus to the fallback once the merged suggestion has gone', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<JournalPage suggestions={[SUGGESTION]} />);
    mockMerge.mockImplementation(async () => {
      rerender(<JournalPage suggestions={[]} />);
    });

    await user.click(screen.getByTestId('confirm-match-btn-7'));
    await screen.findByText(/Resolve Merge Conflicts/i);
    await user.click(screen.getByRole('button', { name: 'Resolve and Merge' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: 'Merge journal' })
      ).toHaveFocus()
    );
  });
});
