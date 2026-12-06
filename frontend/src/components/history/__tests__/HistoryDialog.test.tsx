/**
 * @jest-environment jsdom
 */

import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { HistoryDialog } from '../HistoryDialog';

function WithTrigger() {
  const [open, setOpen] = useState(false);
  return (
    <HistoryDialog
      subject='Groceries'
      description='Changes, most recent first.'
      open={open}
      onOpenChange={setOpen}
      trigger={<button type='button'>History</button>}
    >
      <p>No changes yet.</p>
    </HistoryDialog>
  );
}

describe('HistoryDialog with a trigger', () => {
  it('leaves focus to Radix and does not watch the page after it closes', async () => {
    const user = userEvent.setup();
    render(<WithTrigger />);
    const trigger = screen.getByRole('button', { name: 'History' });

    await user.click(trigger);
    await screen.findByRole('dialog', { name: 'History: Groceries' });
    const watch = jest.spyOn(document, 'addEventListener');
    await user.keyboard('{Escape}');

    await waitFor(() => expect(trigger).toHaveFocus());
    expect(watch).not.toHaveBeenCalledWith(
      'focusin',
      expect.any(Function),
      true
    );
    watch.mockRestore();
  });
});
