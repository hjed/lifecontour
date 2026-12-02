/**
 * The phone tab bar: one tap to each section, More for the rest, and never in
 * the way of a page's own controls. Desktop keeps the sidebar instead.
 */

import type { Page, Response } from '@playwright/test';
import { test, expect } from './fixtures';
import { TestDataManager } from './data-management';
import { newButton, openNewDialog } from './utils/new-dialog';
import {
  emulateSafeAreaInsets,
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
import { journalSection } from './utils/sidebar-tags';
import {
  journalTagsTrigger,
  openJournalTagsSheet,
  openSheetEditDialog,
  openSheetTagMenu,
  sheetTagLink,
  sheetTagToggle,
} from './utils/journal-tags-sheet';
import { expectTextNotClipped } from './utils/task-row-layout';
import {
  addTaskRow,
  gotoTaskList,
  taskTextButton,
  taskTextEditor,
} from './utils/task-lists';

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
    // A home indicator below and a notch to the left, as on a phone held in
    // landscape.
    await emulateSafeAreaInsets(page, { bottom: 34, left: 47 });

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

test.describe('Tab bar — while typing on a phone', () => {
  test.skip(({ isMobile }) => !isMobile, 'The tab bar is the phone layout');

  test.use({ viewport: { width: 390, height: 844 } });

  test("steps aside for a list's add row and a task's inline edit", async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const list = await dataManager.createTaskList(uniqueName('Typing list '));
    const text = uniqueName('Typing task ');
    await dataManager.createListTask({ taskListId: list.id, text });

    await gotoTaskList(page, list.id);
    await expect(tabBar(page)).toBeVisible();

    await addTaskRow(page).focus();
    await expect(tabBar(page)).toBeHidden();
    await addTaskRow(page).blur();
    await expect(tabBar(page)).toBeVisible();

    // Enter ends the edit by removing the field, with no blur of its own.
    await taskTextButton(page, text).click();
    const editor = taskTextEditor(page);
    await expect(editor).toBeFocused();
    await expect(tabBar(page)).toBeHidden();
    await editor.fill(`${text} renamed`);
    await editor.press('Enter');
    await expect(taskTextButton(page, `${text} renamed`)).toBeVisible();
    await expect(tabBar(page)).toBeVisible();
  });

  test('steps aside for the journal editor until it closes', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const journal = await dataManager.createRelativeJournal({
      title: uniqueName('Typing journal '),
      dayOffset: 0,
    });

    await page.goto(`/journals/${journal.id}`);
    await expect(tabBar(page)).toBeVisible();
    await page.getByTestId('journal-content').click();
    const editor = page.getByRole('textbox', { name: 'Edit content' });
    await editor.click();
    await editor.pressSequentially(' more', { delay: 60 });
    await expect(tabBar(page)).toBeHidden();

    // Escape closes the editor by removing it.
    await page.keyboard.press('Escape');
    await expect(editor).toBeHidden();
    await expect(tabBar(page)).toBeVisible();
  });

  test('stays put while typing in a dialog opened from More', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const name = uniqueName('Moretag');

    await page.goto('/journals');
    await moreTab(page).click();
    const sheet = page.getByRole('dialog', { name: 'Navigation' });
    const journals = sheet.getByRole('button', { name: 'Journals' });
    await journals.click();
    await expect(journals).toHaveAttribute('aria-expanded', 'true');
    await journalSection(page).getByTestId('journal-create-tag-button').click();

    const dialog = page.getByRole('dialog', { name: 'Create Tag' });
    await dialog.getByLabel('Name', { exact: true }).pressSequentially(name);
    // The modal covers the bar; hiding it would strand More's focus return.
    await expect(page.getByTestId('bottom-tab-bar')).toBeVisible();

    const [created] = await Promise.all([
      page.waitForResponse(
        response =>
          response.url().includes('/api/journals/tags') &&
          response.request().method() === 'POST'
      ),
      dialog.getByRole('button', { name: 'Create Tag' }).click(),
    ]);
    expect(created.ok()).toBe(true);
    dataManager.trackJournalTag((await created.json()).data.id as string);
    await expect(dialog).toBeHidden();
  });
});

