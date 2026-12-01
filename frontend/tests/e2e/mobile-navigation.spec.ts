/**
 * The phone tab bar: one tap to each section, More for the rest, and never in
 * the way of a page's own controls. Desktop keeps the sidebar instead.
 */

import { test, expect } from './fixtures';
import { TestDataManager } from './data-management';
import { newButton, openNewDialog } from './utils/new-dialog';
import {
  expectNoHorizontalScroll,
  expectTouchTarget,
} from './utils/phone-layout';
import {
  currentTabs,
  expectClearOfTabBarAtPageEnd,
  expectCurrentSection,
  moreTab,
  sectionTab,
  tabBar,
  type SectionTabName,
} from './utils/tab-bar';
import { addTaskRow, gotoTaskList } from './utils/task-lists';

function uniqueName(prefix: string): string {
  return `${prefix}${crypto.randomUUID().slice(0, 8)}`;
}

test.describe('Tab bar — phone', () => {
  test.skip(({ isMobile }) => !isMobile, 'The tab bar is the phone layout');
  test.use({ viewport: { width: 390, height: 844 } });

  test('moves between the four sections in one tap each', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const journal = await dataManager.createRelativeJournal({
      title: uniqueName('Tabbar journal '),
      dayOffset: 0,
    });

    await page.goto(`/journals/${journal.id}`);
    await expectCurrentSection(page, 'Journals');

    const route: ReadonlyArray<[SectionTabName, RegExp]> = [
      ['Contacts', /\/contacts$/],
      ['Tasks', /\/tasks$/],
      ['Journals', /\/journals$/],
      ['Home', /\/$/],
    ];
    for (const [name, url] of route) {
      await sectionTab(page, name).click();
      await expect(page).toHaveURL(url);
      await expectCurrentSection(page, name);
    }
  });

  test('fits the phone, with 44px tabs and search and New one tap away', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/contacts');
    await expect(tabBar(page)).toBeVisible();
    await expectNoHorizontalScroll(page);

    for (const name of ['Home', 'Journals', 'Tasks', 'Contacts'] as const) {
      await expectTouchTarget(sectionTab(page, name));
    }
    await expectTouchTarget(moreTab(page));

    const box = await tabBar(page).boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.y + box!.height)).toBe(844);
    expect(Math.round(box!.width)).toBe(390);

    await newButton(page).click();
    const newDialog = page.getByRole('dialog', { name: 'New' });
    await expect(newDialog).toBeVisible();
    await newDialog.getByRole('button', { name: 'Close' }).click();
    await expect(newDialog).toBeHidden();

    const search = page.getByRole('combobox', { name: /global search/i });
    await search.click();
    await expect(search).toBeFocused();
  });

  test('opens the navigation sheet from More', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/journals');
    await expect(currentTabs(page)).toHaveCount(1);
    await moreTab(page).click();

    const sheet = page.getByRole('dialog', { name: 'Navigation' });
    await expect(sheet).toBeVisible();

    await sheet.getByRole('link', { name: 'Favourites' }).click();
    await expect(page).toHaveURL(/\/contacts\/favourites$/);
    await expect(sheet).toBeHidden();
    await expectCurrentSection(page, 'Contacts');
  });

  test('pads for the device safe areas', async ({
    authenticatedPage: page,
  }) => {
    // Chromium's own inset emulation: a home indicator below and a notch to
    // the left, as on a phone held in landscape.
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Emulation.setSafeAreaInsetsOverride', {
      insets: { bottom: 34, left: 47 },
    });

    await page.goto('/contacts');
    await expect(tabBar(page)).toBeVisible();

    await expect(tabBar(page)).toHaveCSS('padding-bottom', '34px');
    await expect(tabBar(page)).toHaveCSS('padding-left', '47px');
    const box = await tabBar(page).boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.y + box!.height)).toBe(844);
    await expectClearOfTabBarAtPageEnd(page, page.getByRole('main'));

    // The sheets that reach the screen's edges scroll clear of the insets.
    await moreTab(page).click();
    const sheet = page.getByRole('dialog', { name: 'Navigation' });
    await expect(sheet).toHaveCSS('padding-bottom', '34px');
    await expect(sheet).toHaveCSS('padding-left', '47px');
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();

    const newSheet = await openNewDialog(page);
    await expect(newSheet).toHaveCSS('padding-bottom', '34px');
    await expect(newSheet).toHaveCSS('padding-left', '47px');
  });

  test("keeps clear of a long list's add row", async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const list = await dataManager.createTaskList(uniqueName('Tabbar list '));
    for (let index = 1; index <= 15; index++) {
      await dataManager.createListTask({
        taskListId: list.id,
        text: `Tabbar task ${index}`,
      });
    }

    await gotoTaskList(page, list.id);
    await expect(tabBar(page)).toBeVisible();
    await expectClearOfTabBarAtPageEnd(page, addTaskRow(page));
  });

  test("keeps clear of the end of a journal's page", async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const journal = await dataManager.createRelativeJournal({
      title: uniqueName('Tabbar end '),
      dayOffset: 0,
    });

    await page.goto(`/journals/${journal.id}`);
    await expect(page.getByTestId('journal-content')).toBeVisible();
    await expect(tabBar(page)).toBeVisible();
    await expectClearOfTabBarAtPageEnd(page, page.getByRole('main'));
  });
});

test.describe('Tab bar — desktop', () => {
  test.skip(({ isMobile }) => isMobile, 'The desktop layout has no tab bar');

  test('is absent, and the sidebar is there instead', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/journals');
    await expect(page.getByTestId('sidebar')).toBeVisible();
    await expect(tabBar(page)).toBeHidden();
  });
});
