import { expect, type Locator } from '@playwright/test';

/**
 * Fill the journal search in `scope`, wait for its results, and click the one
 * matching `title`. Wrap the call in `expect().toPass()`: on a phone a
 * touch-blur can dismiss the results, and the whole sequence must retry.
 */
export async function selectJournalInCombobox(
  scope: Locator,
  title: string
): Promise<void> {
  const combobox = scope.getByRole('combobox');
  await combobox.clear();
  await combobox.fill(title);

  const option = scope.locator('li[role="option"]', { hasText: title });
  await expect(option).toBeVisible({ timeout: 15000 });
  await option.click();
}