test.describe('Journal tags sheet — phone', () => {
  test.skip(
    ({ isMobile }) => !isMobile,
    'The Tags control is the phone layout'
  );
  test.use({ viewport: { width: 390, height: 844 } });

  test('opens the journal tag tree and filters the journals by a tag', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const parent = await dataManager.createJournalTag({
      name: uniqueName('SheetParent'),
      exactName: true,
    });
    const child = await dataManager.createJournalTag({
      name: uniqueName('SheetChild'),
      exactName: true,
      parent_id: parent.id,
    });
    const tagged = await dataManager.createRelativeJournal({
      title: uniqueName('Sheet tagged '),
      dayOffset: -1,
    });
    const untagged = await dataManager.createRelativeJournal({
      title: uniqueName('Sheet untagged '),
      dayOffset: -1,
    });
    await dataManager.assignTagsToJournal(tagged.id, [child.id]);

    const sheet = await openJournalTagsSheet(page);
    await expect(sheetTagLink(page, parent.id)).toBeVisible();
    await expect(sheetTagLink(page, child.id)).toBeHidden();

    await sheetTagToggle(page, parent.id).click();
    await sheetTagLink(page, child.id).click();

    await expect(page).toHaveURL(new RegExp(`/journals\\?tag=${child.id}$`));
    await expect(sheet).toBeHidden();
    await expect(journalTagsTrigger(page)).toHaveAttribute(
      'aria-expanded',
      'false'
    );
    await expect(
      page.getByRole('heading', { level: 1, name: `${child.name} Journals` })
    ).toBeVisible();
    await expect(page.getByTestId(`journal-${untagged.id}`)).toHaveCount(0);
    await expect(page.getByTestId(`journal-${tagged.id}`)).toBeVisible();
  });

  test('creates a journal tag under a parent from New tag', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const parent = await dataManager.createJournalTag({
      name: uniqueName('SheetNewParent'),
      exactName: true,
    });
    const name = uniqueName('SheetNew');

    const sheet = await openJournalTagsSheet(page);
    await sheet.getByRole('button', { name: 'New tag' }).click();

    const dialog = page.getByRole('dialog', { name: 'Create Tag' });
    await dialog.getByLabel('Name', { exact: true }).pressSequentially(name);
    await dialog.getByLabel('Parent Tag').click();
    await page.getByRole('option', { name: parent.name }).click();
    const [created] = await Promise.all([
      page.waitForResponse(
        response =>
          response.url().includes('/api/journals/tags') &&
          response.request().method() === 'POST'
      ),
      dialog.getByRole('button', { name: 'Create Tag' }).click(),
    ]);
    expect(created.ok()).toBe(true);
    const createdId = (await created.json()).data.id as string;
    dataManager.trackJournalTag(createdId);
    await expect(dialog).toBeHidden();

    await expect(sheet).toBeVisible();
    await sheetTagToggle(page, parent.id).click();
    await expect(sheetTagLink(page, createdId)).toHaveText(name);
  });

  test('fits the phone, with 44px targets above the safe area', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const parent = await dataManager.createJournalTag({
      name: uniqueName('SheetFitParent'),
      exactName: true,
    });
    await dataManager.createJournalTag({
      name: `${uniqueName('SheetFitChild')}${'x'.repeat(70)}`,
      exactName: true,
      parent_id: parent.id,
    });
    await emulateSafeAreaInsets(page, { bottom: 34, left: 20, right: 47 });

    const sheet = await openJournalTagsSheet(page);
    await expectTouchTarget(journalTagsTrigger(page));
    await expect(sheet).toHaveCSS('padding-bottom', '34px');
    await expect(sheet).toHaveCSS('padding-left', '20px');
    await expect(sheet).toHaveCSS('padding-right', '47px');

    await sheetTagToggle(page, parent.id).click();
    await expectNoHorizontalScroll(page);
    await expectTextNotClipped(sheet);
    await expectTextNotClipped(
      sheet.getByRole('list', { name: 'Journal tags', exact: true })
    );
    for (const target of [
      sheet.getByRole('button', { name: 'Close' }),
      sheetTagToggle(page, parent.id),
      sheetTagLink(page, parent.id),
      sheet.getByRole('button', { name: 'New tag' }),
    ]) {
      await expectTouchTarget(target, { retry: true });
    }
  });
});

