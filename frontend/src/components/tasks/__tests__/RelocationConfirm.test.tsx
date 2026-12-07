/**
 * @jest-environment jsdom
 */

import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RelocationConfirm } from '../RelocationConfirm';

function TaskDetails() {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <button type='button' onClick={() => setAsking(true)}>
        Save
      </button>
      <RelocationConfirm
        open={asking}
        taskId='7'
        title='Take this task off its list?'
        description='It will move to your inbox.'
        action='Take it off'
        keep='Keep it on the list'
        onConfirm={() => setAsking(false)}
        onKeep={() => setAsking(false)}
      />
    </>
  );
}

describe('RelocationConfirm focus on close', () => {
  it('returns focus to the control that asked when the task is kept', async () => {
    const user = userEvent.setup();
    render(<TaskDetails />);
    const save = screen.getByRole('button', { name: 'Save' });

    await user.click(save);
    await screen.findByRole('alertdialog');
    await user.click(
      screen.getByRole('button', { name: 'Keep it on the list' })
    );

    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    await waitFor(() => expect(save).toHaveFocus());
  });
});
