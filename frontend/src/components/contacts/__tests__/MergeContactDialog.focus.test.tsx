import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { currentContact, mockOtherContact } from '@/test-utils/merge-contacts';
import { MergeContactDialog } from '../MergeContactDialog';
import { ContactResource } from '@/types/contacts';

jest.mock('@/lib/api/contacts', () => ({
  useMergeContact: () => ({ mutateAsync: jest.fn(), isPending: false }),
  useContact: (id: string) => ({
    data: id === '2' ? { data: mockOtherContact } : undefined,
  }),
}));

jest.mock('../ContactSearchCombobox', () => ({
  ContactSearchCombobox: ({
    onSelect,
  }: {
    onSelect: (c: ContactResource) => void;
  }) => (
    <button type='button' onClick={() => onSelect(mockOtherContact)}>
      pick-other
    </button>
  ),
}));

function ContactPage() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type='button' onClick={() => setOpen(true)}>
        Merge
      </button>
      <MergeContactDialog
        currentContact={currentContact}
        open={open}
        onOpenChange={setOpen}
      />
    </>
  );
}

describe('MergeContactDialog focus on close', () => {
  it('returns focus to Merge when the selection step is cancelled', async () => {
    const user = userEvent.setup();
    render(<ContactPage />);
    const opener = screen.getByRole('button', { name: 'Merge' });

    await user.click(opener);
    await user.click(await screen.findByRole('button', { name: 'Cancel' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it('returns focus to Merge when the conflict step is cancelled', async () => {
    const user = userEvent.setup();
    render(<ContactPage />);
    const opener = screen.getByRole('button', { name: 'Merge' });

    await user.click(opener);
    await user.click(await screen.findByText('pick-other'));
    await user.click(screen.getByRole('button', { name: 'Next' }));
    await screen.findByRole('dialog', { name: 'Resolve Merge Conflicts' });
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(opener).toHaveFocus());
  });
});
