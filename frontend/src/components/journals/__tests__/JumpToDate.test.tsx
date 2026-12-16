/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor } from '@testing-library/react';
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
    render(<JumpToDate onChange={jest.fn()} testIdPrefix='jump-date-button' />);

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
      />
    );

    await user.click(screen.getByTestId('jump-date-button'));
    await user.click(screen.getByRole('button', { name: /December 15th/ }));

    expect(onChange).toHaveBeenCalledWith('2026-12-15');
    await waitFor(() =>
      expect(screen.queryByRole('grid')).not.toBeInTheDocument()
    );
  });
});
