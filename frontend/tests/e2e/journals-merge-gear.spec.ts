import { test, expect } from './fixtures';
import { TestDataManager } from './data-management';
import { selectJournalInCombobox } from './utils/journal-combobox';

test.describe('Merging journals that list gear', () => {
  test('keeps the gear of both maintenance journals, shown by name', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new TestDataManager(page);
    testCleanup(async () => {
      await dataManager.cleanup();
    });
    const rope = await dataManager.createGearItem('Rope');
    const harness = await dataManager.createGearItem('Harness');
    const dates = {
      start: '2025-03-08T09:00:00.000Z',
      end: '2025-03-08T17:00:00.000Z',
    };
    const target = await dataManager.createGearMaintenanceJournal({
      title: 'Rope check',
      gearItemIds: [rope.id],
      ...dates,
    });
    const source = await dataManager.createGearMaintenanceJournal({
      title: 'Harness check',
      gearItemIds: [harness.id],
      ...dates,
    });

    await page.goto(`/journals/${target.id}`);
    await page.getByRole('button', { name: /merge journal/i }).click();
    const picker = page
      .getByRole('dialog')
      .filter({ hasText: 'Merge Another Journal' });
    await expect(async () => {
      await selectJournalInCombobox(picker, source.title);
      await expect(picker.getByText('Selected to merge:')).toBeVisible({
        timeout: 2000,
      });
    }).toPass({ timeout: 20000 });
    await picker.getByRole('button', { name: /next/i }).click();

    const resolution = page
      .getByRole('dialog')
      .filter({ hasText: 'Resolve Merge Conflicts' });
    await expect(
      resolution
        .getByRole('list', { name: 'Gear Maintenance — Gear (combined)' })
        .getByRole('listitem')
    ).toHaveText([rope.name, harness.name]);
    await resolution
      .getByRole('button', { name: /resolve and merge/i })
      .click();
    await expect(resolution).toBeHidden();

    await page.reload();
    await page.getByRole('button', { name: 'Expand Gear Maintenance' }).click();
    await expect(page.getByTestId('gear-maintenance-item')).toHaveText([
      rope.name,
      harness.name,
    ]);
  });
});
