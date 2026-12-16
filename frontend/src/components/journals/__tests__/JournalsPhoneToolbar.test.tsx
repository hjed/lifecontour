/**
 * @jest-environment jsdom
 */

import { createRef, type RefObject } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalsPhoneToolbar } from '../JournalsPhoneToolbar';

jest.mock('../JournalTagsSheet', () => ({
  JournalTagsSheet: () => <button type='button'>Tags</button>,
}));

interface HarnessProps {
  readonly reviewQueueCount?: number;
  readonly onJumpToDate?: (date: string) => void;
  readonly onOpenExport?: () => void;
  readonly onOpenReviewQueue?: () => void;
  readonly moreButtonRef?: RefObject<HTMLButtonElement | null>;
}

function Harness({
  reviewQueueCount = 0,
  onJumpToDate = jest.fn(),
  onOpenExport = jest.fn(),
  onOpenReviewQueue = jest.fn(),
  moreButtonRef = createRef<HTMLButtonElement>(),
}: HarnessProps) {
  return (
    <JournalsPhoneToolbar
      viewMode='list'
      onViewModeChange={jest.fn()}
      anchorDate='2026-12-09'
      onJumpToDate={onJumpToDate}
      reviewQueueCount={reviewQueueCount}
      onOpenReviewQueue={onOpenReviewQueue}
      onOpenExport={onOpenExport}
      moreButtonRef={moreButtonRef}
      filtersSheet={<button type='button'>Filters</button>}
    />
  );
}

const moreButton = () => screen.getByTestId('journal-more-actions');

async function openMore(user: ReturnType<typeof userEvent.setup>) {
  await user.click(moreButton());
  return screen.findByRole('menu');
}

describe('JournalsPhoneToolbar', () => {
  beforeEach(() => {
    jest.useFakeTimers({ advanceTimers: true });
    jest.setSystemTime(new Date('2026-12-09T12:00:00'));
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('puts the view menu, Tags, Filters and More in one row', () => {
    render(<Harness />);

    expect(screen.getByTestId('journal-view-menu')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tags' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Filters' })).toBeInTheDocument();
    expect(moreButton()).toBeInTheDocument();
  });

  it('offers jump to date and export, and the review queue only when it has items', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const { unmount } = render(<Harness />);

    await openMore(user);
    expect(
      screen.getAllByRole('menuitem').map(item => item.textContent?.trim())
    ).toEqual(['Jump to date', 'Export logbook']);
    unmount();

    render(<Harness reviewQueueCount={3} />);
    await openMore(user);
    expect(
      screen.getAllByRole('menuitem').map(item => item.textContent?.trim())
    ).toEqual(['Jump to date', 'Export logbook', 'Review queue (3)']);
  });

  it('says on More when the review queue has items', () => {
    const { unmount } = render(<Harness />);
    expect(moreButton()).toHaveAccessibleName('More journal actions');
    unmount();

    render(<Harness reviewQueueCount={4} />);
    expect(moreButton()).toHaveAccessibleName(
      'More journal actions, 4 to review'
    );
  });

  it('opens the export dialog and the review queue from the menu', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const onOpenExport = jest.fn();
    const onOpenReviewQueue = jest.fn();
    render(
      <Harness
        reviewQueueCount={2}
        onOpenExport={onOpenExport}
        onOpenReviewQueue={onOpenReviewQueue}
      />
    );

    await openMore(user);
    await user.click(screen.getByRole('menuitem', { name: 'Export logbook' }));
    expect(onOpenExport).toHaveBeenCalled();

    await openMore(user);
    await user.click(
      screen.getByRole('menuitem', { name: 'Review queue (2)' })
    );
    expect(onOpenReviewQueue).toHaveBeenCalled();
  });

  it('jumps to a date from a sheet and returns focus to More', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const onJumpToDate = jest.fn();
    render(<Harness onJumpToDate={onJumpToDate} />);

    await openMore(user);
    await user.click(screen.getByRole('menuitem', { name: 'Jump to date' }));
    expect(await screen.findByTestId('jump-date-sheet')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /December 15th/ }));

    expect(onJumpToDate).toHaveBeenCalledWith('2026-12-15');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(moreButton()).toHaveFocus());
  });

  it('hands the More button to the page for returning focus', () => {
    const moreButtonRef = createRef<HTMLButtonElement>();
    render(<Harness moreButtonRef={moreButtonRef} />);

    expect(moreButtonRef.current).toBe(moreButton());
  });
});
