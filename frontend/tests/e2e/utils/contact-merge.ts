import { expect, type Locator, type Page } from '@playwright/test';

async function selectSourceInCombobox(
  dialog: Locator,
  query: string
): Promise<void> {
  const combobox = dialog.getByRole('combobox');
  await combobox.clear();
  await combobox.fill(query);

  const option = dialog.locator('li[role="option"]').first();
  await expect(option).toBeVisible({ timeout: 15000 });
  await option.click();
}

/**
 * The contacts search endpoint is MeiliSearch-backed with async indexing, so a
 * freshly-created contact is not immediately findable. Poll the API until the
 * target contact appears before driving the (search-backed) combobox.
 */
export async function waitUntilSearchable(
  page: Page,
  query: string,
  id: string
) {
  await expect
    .poll(
      async () => {
        const res = await page.request.get(
          `/api/search/contacts?q=${encodeURIComponent(query)}&limit=20`
        );
        if (!res.ok()) return false;
        const body = await res.json();
        return (body.data ?? []).some((c: { id: string }) => c.id === id);
      },
      { timeout: 30000, intervals: [500, 1000, 2000] }
    )
    .toBe(true);
}

/**
 * Open the merge dialog from the detail page action area.
 *
 * The action button sits high on the page; Playwright scrolls it to the top to
 * click, where the `z-50` sticky app header overlaps it. A real user taps the
 * (visible) button fine — so activate it via the keyboard to avoid the
 * sticky-header hit-test artifact while still exercising keyboard operability.
 */
export async function openMergeDialog(page: Page): Promise<Locator> {
  const mergeButton = page.getByRole('button', { name: /merge contact/i });
  await expect(mergeButton).toBeVisible();
  await mergeButton.focus();
  await mergeButton.press('Enter');

  const dialog = page
    .getByRole('dialog')
    .filter({ hasText: /Merge Another Contact/i });
  await expect(dialog).toBeVisible();
  return dialog;
}

/**
 * Search the merge dialog for the contact to merge in, and select it. Retries
 * the fill and click together, to absorb debounce and blur races.
 */
export async function chooseMergeSource(
  dialog: Locator,
  query: string
): Promise<void> {
  await expect(async () => {
    await selectSourceInCombobox(dialog, query);
    await expect(dialog.getByText(/Selected to merge:/i)).toBeVisible({
      timeout: 2000,
    });
  }).toPass({ timeout: 20000 });
  // The results are positioned over the footer; wait for them to close so
  // they can't intercept the Next click.
  await expect(dialog.locator('li[role="option"]')).toHaveCount(0);
}
