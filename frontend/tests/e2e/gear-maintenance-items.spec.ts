import { test, expect } from './fixtures';
import { TestDataManager } from './data-management';

test.describe('Gear maintained on a journal', () => {
  test('creates an entry for two gear items, then swaps one', async ({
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
    const helmet = await dataManager.createGearItem('Helmet');
    const selector = page.getByTestId('gear-item-selector');
    const rows = page.getByTestId('gear-maintenance-item-row');
    const pick = async (name: string) => {
      await selector.click();
      await page.getByPlaceholder('Search gear items...').fill(name);
      await page.getByRole('option', { name }).click();
    };

    await page.goto('/journals/new');
    await page.getByLabel(/^gear maintenance$/i).check();
    await page.getByLabel(/title/i).fill('Yearly gear check');
    await page.getByLabel(/content/i).fill('Checked and cleaned.');
    await pick(rope.name);
    await pick(harness.name);
    await expect(rows).toHaveText([rope.name, harness.name]);
    await page.getByLabel('Maintenance Type').click();
    await page.getByRole('option', { name: 'routine inspection' }).click();

    const created = page.waitForResponse(
      response =>
        response.url().endsWith('/api/journals') &&
        response.request().method() === 'POST'
    );
    await page.getByRole('button', { name: /create journal/i }).click();
    const response = await created;
    expect(response.status()).toBe(201);
    const journalId: string = (await response.json()).data.id;
    testCleanup(async () => {
      await page.request.delete(`/api/journals/${journalId}`);
    });

    await page.waitForURL(`**/journals/${journalId}`);
    await page.getByRole('button', { name: 'Expand Gear Maintenance' }).click();
    const gear = page.getByTestId('gear-maintenance-item');
    await expect(gear).toHaveText([rope.name, harness.name]);

    const editor = page.getByTestId('gear-maintenance-type-editor');
    await editor.getByRole('button', { name: /edit/i }).click();
    await page.getByRole('button', { name: `Remove ${rope.name}` }).click();
    await expect(
      page.getByRole('button', { name: `Remove ${harness.name}` })
    ).toBeFocused();
    await pick(helmet.name);
    await editor.getByRole('button', { name: /save/i }).click();
    await expect(gear).toHaveText([harness.name, helmet.name]);

    await page.reload();
    await page.getByRole('button', { name: 'Expand Gear Maintenance' }).click();
    await expect(gear).toHaveText([harness.name, helmet.name]);
  });
});
