/**
 * @jest-environment jsdom
 */

import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GearMaintenanceTypeEditor } from '../GearMaintenanceTypeEditor';
import { GearUsageTypeEditor } from '../GearUsageTypeEditor';
import { createGearItem } from '@/lib/api/gearItems';
import { renderWithProviders } from '@/test-utils';

jest.mock('@/lib/api/gearItems', () => ({
  getGearItems: jest.fn().mockResolvedValue([
    { id: 'g1', name: 'Rope' },
    { id: 'g2', name: 'Rope' },
    { id: 'g3', name: 'Harness' },
    { id: 'g4', name: 'Helmet' },
  ]),
  createGearItem: jest.fn(),
}));

jest.mock('@/lib/api/integrations', () => ({
  useIntegrations: () => ({ data: { data: [] } }),
}));

describe.each([
  ['GearMaintenanceTypeEditor', GearMaintenanceTypeEditor],
  ['GearUsageTypeEditor', GearUsageTypeEditor],
])('%s — gear item picker', (_name, Editor) => {
  it('moves focus to the gear item selector when an item is removed', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Editor createMode />);
    const selector = screen.getByTestId('gear-item-selector');
    await user.click(selector);
    const [rope] = await screen.findAllByRole('option', { name: 'Rope' });
    await user.click(rope);

    await user.click(
      await screen.findByRole('button', { name: 'Remove Rope' })
    );

    expect(selector).toHaveFocus();
  });

  it('returns focus to the gear item selector when the create dialog closes', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Editor createMode />);
    const selector = screen.getByTestId('gear-item-selector');

    await user.click(selector);
    await user.type(
      screen.getByPlaceholderText('Search gear items...'),
      'Tent'
    );
    await user.click(
      await screen.findByRole('button', { name: /Create Gear Item/ })
    );
    await screen.findByRole('dialog', { name: 'Create Gear Item' });
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(selector).toHaveFocus());
  });

  it('moves focus to the next row when one is left', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Editor createMode />);
    for (const name of ['Harness', 'Helmet']) {
      await user.click(screen.getByTestId('gear-item-selector'));
      await user.click(await screen.findByRole('option', { name }));
    }

    await user.click(screen.getByRole('button', { name: 'Remove Harness' }));

    expect(screen.getByRole('button', { name: 'Remove Helmet' })).toHaveFocus();
  });

  it('keeps the create dialog open until the item is created', async () => {
    const user = userEvent.setup();
    let finish = (_item: { id: string; name: string }) => {};
    jest.mocked(createGearItem).mockReturnValue(
      new Promise(resolve => {
        finish = resolve as typeof finish;
      })
    );
    renderWithProviders(<Editor createMode />);
    await user.click(screen.getByTestId('gear-item-selector'));
    await user.type(
      screen.getByPlaceholderText('Search gear items...'),
      'Tent'
    );
    await user.click(
      await screen.findByRole('button', { name: /Create Gear Item/ })
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Create Gear Item',
    });
    await user.type(within(dialog).getByLabelText('Name'), 'Tent');
    await user.click(within(dialog).getByRole('button', { name: 'Create' }));

    await user.keyboard('{Escape}');
    expect(dialog).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: 'Cancel' })
    ).toBeDisabled();

    await act(async () => finish({ id: 'g5', name: 'Tent' }));
    await waitFor(() => expect(dialog).not.toBeInTheDocument());
  });

  it('adds a second item of the same name with the keyboard', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Editor createMode />);
    const selector = screen.getByTestId('gear-item-selector');

    for (const listed of [1, 2]) {
      await user.click(selector);
      await screen.findAllByRole('option', { name: /Rope/ });
      await user.keyboard('rope{Enter}');
      await waitFor(() =>
        expect(
          screen.getAllByRole('button', { name: 'Remove Rope' })
        ).toHaveLength(listed)
      );
    }
  });

  it('searches gear by name only', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Editor createMode />);

    await user.click(screen.getByTestId('gear-item-selector'));
    await screen.findAllByRole('option', { name: 'Rope' });
    await user.keyboard('g1');

    expect(screen.queryByRole('option')).not.toBeInTheDocument();
  });
});
