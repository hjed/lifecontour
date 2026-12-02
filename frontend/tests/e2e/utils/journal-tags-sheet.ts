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
 * sheet's visibility. It returns once the slide-in has finished, so a touch
 * aimed at a row lands where the row stays.
 */
export async function openJournalTagsSheet(page: Page): Promise<Locator> {
  await page.goto('/journals');
  await expect(page.getByTestId('journals-list-ready')).toBeVisible();

  const trigger = journalTagsTrigger(page);
  await trigger.click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');

  const sheet = journalTagsSheet(page);
  await expect(sheet).toBeVisible();
  await sheet.evaluate(element =>
    Promise.all(element.getAnimations().map(animation => animation.finished))
  );
  return sheet;
}

/**
 * Press and hold on a target with a real touch, through Chromium's input
 * domain: Playwright's `tap()` lifts at once. Radix opens a context menu after
 * 700ms of touch and cancels it on any movement, so the touch starts and ends
 * at the same point with nothing between. The target is scrolled into view
 * first: a tag below a long tree's fold is outside the sheet's scroll area.
 */
export async function longPress(page: Page, target: Locator): Promise<void> {
  await target.scrollIntoViewIfNeeded({ timeout: 2000 });
  const box = await target.boundingBox({ timeout: 2000 });
  expect(box).not.toBeNull();
  const point = { x: box!.x + box!.width / 2, y: box!.y + box!.height / 2 };
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send('Input.dispatchTouchEvent', {
      type: 'touchStart',
      touchPoints: [point],
    });
    // eslint-disable-next-line playwright/no-wait-for-timeout -- the hold is the gesture
    await page.waitForTimeout(900);
    await cdp.send('Input.dispatchTouchEvent', {
      type: 'touchEnd',
      touchPoints: [],
    });
  } finally {
    await cdp.detach();
  }
}

/**
 * Press and hold a tag in the sheet until its menu opens, and return the
 * menu's Edit Tag item.
 *
 * The press is retried until the menu shows, since a gesture made while the
 * page hydrates can be lost and pressing again is harmless until the menu
 * opens. A press that turned into a tap would follow the tag's link, so each
 * attempt checks the URL first and the failure says so.
 */
export async function openSheetTagMenu(
  page: Page,
  tagId: string
): Promise<Locator> {
  const link = sheetTagLink(page, tagId);
  await expect(link).toBeVisible();
  const url = page.url();

  const editMenuItem = page
    .getByRole('menu')
    .getByRole('menuitem', { name: 'Edit Tag' });
  await expect(async () => {
    expect(page.url(), 'a press became a tap and followed the link').toBe(url);
    await longPress(page, link);
    await expect(editMenuItem).toBeVisible({ timeout: 2000 });
  }).toPass({ timeout: 15_000 });
  return editMenuItem;
}

/**
 * Press and hold a tag in the sheet, then choose Edit Tag from its menu.
 * Choosing Edit Tag unmounts the menu and is not retried. The dialog is
 * checked to be the pressed tag's, so a press that landed on a neighbouring
 * row fails here rather than editing another tag.
 */
export async function openSheetEditDialog(
  page: Page,
  tagId: string
): Promise<Locator> {
  const tagName = await sheetTagLink(page, tagId).innerText();
  const editMenuItem = await openSheetTagMenu(page, tagId);

  const dialog = page.getByRole('dialog', { name: 'Edit Tag' });
  await editMenuItem.click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel('Name', { exact: true })).toHaveValue(tagName);
  return dialog;
}
