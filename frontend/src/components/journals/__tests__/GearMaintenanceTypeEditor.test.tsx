/**
 * @jest-environment jsdom
 */

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GearMaintenanceTypeEditor } from '../type-editors/GearMaintenanceTypeEditor';
import { renderWithProviders } from '@/test-utils';
import * as gearItemsApi from '@/lib/api/gearItems';

jest.mock('@/lib/api/gearItems', () => ({
  getGearItems: jest.fn(),
  createGearItem: jest.fn(),
}));

jest.mock('sonner', () => ({
  toast: { error: jest.fn(), success: jest.fn() },
}));

describe('GearMaintenanceTypeEditor', () => {
  it('saves the chosen gear without the list it loaded', async () => {
    (gearItemsApi.getGearItems as jest.Mock).mockResolvedValue([
      { id: 'g1', name: 'Rope' },
      { id: 'g2', name: 'Harness' },
    ]);
    const onSave = jest.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderWithProviders(
      <GearMaintenanceTypeEditor
        data={{
          gear_item_id: 'g1',
          gear_item_ids: ['g1'],
          maintenance_type: 'calibration',
        }}
        onSave={onSave}
      />
    );

    await user.click(screen.getByRole('button', { name: /edit/i }));
    await user.click(screen.getByTestId('gear-item-selector'));
    await user.click(await screen.findByRole('option', { name: 'Harness' }));
    await user.click(screen.getByRole('button', { name: /save/i }));

    expect(onSave).toHaveBeenCalledWith({
      gear_item_id: 'g2',
      maintenance_type: 'calibration',
    });
  });
});
