/**
 * @jest-environment jsdom
 */

import { useRef, useState } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JumpToDate } from '../JumpToDate';

describe('JumpToDate', () => {
  beforeEach(() => {
    jest.useFakeTimers({ advanceTimers: true });
    jest.setSystemTime(new Date('2026-12-09T12:00:00'));
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('invites a jump while no date is chosen', () => {
    render(
      <JumpToDate
        onChange={jest.fn()}
        testIdPrefix='jump-date-button'
        trigger='button'
      />
    );

    expect(screen.getByTestId('jump-date-button')).toHaveTextContent(
      'Jump to date...'
    );
  });

  it('shows the chosen date on its trigger', () => {
    render(
      <JumpToDate
        value='2026-12-09'
        onChange={jest.fn()}
        testIdPrefix='jump-date-button'
        trigger='button'
      />
    );

    expect(screen.getByTestId('jump-date-button')).toHaveTextContent(
      'December 9th, 2026'
    );
  });

  it('reports the day picked as a bare date and closes', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const onChange = jest.fn();
    render(
      <JumpToDate
        value='2026-12-09'
        onChange={onChange}
        testIdPrefix='jump-date-button'
        trigger='button'
      />
    );

    await user.click(screen.getByTestId('jump-date-button'));
    await user.click(screen.getByRole('button', { name: /December 15th/ }));

    expect(onChange).toHaveBeenCalledWith('2026-12-15');
    await waitFor(() =>
      expect(screen.queryByRole('grid')).not.toBeInTheDocument()
    );
  });

  it('opens on the chosen day', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    render(
      <JumpToDate
        value='2026-12-09'
        onChange={jest.fn()}
        testIdPrefix='jump-date-button'
        trigger='button'
      />
    );

    await user.click(screen.getByTestId('jump-date-button'));

    await waitFor(() =>
      expect(
        within(screen.getByRole('grid')).getByRole('button', {
          name: /December 9th/,
        })
      ).toHaveFocus()
    );
  });

  describe('without a trigger', () => {
    function MoreMenu({ onChange }: { onChange: (date: string) => void }) {
      const [open, setOpen] = useState(false);
      const [menuOpen, setMenuOpen] = useState(false);
      const moreRef = useRef<HTMLButtonElement>(null);
      return (
        <>
          <button type='button' ref={moreRef} onClick={() => setMenuOpen(true)}>
            More
          </button>
          {menuOpen && (
            <button
              type='button'
              onClick={() => {
                setMenuOpen(false);
                setOpen(true);
              }}
            >
              Jump to date
            </button>
          )}
          <JumpToDate
            value='2026-12-09'
            onChange={onChange}
            testIdPrefix='jump-date-sheet'
            trigger='none'
            open={open}
            onOpenChange={setOpen}
            returnFocusTo={() => moreRef.current}
          />
        </>
      );
    }

    it('renders nothing until opened', () => {
      render(<MoreMenu onChange={jest.fn()} />);

      expect(screen.queryByTestId('jump-date-sheet')).toBeNull();
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    it('returns focus to the menu button once its opener has gone', async () => {
      const user = userEvent.setup({
        advanceTimers: jest.advanceTimersByTime,
      });
      const onChange = jest.fn();
      render(<MoreMenu onChange={onChange} />);

      await user.click(screen.getByRole('button', { name: 'More' }));
      await user.click(screen.getByRole('button', { name: 'Jump to date' }));
      expect(await screen.findByTestId('jump-date-sheet')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /December 15th/ }));

      expect(onChange).toHaveBeenCalledWith('2026-12-15');
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'More' })).toHaveFocus()
      );
    });
  });
  describe('as a title', () => {
    function renderTitle(onChange = jest.fn()) {
      render(
        <JumpToDate
          value='2026-12-09'
          onChange={onChange}
          testIdPrefix='day-jump-date'
          trigger='title'
          label='Wednesday 9 December'
        />
      );
      return onChange;
    }

    it('shows the label on a popover trigger and on a phone sheet trigger', () => {
      renderTitle();

      for (const testId of ['day-jump-date', 'day-jump-date-sheet']) {
        const trigger = screen.getByTestId(testId);
        expect(trigger).toHaveTextContent('Wednesday 9 December');
        expect(trigger).toHaveAccessibleName(
          'Wednesday 9 December, jump to date'
        );
      }
      expect(screen.getByTestId('day-jump-date')).toHaveClass(
        'hidden',
        'md:flex'
      );
      expect(screen.getByTestId('day-jump-date-sheet')).toHaveClass(
        'md:hidden'
      );
    });

    it('picks a day from the phone sheet and returns focus to its trigger', async () => {
      const user = userEvent.setup({
        advanceTimers: jest.advanceTimersByTime,
      });
      const onChange = renderTitle();

      await user.click(screen.getByTestId('day-jump-date-sheet'));
      expect(
        await screen.findByRole('dialog', { name: 'Jump to date' })
      ).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /December 15th/ }));

      expect(onChange).toHaveBeenCalledWith('2026-12-15');
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      await waitFor(() =>
        expect(screen.getByTestId('day-jump-date-sheet')).toHaveFocus()
      );
    });
  });
});
