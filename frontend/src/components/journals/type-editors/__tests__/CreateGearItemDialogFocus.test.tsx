/**
 * @jest-environment jsdom
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GearMaintenanceTypeEditor } from '../GearMaintenanceTypeEditor';
import { GearUsageTypeEditor } from '../GearUsageTypeEditor';
import { renderWithProviders } from '@/test-utils';

jest.mock('@/lib/api/gearItems', () => ({
  getGearItems: jest.fn().mockResolvedValue([]),
  createGearItem: jest.fn(),
}));

jest.mock('@/lib/api/integrations', () => ({
  useIntegrations: () => ({ data: { data: [] } }),
}));

describe.each([
  ['GearMaintenanceTypeEditor', GearMaintenanceTypeEditor],
  ['GearUsageTypeEditor', GearUsageTypeEditor],
])('%s — create gear item dialog', (_name, Editor) => {
  it('returns focus to the gear item selector when it closes', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Editor createMode />);
    const selector = screen.getByTestId('gear-item-selector');

    await user.click(selector);
    await user.click(
      await screen.findByRole('button', { name: /Create Gear Item/ })
    );
    await screen.findByRole('dialog', { name: 'Create Gear Item' });
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(selector).toHaveFocus());
  });
});