test.describe('Journal tags sheet — managing tags by touch', () => {
  test.skip(({ isMobile }) => !isMobile, 'Press and hold is a touch gesture');
  test.use({ viewport: { width: 390, height: 844 } });

  function tagWrite(
    page: Page,
    tagId: string,
    method: 'PATCH' | 'DELETE'
  ): Promise<Response> {
    return page.waitForResponse(
      response =>
        response.url().includes(`/api/journals/tags/${tagId}`) &&
        response.request().method() === method
    );
  }

  test('renames a tag by pressing and holding it', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const tag = await dataManager.createJournalTag({
      name: uniqueName('SheetRename'),
      exactName: true,
    });
    const renamed = uniqueName('SheetRenamed');
    // Tags that sort first push the one being renamed below the sheet's fold.
    await dataManager.createJournalTags(
      Array.from({ length: 14 }, (_, index) => ({
        name: uniqueName(`0 SheetFiller ${index}`),
        exactName: true,
      }))
    );

    const sheet = await openJournalTagsSheet(page);
    await expect(sheetTagLink(page, tag.id)).not.toBeInViewport();
    const dialog = await openSheetEditDialog(page, tag.id);
    await expectNoHorizontalScroll(page);
    await expectTextNotClipped(dialog);
    for (const action of ['Delete Tag', 'Save Changes', 'Merge']) {
      await expectTouchTarget(
        dialog.getByRole('button', { name: action, exact: true }),
        {
          retry: true,
        }
      );
    }

    const name = dialog.getByLabel('Name', { exact: true });
    await name.fill(renamed);
    await expect(name).toHaveValue(renamed);
    const [saved] = await Promise.all([
      tagWrite(page, tag.id, 'PATCH'),
      dialog.getByRole('button', { name: 'Save Changes' }).click(),
    ]);
    expect(saved.ok()).toBe(true);
    await expect(dialog).toBeHidden();

    await expect(sheet).toBeVisible();
    await expect(sheetTagLink(page, tag.id)).toHaveText(renamed);
  });

  test('moves a tag under another by pressing and holding it', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const parent = await dataManager.createJournalTag({
      name: uniqueName('SheetMoveParent'),
      exactName: true,
    });
    const moved = await dataManager.createJournalTag({
      name: uniqueName('SheetMoveMe'),
      exactName: true,
    });

    await openJournalTagsSheet(page);
    await expect(sheetTagToggle(page, parent.id)).toHaveCount(0);
    const dialog = await openSheetEditDialog(page, moved.id);

    await dialog.getByLabel('Parent Tag').click();
    await page.getByRole('option', { name: parent.name }).click();
    const [saved] = await Promise.all([
      tagWrite(page, moved.id, 'PATCH'),
      dialog.getByRole('button', { name: 'Save Changes' }).click(),
    ]);
    expect(saved.ok()).toBe(true);
    await expect(dialog).toBeHidden();

    await expect(sheetTagLink(page, moved.id)).toBeHidden();
    await sheetTagToggle(page, parent.id).click();
    await expect(sheetTagLink(page, moved.id)).toBeVisible();
  });

  test('deletes a tag by pressing and holding it', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    // The tag is deleted by the test itself; cleanup tolerates the 404.
    testCleanup(() => dataManager.cleanup());
    const tag = await dataManager.createJournalTag({
      name: uniqueName('SheetDelete'),
      exactName: true,
    });
    const journal = await dataManager.createRelativeJournal({
      title: uniqueName('Sheet delete subject '),
      dayOffset: -1,
    });
    await dataManager.assignTagsToJournal(journal.id, [tag.id]);
    const journalTag = page
      .getByTestId(`journal-${journal.id}`)
      .getByTestId(`tag-${tag.name}`);

    const sheet = await openJournalTagsSheet(page);
    const editMenuItem = await openSheetTagMenu(page, tag.id);
    await expectTouchTarget(editMenuItem, { retry: true });
    await editMenuItem.click();
    const dialog = page.getByRole('dialog', { name: 'Edit Tag' });
    await dialog.getByRole('button', { name: 'Delete Tag' }).click();
    const confirmation = page.getByRole('alertdialog');
    await expect(confirmation).toContainText('Are you absolutely sure?');
    for (const action of ['Cancel', 'Delete']) {
      await expectTouchTarget(
        confirmation.getByRole('button', { name: action, exact: true }),
        { retry: true }
      );
    }
    const [deleted] = await Promise.all([
      tagWrite(page, tag.id, 'DELETE'),
      confirmation.getByRole('button', { name: 'Delete' }).click(),
    ]);
    expect(deleted.ok()).toBe(true);
    await expect(dialog).toBeHidden();

    await expect(sheet).toBeVisible();
    await expect(sheetTagLink(page, tag.id)).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();
    await expect(page.getByTestId(`journal-${journal.id}`)).toBeVisible();
    await expect(journalTag).toHaveCount(0);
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
    await expect(page.getByTestId('journals-list-ready')).toBeVisible();
    await expect(journalTagsTrigger(page)).toBeHidden();
  });
});
