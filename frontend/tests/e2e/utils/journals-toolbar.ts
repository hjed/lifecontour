import { expect, type Locator, type Page } from '@playwright/test';

/**
 * The /journals search and filters, wherever the current width puts them.
 *
 * From `md` up they are the toolbar's search box and the filters aside. On a
 * phone they live in a bottom sheet opened by the Filters chip, and the sheet
 * is modal: it hides the list from the accessibility tree while open, so a
 * test closes it (`closeJournalFilters`) before asserting on the list.
 *
 * Pass Playwright's `isMobile` fixture; the Mobile Chrome project is the phone.
 */

function filtersSheet(page: Page): Locator {
  return page.getByRole('dialog', { name: 'Filters' });
}

/** Opens the filters (a no-op from `md` up) and returns the filters panel. */
export async function openJournalFilters(
  page: Page,
  isMobile: boolean
): Promise<Locator> {
  if (!isMobile) {
    const aside = page.getByTestId('journal-filters');
    await expect(aside).toBeVisible();
    return aside;
  }
  await page.getByTestId('journal-filters-trigger').click();
  await expect(filtersSheet(page)).toBeVisible();
  return page.getByTestId('journal-filters-sheet');
}

/** Closes the phone filters sheet through its Show button (a no-op from `md` up). */
export async function closeJournalFilters(
  page: Page,
  isMobile: boolean
): Promise<void> {
  if (!isMobile) return;
  await page.getByTestId('journal-filters-show').click();
  await expect(filtersSheet(page)).toBeHidden();
}

/**
 * Runs `act` against the filters panel, then leaves the list showing again.
 * On a phone that opens and closes the sheet around `act`.
 */
export async function withJournalFilters(
  page: Page,
  isMobile: boolean,
  act: (panel: Locator) => Promise<void>
): Promise<void> {
  const panel = await openJournalFilters(page, isMobile);
  await act(panel);
  await closeJournalFilters(page, isMobile);
}

/** Types into the journal search box and leaves the list showing. */
export async function searchJournals(
  page: Page,
  isMobile: boolean,
  text: string
): Promise<void> {
  if (!isMobile) {
    await page.getByTestId('search-input').fill(text);
    return;
  }
  await openJournalFilters(page, isMobile);
  await page.getByTestId('search-input-sheet').fill(text);
  await closeJournalFilters(page, isMobile);
}

/** The journal search box's current value. */
export async function journalSearchValue(
  page: Page,
  isMobile: boolean
): Promise<string> {
  if (!isMobile) return page.getByTestId('search-input').inputValue();
  await openJournalFilters(page, isMobile);
  const value = await page.getByTestId('search-input-sheet').inputValue();
  await closeJournalFilters(page, isMobile);
  return value;
}

/** Clears the search, filters, tag and jumped-to date, leaving the list showing. */
export async function clearJournalFilters(
  page: Page,
  isMobile: boolean
): Promise<void> {
  if (!isMobile) {
    await page.getByTestId('clear-filters').first().click();
    return;
  }
  await openJournalFilters(page, isMobile);
  await page.getByTestId('clear-filters-sheet').click();
  await closeJournalFilters(page, isMobile);
}

/**
 * Whether /journals shows its phone toolbar, which it does below Tailwind's
 * `md` (768px). Decided by the project's viewport, never by the page's data.
 */
export function showsPhoneToolbar(page: Page): boolean {
  const width = page.viewportSize()?.width;
  if (width === undefined) throw new Error('The page has no viewport size');
  return width < 768;
}

const DESKTOP_ACTION_BUTTONS = {
  'Jump to date': (page: Page) => page.getByTestId('jump-date-button'),
  'Export logbook': (page: Page) => page.getByTestId('export-logbook'),
  'Review queue': (page: Page) =>
    page.getByRole('button', { name: /Review Queue/i }),
} as const;

export type JournalAction = keyof typeof DESKTOP_ACTION_BUTTONS;

/**
 * Starts a journals toolbar action: its button from `md` up, or its item in
 * the phone toolbar's More menu. `timeout` bounds each click, for callers that
 * retry a click the settling list can swallow.
 */
export async function openJournalAction(
  page: Page,
  action: JournalAction,
  options: { timeout?: number } = {}
): Promise<void> {
  if (!showsPhoneToolbar(page)) {
    await DESKTOP_ACTION_BUTTONS[action](page).click(options);
    return;
  }
  await openJournalMenu(
    page,
    page.getByTestId('journal-more-actions'),
    options
  );
  await page
    .getByRole('menuitem', { name: new RegExp(`^${action}`) })
    .click(options);
}

/**
 * Opens a phone toolbar menu. A menu left open by a lost item click is modal
 * and blocks the trigger, so Escape dismisses it first.
 */
export async function openJournalMenu(
  page: Page,
  trigger: Locator,
  options: { timeout?: number } = {}
): Promise<void> {
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu')).toHaveCount(0, options);
  await trigger.click(options);
}
