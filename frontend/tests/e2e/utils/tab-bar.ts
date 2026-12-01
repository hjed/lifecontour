import { expect, type Locator, type Page } from '@playwright/test';

/** The phone tab bar along the bottom edge. */
export function tabBar(page: Page): Locator {
  return page.getByRole('navigation', { name: 'Main sections' });
}

export type SectionTabName = 'Home' | 'Journals' | 'Tasks' | 'Contacts';

export function sectionTab(page: Page, name: SectionTabName): Locator {
  return tabBar(page).getByRole('link', { name, exact: true });
}

export function moreTab(page: Page): Locator {
  return tabBar(page).getByRole('button', { name: 'More', exact: true });
}

/**
 * The sections the bar marks as the current one: `aria-current="page"` on a
 * section's root, `"true"` on a page inside it.
 */
export function currentTabs(page: Page): Locator {
  return tabBar(page).locator('[aria-current]');
}

/** Assert `name` is the one section the bar marks as current. */
export async function expectCurrentSection(
  page: Page,
  name: SectionTabName
): Promise<void> {
  await expect(currentTabs(page)).toHaveCount(1);
  await expect(sectionTab(page, name)).toHaveAttribute(
    'aria-current',
    /^(page|true)$/
  );
}

/**
 * Assert that, scrolled to the very end of the page, `target` ends above the
 * tab bar. Retried, because sections that load late (history, tasks) push
 * the end of the page down after the first scroll.
 */
export async function expectClearOfTabBarAtPageEnd(
  page: Page,
  target: Locator
): Promise<void> {
  await expect(async () => {
    await page.evaluate(() => {
      const root = document.scrollingElement ?? document.documentElement;
      root.scrollTop = root.scrollHeight;
    });
    const [targetBox, barBox] = await Promise.all([
      target.boundingBox({ timeout: 1_000 }),
      tabBar(page).boundingBox({ timeout: 1_000 }),
    ]);
    expect(targetBox).not.toBeNull();
    expect(barBox).not.toBeNull();
    expect(targetBox!.y + targetBox!.height).toBeLessThanOrEqual(barBox!.y);
  }).toPass({ timeout: 10_000 });
}
