/**
 * Driving the phone Journals tab's Tags sheet: the journal tag tree as a
 * bottom sheet, opened from the Tags control on `/journals`.
 */

import { expect, type Locator, type Page } from '@playwright/test';

/**
 * The Tags control on the Journals page. By test id: while the sheet is open
 * Radix hides the rest of the page, the trigger included, from the
 * accessibility tree.
 */
export function journalTagsTrigger(page: Page): Locator {
  return page.getByTestId('journal-tags-trigger');
}

/** The open Tags sheet. */
export function journalTagsSheet(page: Page): Locator {
  return page.getByRole('dialog', { name: 'Journal tags' });
}

/** A tag's link in the sheet, located by the tag's id. */
export function sheetTagLink(page: Page, tagId: string): Locator {
  return journalTagsSheet(page).getByTestId(
    `nav-link-sheet-journal-tag-${tagId}`
  );
}

/** A branch's expand/collapse toggle in the sheet. */
export function sheetTagToggle(page: Page, tagId: string): Locator {
  return journalTagsSheet(page).getByTestId(
    `sheet-journal-tag-toggle-${tagId}`
  );
}

/**
 * Open `/journals` and its Tags sheet.
 *
 * Waits for the list to be ready first: the page scrolls itself while its
 * first page lands, and a tap before then can miss. The sheet's state is read
 * from the trigger's `aria-expanded`, which Radix flips at once, not from the
 * sheet's visibility, which waits out the slide-in.
 */
export async function openJournalTagsSheet(page: Page): Promise<Locator> {
  await page.goto('/journals');
  await expect(page.getByTestId('journals-list-ready')).toBeVisible();

  const trigger = journalTagsTrigger(page);
  await trigger.click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');

  const sheet = journalTagsSheet(page);
  await expect(sheet).toBeVisible();
  return sheet;
}
