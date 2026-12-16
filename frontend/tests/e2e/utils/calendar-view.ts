import { expect, type Page } from '@playwright/test';
import { openJournalMenu, showsPhoneToolbar } from './journals-toolbar';

export type CalendarViewName = 'Month' | 'Week' | 'Day' | 'Agenda';

/**
 * Switch the /journals view mode and wait until that view has rendered.
 *
 * A single click on the view radio can be swallowed while the journals page
 * settles after `journals-list-ready`: Playwright reports the click done, no
 * handler runs, and List view stays checked (seen on Firefox in CI). The click
 * is level-triggered on the radio's own `aria-checked`, so it is retried only
 * while the view is not yet selected and a landed click is never repeated.
 * Selecting a view is idempotent, so a retry cannot toggle it back.
 */
export async function selectCalendarView(
  page: Page,
  view: CalendarViewName
): Promise<void> {
  if (showsPhoneToolbar(page)) {
    await selectFromViewMenu(page, view);
  } else {
    await selectFromViewToggle(page, view);
  }
  await expect(
    page.getByTestId(`calendar-${view.toLowerCase()}-view`)
  ).toBeVisible();
}

/**
 * Phones pick the view from a menu, with the same level-triggered retry. A
 * lost item click leaves the modal menu open, blocking clicks on the page, so
 * `openJournalMenu` dismisses any open menu before each attempt.
 */
async function selectFromViewMenu(
  page: Page,
  view: CalendarViewName
): Promise<void> {
  const trigger = page.getByTestId('journal-view-menu');
  const selected = `View: ${view}`;

  await expect(async () => {
    if ((await trigger.getAttribute('aria-label')) !== selected) {
      await openJournalMenu(page, trigger, { timeout: 2000 });
      await page
        .getByRole('menuitemradio', { name: view })
        .click({ timeout: 2000 });
    }
    await expect(trigger).toHaveAttribute('aria-label', selected, {
      timeout: 2000,
    });
  }).toPass({ timeout: 15000 });
  // The menu hands focus back to its trigger as it finishes closing, which
  // would take it from anything the test focuses before then.
  await expect(page.getByRole('menu')).toHaveCount(0);
}

async function selectFromViewToggle(
  page: Page,
  view: CalendarViewName
): Promise<void> {
  const radio = page
    .getByRole('radiogroup', { name: 'View mode' })
    .getByRole('radio', { name: `${view} view` });

  await expect(async () => {
    if ((await radio.getAttribute('aria-checked')) !== 'true') {
      await radio.click({ timeout: 2000 });
    }
    await expect(radio).toHaveAttribute('aria-checked', 'true', {
      timeout: 2000,
    });
  }).toPass({ timeout: 15000 });
}

/**
 * Open /journals, wait for the list to settle, then switch to `view`.
 *
 * `journals-list-ready` is the only safe gate before clicking on this page:
 * earlier landmarks resolve while the list is still scrolling itself to today.
 */
export async function openJournalsInView(
  page: Page,
  view: CalendarViewName
): Promise<void> {
  await page.goto('/journals');
  await expect(page.getByTestId('journals-list-ready')).toBeVisible();
  await selectCalendarView(page, view);
}
