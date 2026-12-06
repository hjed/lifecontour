import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CalendarQuickCreateDialog } from '../CalendarQuickCreateDialog';

jest.mock('@/components/journals/JournalCreateForm', () => ({
  JournalCreateForm: ({ onCancel }: { onCancel: () => void }) => (
    <button type='button' onClick={onCancel}>
      Cancel
    </button>
  ),
}));

function Calendar() {
  const [open, setOpen] = useState(false);
  const [addShown, setAddShown] = useState(true);
  return (
    <>
      <div role='gridcell' tabIndex={0} data-testid='slot'>
        {addShown && (
          <button type='button' onClick={() => setOpen(true)}>
            Add
          </button>
        )}
      </div>
      <button type='button' onClick={() => setAddShown(false)}>
        Hide Add
      </button>
      <CalendarQuickCreateDialog
        open={open}
        onOpenChange={setOpen}
        initialDate='2026-03-01'
        returnFocusTo={() => screen.getByTestId('slot')}
      />
    </>
  );
}

describe('CalendarQuickCreateDialog focus on close', () => {
  it('returns focus to the control that opened it', async () => {
    const user = userEvent.setup();
    render(<Calendar />);
    const opener = screen.getByRole('button', { name: 'Add' });

    await user.click(opener);
    await screen.findByRole('dialog', { name: 'Quick Create Event' });
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it('gives focus to the slot when its Add button has gone', async () => {
    const user = userEvent.setup();
    render(<Calendar />);

    await user.click(screen.getByRole('button', { name: 'Add' }));
    await screen.findByRole('dialog', { name: 'Quick Create Event' });
    fireEvent.click(
      screen.getByRole('button', { name: 'Hide Add', hidden: true })
    );
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(screen.getByTestId('slot')).toHaveFocus());
  });
});
