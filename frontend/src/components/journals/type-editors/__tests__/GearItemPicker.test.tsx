/**
 * @jest-environment jsdom
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GearUsageTypeEditor } from '../GearUsageTypeEditor';
import { renderWithProviders } from '@/test-utils';

jest.mock('@/lib/api/gearItems', () => ({
  getGearItems: jest.fn().mockResolvedValue([
    { id: 'g1', name: 'Rope' },
    { id: 'g2', name: 'Rope' },
  ]),
  createGearItem: jest.fn(),
}));

jest.mock('@/lib/api/integrations', () => ({
  useIntegrations: () => ({ data: { data: [] } }),
}));

describe.each([['GearUsageTypeEditor', GearUsageTypeEditor]])(
  '%s — gear item picker',
  (_name, Editor) => {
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
  }
);
