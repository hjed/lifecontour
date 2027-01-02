/**
 * @jest-environment jsdom
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import { GearMaintenanceTypeEditor } from '../type-editors/GearMaintenanceTypeEditor';
import { renderWithProviders } from '@/test-utils';
import * as gearItemsApi from '@/lib/api/gearItems';
import type { GearMaintenanceData } from '@/types/journals';

jest.mock('@/lib/api/gearItems', () => ({
  getGearItems: jest.fn(),
  createGearItem: jest.fn(),
}));

jest.mock('sonner', () => ({
  toast: { error: jest.fn(), success: jest.fn() },
}));

const maintaining = (...gearItemIds: string[]): GearMaintenanceData => ({
  gear_item_id: gearItemIds[0] ?? null,
  gear_item_ids: gearItemIds,
  maintenance_type: 'calibration',
});

describe('GearMaintenanceTypeEditor', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (gearItemsApi.getGearItems as jest.Mock).mockResolvedValue([
      { id: 'g1', name: 'Rope' },
      { id: 'g2', name: 'Harness' },
      { id: 'g3', name: 'Helmet' },
    ]);
  });

  const renderEditor = (data?: GearMaintenanceData | null) => {
    const onSave = jest.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    const view = renderWithProviders(
      <GearMaintenanceTypeEditor data={data} onSave={onSave} />
    );
    return {
      onSave,
      user,
      edit: () => user.click(screen.getByRole('button', { name: /edit/i })),
      save: () => user.click(screen.getByRole('button', { name: /save/i })),
      add: async (name: string) => {
        await user.click(screen.getByTestId('gear-item-selector'));
        await user.click(await screen.findByRole('option', { name }));
      },
      remove: async (name: string) =>
        user.click(
          await screen.findByRole('button', { name: `Remove ${name}` })
        ),
      refresh: (refreshed: GearMaintenanceData) =>
        view.rerender(
          <GearMaintenanceTypeEditor data={refreshed} onSave={onSave} />
        ),
    };
  };

  const summaryGear = () =>
    within(screen.getByTestId('gear-maintenance-summary'))
      .getAllByTestId('gear-maintenance-item')
      .map(item => item.textContent);

  it('lists every gear item by name', async () => {
    renderEditor(maintaining('g1', 'g3'));

    await waitFor(() => expect(summaryGear()).toEqual(['Rope', 'Helmet']));
  });

  it('saves the gear added and removed, not the list', async () => {
    const { onSave, edit, add, remove, save } = renderEditor(
      maintaining('g1', 'g2')
    );

    await edit();
    await add('Helmet');
    await remove('Rope');
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      add_gear_item_ids: ['g3'],
      remove_gear_item_ids: ['g1'],
    });
  });

  it('sends no gear when only other details changed', async () => {
    const { onSave, user, edit, save } = renderEditor(maintaining('g1'));

    await edit();
    await user.click(screen.getByLabelText('Climbing'));
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      activity_types: ['climbing'],
    });
  });

  it('sends no gear for an item removed and added back', async () => {
    const { onSave, edit, add, remove, save } = renderEditor(
      maintaining('g1', 'g2')
    );

    await edit();
    await remove('Rope');
    await add('Rope');
    await save();

    expect(onSave).toHaveBeenCalledWith({ maintenance_type: 'calibration' });
  });

  it('does not remove gear that arrived while it was being edited', async () => {
    const { onSave, edit, add, refresh, save } = renderEditor(
      maintaining('g1')
    );

    await edit();
    refresh(maintaining('g1', 'g2'));
    await add('Helmet');
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      add_gear_item_ids: ['g3'],
    });
  });

  it('edits the gear that arrived while it was closed', async () => {
    const { onSave, edit, remove, refresh, save } = renderEditor(
      maintaining('g1')
    );
    refresh(maintaining('g1', 'g2'));
    await waitFor(() => expect(summaryGear()).toEqual(['Rope', 'Harness']));

    await edit();
    await remove('Harness');
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      remove_gear_item_ids: ['g2'],
    });
  });

  it('lets the server judge removing the last item it knows of', async () => {
    const { onSave, edit, remove, save } = renderEditor(maintaining('g1'));

    await edit();
    await remove('Rope');
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      remove_gear_item_ids: ['g1'],
    });
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('allows removing the last item it loaded when more gear arrived', async () => {
    const { onSave, edit, remove, refresh, save } = renderEditor(
      maintaining('g1')
    );

    await edit();
    refresh(maintaining('g1', 'g2'));
    await remove('Rope');
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      remove_gear_item_ids: ['g1'],
    });
  });

  it('saves other details when gear arrived on an entry without any', async () => {
    const { onSave, user, edit, refresh, save } = renderEditor(maintaining());

    await edit();
    await user.click(screen.getByLabelText('Climbing'));
    refresh(maintaining('g2'));
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      activity_types: ['climbing'],
    });
  });

  it.each([undefined, null, {}])(
    'asks for gear before saving an entry stored as %p',
    async stored => {
      const { onSave, edit, save } = renderEditor(stored);

      await edit();
      await save();

      expect(onSave).not.toHaveBeenCalled();
      expect(toast.error).toHaveBeenCalledWith(
        'Gear Maintenance requires at least one gear item.'
      );
    }
  );

  it('can still be edited once its only gear item was deleted', async () => {
    const { onSave, user, edit, save } = renderEditor(maintaining());

    await edit();
    await user.click(screen.getByLabelText('Climbing'));
    await save();

    expect(onSave).toHaveBeenCalledWith({
      maintenance_type: 'calibration',
      activity_types: ['climbing'],
    });
  });

  it('gives a new journal its whole list', async () => {
    const onChange = jest.fn();
    const user = userEvent.setup();
    renderWithProviders(
      <GearMaintenanceTypeEditor createMode onChange={onChange} />
    );

    for (const name of ['Harness', 'Rope']) {
      await user.click(screen.getByTestId('gear-item-selector'));
      await user.click(await screen.findByRole('option', { name }));
    }

    expect(onChange).toHaveBeenLastCalledWith({ gear_item_ids: ['g2', 'g1'] });
  });
});
