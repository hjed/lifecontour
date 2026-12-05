import { expect, type Locator, type Page } from '@playwright/test';

/**
 * Open the phone's navigation sheet from the header's menu button and return
 * it once it shows.
 */
export async function openNavigationSheet(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: 'Open navigation menu' }).click();
  const sheet = page.getByRole('dialog', { name: 'Navigation' });
  await expect(sheet).toBeVisible();
  return sheet;
}
