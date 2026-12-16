/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalViewMenu } from '../JournalViewMenu';

describe('JournalViewMenu', () => {
  it('names the current view on its trigger', () => {
    render(<JournalViewMenu value='week' onChange={jest.fn()} />);

    expect(
      screen.getByRole('button', { name: 'View: Week' })
    ).toHaveTextContent('Week');
  });

  it('offers every view with the current one checked', async () => {
    const user = userEvent.setup();
    render(<JournalViewMenu value='list' onChange={jest.fn()} />);

    await user.click(screen.getByTestId('journal-view-menu'));

    const items = await screen.findAllByRole('menuitemradio');
    expect(items.map(item => item.textContent?.trim())).toEqual([
      'List',
      'Month',
      'Week',
      'Day',
      'Agenda',
    ]);
    expect(screen.getByRole('group', { name: 'View' })).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: 'List' })).toBeChecked();
  });

  it('reports the view picked', async () => {
    const user = userEvent.setup();
    const onChange = jest.fn();
    render(<JournalViewMenu value='list' onChange={onChange} />);

    await user.click(screen.getByTestId('journal-view-menu'));
    await user.click(await screen.findByRole('menuitemradio', { name: 'Day' }));

    expect(onChange).toHaveBeenCalledWith('day');
  });
});
