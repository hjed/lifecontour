/**
 * The phone tab bar: one tap to each section and to the More page for the
 * rest, and never in the way of a page's own controls. Desktop keeps the sidebar instead.
 */

import { test, expect } from './fixtures';
import { TestDataManager } from './data-management';
import { newButton, openNewDialog } from './utils/new-dialog';
import {
  emulateSafeAreaInsets,
  expectNoHorizontalScroll,
  expectTouchTarget,
} from './utils/phone-layout';
import {
  expectClearOfTabBarAtPageEnd,
  expectCurrentSection,
  moreTab,
  sectionTab,
  tabBar,
  type SectionTabName,
} from './utils/tab-bar';
import {
  CONTACT_TAGS_SECTION,
  createTagFromSheet,
  JOURNAL_TAGS_SECTION,
  TAGS_SHEET_SECTIONS,
  openSheetEditDialog,
  openSheetTagMenu,
  openTagsSheet,
  openTagsSheetFromMore,
  sheetTagLink,
  sheetTagToggle,
  tagWrite,
  tagsTrigger,
} from './utils/tags-sheet';
import { selectRadixOption } from './utils/radix-select';
import { expectTextNotClipped } from './utils/task-row-layout';
import {
  addTaskRow,
  gotoTaskList,
  listLinkCard,
  openTasksRegion,
  taskTextButton,
  taskTextEditor,
  waitForCardsReady,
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

    // The tab bar replaced the header's navigation menu.
    await expect(
      page.getByRole('button', { name: 'Open navigation menu' })
    ).toHaveCount(0);
  });

  test('reaches More in one tap, and a destination on it in two', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/journals');
    await expectCurrentSection(page, 'Journals');

    await moreTab(page).click();
    await expect(page).toHaveURL(/\/more$/);
    await expectCurrentSection(page, 'More');
    await expect(moreTab(page)).toHaveAttribute('aria-current', 'page');

    await page
      .getByRole('main')
      .getByRole('link', { name: 'Integrations' })
      .click();
    await expect(page).toHaveURL(/\/integrations$/);
    await expectCurrentSection(page, 'More');
  });

  test('reaches a task list in two taps from another section', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const list = await dataManager.createTaskList(uniqueName('Packing '), {
      icon: 'tent',
    });

    await page.goto('/journals');
    await expectCurrentSection(page, 'Journals');

    await sectionTab(page, 'Tasks').click();
    await expect(page).toHaveURL(/\/tasks$/);
    const row = listLinkCard(page, list.id);
    await waitForCardsReady(page, row);
    await expectNoHorizontalScroll(page);
    await expectTouchTarget(row);

    await row.click();
    await expect(page).toHaveURL(new RegExp(`/tasks/${list.id}$`));
    await expect(openTasksRegion(page)).toBeVisible();
    await expectCurrentSection(page, 'Tasks');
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

    // The New sheet reaches the screen's edges and scrolls clear of the
    // insets; the Tags sheets are checked with their own phone fit.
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
});

test.describe('Tags sheet — New tag', () => {
  test.skip(
    ({ isMobile }) => !isMobile,
    'The Tags control is the phone layout'
  );
  test.use({ viewport: { width: 390, height: 844 } });

  test('creates a journal tag under a parent from New tag', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const section = JOURNAL_TAGS_SECTION;
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const parent = await section.createTag(dataManager, {
      name: uniqueName('SheetNewParent'),
    });
    const name = uniqueName('SheetNew');

    const sheet = await openTagsSheet(page, section);
    const createdId = await createTagFromSheet(
      page,
      section,
      name,
      async dialog => {
        await dialog.getByLabel('Parent Tag').click();
        await page.getByRole('option', { name: parent.name }).click();
      }
    );
    dataManager.trackJournalTag(createdId);

    await expect(sheet).toBeVisible();
    await sheetTagToggle(page, section, parent.id).click();
    await expect(sheetTagLink(page, section, createdId)).toHaveText(name);
  });

  test('creates a contact tag from New tag', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const section = CONTACT_TAGS_SECTION;
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const name = uniqueName('SheetNewContact');

    const sheet = await openTagsSheet(page, section);
    const createdId = await createTagFromSheet(page, section, name);
    dataManager.trackTag(createdId);

    await expect(sheet).toBeVisible();
    await expect(sheetTagLink(page, section, createdId)).toHaveText(name);
  });
});

for (const section of TAGS_SHEET_SECTIONS) {
  test.describe(`${section.label} tags sheet — phone`, () => {
    test.skip(
      ({ isMobile }) => !isMobile,
      'The Tags control is the phone layout'
    );
    test.use({ viewport: { width: 390, height: 844 } });

    test('opens the tag tree and filters the page by a tag', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      testCleanup(() => dataManager.cleanup());
      const parent = await section.createTag(dataManager, {
        name: uniqueName('SheetParent'),
      });
      const child = await section.createTag(dataManager, {
        name: uniqueName('SheetChild'),
        parentId: parent.id,
      });
      const tagged = await section.createItem(
        dataManager,
        uniqueName('Sheet tagged '),
        [child.id]
      );
      const untagged = await section.createItem(
        dataManager,
        uniqueName('Sheet untagged '),
        []
      );

      const sheet = await openTagsSheet(page, section);
      await expect(sheetTagLink(page, section, parent.id)).toBeVisible();
      await expect(sheetTagLink(page, section, child.id)).toBeHidden();

      await sheetTagToggle(page, section, parent.id).click();
      await sheetTagLink(page, section, child.id).click();

      await expect(page).toHaveURL(
        new RegExp(`${section.path}\\?tag=${child.id}$`)
      );
      await expect(sheet).toBeHidden();
      await expect(tagsTrigger(page, section)).toHaveAttribute(
        'aria-expanded',
        'false'
      );
      await expect(
        page.getByRole('heading', {
          level: 1,
          name: `${child.name} ${section.headingSuffix}`,
        })
      ).toBeVisible();
      await expect(section.itemCard(page, untagged.id)).toHaveCount(0);
      await expect(section.itemCard(page, tagged.id)).toBeVisible();
    });

    test('fits the phone, with 44px targets above the safe area', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      testCleanup(() => dataManager.cleanup());
      const parent = await section.createTag(dataManager, {
        name: uniqueName('SheetFitParent'),
      });
      await section.createTag(dataManager, {
        name: `${uniqueName('SheetFitChild')}${'x'.repeat(25)}`,
        parentId: parent.id,
      });
      await emulateSafeAreaInsets(page, { bottom: 34, left: 20, right: 47 });

      const sheet = await openTagsSheet(page, section);
      await expectTouchTarget(tagsTrigger(page, section));
      await expect(sheet).toHaveCSS('padding-bottom', '34px');
      await expect(sheet).toHaveCSS('padding-left', '20px');
      await expect(sheet).toHaveCSS('padding-right', '47px');

      await sheetTagToggle(page, section, parent.id).click();
      await expectNoHorizontalScroll(page);
      await expectTextNotClipped(sheet);
      await expectTextNotClipped(
        sheet.getByRole('list', { name: section.sheetTitle, exact: true })
      );
      for (const target of [
        sheet.getByRole('button', { name: 'Close' }),
        sheetTagToggle(page, section, parent.id),
        sheetTagLink(page, section, parent.id),
        sheet.getByRole('button', { name: 'New tag' }),
      ]) {
        await expectTouchTarget(target, { retry: true });
      }
    });
  });

  /**
   * The phone half of tag management; the desktop half is
   * sidebar-tag-management.spec.ts. Keep the two in step (see "Tag management
   * E2E has two homes" in docs/architecture/testing-strategy.md).
   */
  test.describe(`${section.label} tags sheet — managing tags by touch`, () => {
    test.skip(({ isMobile }) => !isMobile, 'Press and hold is a touch gesture');
    test.use({ viewport: { width: 390, height: 844 } });

    test('renames a tag by pressing and holding it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      testCleanup(() => dataManager.cleanup());
      const tag = await section.createTag(dataManager, {
        name: uniqueName('SheetRename'),
      });
      const renamed = uniqueName('SheetRenamed');
      // Tags that sort first push the one being renamed below the sheet's fold.
      for (let index = 0; index < 14; index++) {
        await section.createTag(dataManager, {
          name: uniqueName(`0-SheetFiller-${index}-`),
        });
      }

      const sheet = await openTagsSheet(page, section);
      await expect(sheetTagLink(page, section, tag.id)).not.toBeInViewport();
      const dialog = await openSheetEditDialog(page, section, tag.id);
      await expectNoHorizontalScroll(page);
      await expectTextNotClipped(dialog);
      for (const action of ['Delete Tag', 'Save Changes', 'Merge']) {
        await expectTouchTarget(
          dialog.getByRole('button', { name: action, exact: true }),
          { retry: true }
        );
      }

      const name = dialog.getByLabel('Name', { exact: true });
      await name.fill(renamed);
      await expect(name).toHaveValue(renamed);
      const [saved] = await Promise.all([
        tagWrite(page, section, tag.id, 'PATCH'),
        dialog.getByRole('button', { name: 'Save Changes' }).click(),
      ]);
      expect(saved.ok()).toBe(true);
      await expect(dialog).toBeHidden();

      await expect(sheet).toBeVisible();
      await expect(sheetTagLink(page, section, tag.id)).toHaveText(renamed);
    });

    test('moves a tag under another by pressing and holding it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      testCleanup(() => dataManager.cleanup());
      const parent = await section.createTag(dataManager, {
        name: uniqueName('SheetMoveParent'),
      });
      const moved = await section.createTag(dataManager, {
        name: uniqueName('SheetMoveMe'),
      });

      await openTagsSheet(page, section);
      await expect(sheetTagToggle(page, section, parent.id)).toHaveCount(0);
      const dialog = await openSheetEditDialog(page, section, moved.id);

      await dialog.getByLabel('Parent Tag').click();
      await page.getByRole('option', { name: parent.name }).click();
      const [saved] = await Promise.all([
        tagWrite(page, section, moved.id, 'PATCH'),
        dialog.getByRole('button', { name: 'Save Changes' }).click(),
      ]);
      expect(saved.ok()).toBe(true);
      await expect(dialog).toBeHidden();

      await expect(sheetTagLink(page, section, moved.id)).toBeHidden();
      await sheetTagToggle(page, section, parent.id).click();
      await expect(sheetTagLink(page, section, moved.id)).toBeVisible();
    });

    test('deletes a tag by pressing and holding it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      // The tag is deleted by the test itself; cleanup tolerates the 404.
      testCleanup(() => dataManager.cleanup());
      const tag = await section.createTag(dataManager, {
        name: uniqueName('SheetDelete'),
      });
      const kept = await section.createTag(dataManager, {
        name: uniqueName('SheetKept'),
      });
      const item = await section.createItem(
        dataManager,
        uniqueName('Sheet delete subject '),
        [tag.id, kept.id]
      );
      const card = section.itemCard(page, item.id);

      // Filtered by the kept tag, so the item is on the page however many
      // the section holds.
      const sheet = await openTagsSheet(page, section, kept.id);
      await expect(card.getByTestId(`tag-${tag.name}`)).toBeVisible();
      const editMenuItem = await openSheetTagMenu(page, section, tag.id);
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
        tagWrite(page, section, tag.id, 'DELETE'),
        confirmation.getByRole('button', { name: 'Delete' }).click(),
      ]);
      expect(deleted.ok()).toBe(true);
      await expect(dialog).toBeHidden();

      await expect(sheet).toBeVisible();
      await expect(sheetTagLink(page, section, tag.id)).toHaveCount(0);
      await page.keyboard.press('Escape');
      await expect(sheet).toBeHidden();
      await expect(card).toBeVisible();
      await expect(card.getByTestId(`tag-${tag.name}`)).toHaveCount(0);
      await expect(card.getByTestId(`tag-${kept.name}`)).toBeVisible();
    });

    test('merges a tag into another by pressing and holding it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      // The merge consumes the source tag; cleanup tolerates the 404.
      testCleanup(() => dataManager.cleanup());
      const source = await section.createTag(dataManager, {
        name: uniqueName('SheetMergeSource'),
      });
      const target = await section.createTag(dataManager, {
        name: uniqueName('SheetMergeTarget'),
      });
      const kept = await section.createTag(dataManager, {
        name: uniqueName('SheetMergeKept'),
      });
      const item = await section.createItem(
        dataManager,
        uniqueName('Sheet merge subject '),
        [source.id, kept.id]
      );
      const card = section.itemCard(page, item.id);

      // Filtered by the kept tag, so the item stays on the page once the
      // source is merged away.
      const sheet = await openTagsSheet(page, section, kept.id);
      await expect(card.getByTestId(`tag-${source.name}`)).toBeVisible();
      const dialog = await openSheetEditDialog(page, section, source.id);
      await selectRadixOption(
        page,
        dialog.getByLabel('Merge into'),
        target.name
      );
      const merge = dialog.getByRole('button', { name: 'Merge', exact: true });
      await expectTouchTarget(merge, { retry: true });
      await merge.click();

      const confirmation = page.getByRole('alertdialog');
      await expect(confirmation).toContainText(source.name);
      const confirm = confirmation.getByRole('button', {
        name: 'Confirm Merge',
      });
      await expectTouchTarget(confirm, { retry: true });
      const [merged] = await Promise.all([
        tagWrite(page, section, source.id, 'MERGE'),
        confirm.click(),
      ]);
      expect(merged.ok()).toBe(true);
      await expect(dialog).toBeHidden();

      await expect(sheet).toBeVisible();
      await expect(sheetTagLink(page, section, source.id)).toHaveCount(0);
      await expect(sheetTagLink(page, section, target.id)).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(sheet).toBeHidden();
      await expect(card.getByTestId(`tag-${source.name}`)).toHaveCount(0);
      await expect(card.getByTestId(`tag-${target.name}`)).toBeVisible();
    });
  });
}

test.describe('More page', () => {
  test.use({ colorScheme: 'light' });

  test('reaches each destination from its row', async ({
    authenticatedPage: page,
  }) => {
    const destinations: ReadonlyArray<[RegExp | string, RegExp]> = [
      [/Account and settings/, /\/settings$/],
      ['Outdoor logbook', /\/journals\/outdoor-logbook$/],
      ['Favourites', /\/contacts\/favourites$/],
      ['Integrations', /\/integrations$/],
    ];
    for (const [name, url] of destinations) {
      await page.goto('/more');
      await page.getByRole('main').getByRole('link', { name }).click();
      await expect(page).toHaveURL(url);
    }
  });

  test('switches to the dark theme and keeps it after a reload', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/more');
    const darkTheme = page.getByRole('switch', { name: 'Dark theme' });
    await expect(darkTheme).not.toBeChecked();

    await darkTheme.click();
    await expect(darkTheme).toBeChecked();
    await expect(page.locator('html')).toHaveClass(/\bdark\b/);

    await page.reload();
    await expect(page.locator('html')).toHaveClass(/\bdark\b/);
    await expect(darkTheme).toBeChecked();

    await darkTheme.click();
    await expect(page.locator('html')).not.toHaveClass(/\bdark\b/);
  });
});

test.describe('More page — phone', () => {
  test.skip(({ isMobile }) => !isMobile, 'More is the phone layout');
  test.use({ viewport: { width: 390, height: 844 } });

  test('fits the phone, with 44px rows clear of the tab bar', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/more');
    const main = page.getByRole('main');
    await expect(
      main.getByRole('switch', { name: 'Dark theme' })
    ).toBeVisible();
    await expectNoHorizontalScroll(page);

    const rows = main.getByRole('region').getByRole('listitem');
    await expect(rows).toHaveCount(5);
    for (const row of await rows.all()) {
      await expectTouchTarget(row.locator('a, button'));
    }
    await expectTouchTarget(
      main.getByRole('link', { name: /Account and settings/ })
    );
    await expectClearOfTabBarAtPageEnd(
      page,
      main.getByRole('switch', { name: 'Dark theme' })
    );
  });

  for (const section of TAGS_SHEET_SECTIONS) {
    test(`filters ${section.headingSuffix} by a tag from ${section.sheetTitle}`, async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const dataManager = new TestDataManager(page);
      testCleanup(() => dataManager.cleanup());
      const tag = await section.createTag(dataManager, {
        name: uniqueName('MoreTag'),
      });

      const sheet = await openTagsSheetFromMore(page, section);
      await sheetTagLink(page, section, tag.id).click();

      await expect(page).toHaveURL(
        new RegExp(`${section.path}\\?tag=${tag.id}$`)
      );
      await expect(sheet).toBeHidden();
      await expect(
        page.getByRole('heading', {
          level: 1,
          name: `${tag.name} ${section.headingSuffix}`,
        })
      ).toBeVisible();
    });
  }

  test('stays put while typing in a tag dialog opened from More', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const section = JOURNAL_TAGS_SECTION;
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());

    await openTagsSheetFromMore(page, section);
    const createdId = await createTagFromSheet(
      page,
      section,
      uniqueName('MoreNew'),
      async () => {
        // The modal covers the bar; hiding it would strand the row's focus
        // return.
        await expect(page.getByTestId('bottom-tab-bar')).toBeVisible();
      }
    );
    dataManager.trackJournalTag(createdId);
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
    await expect(tagsTrigger(page, JOURNAL_TAGS_SECTION)).toBeHidden();

    await page.goto('/contacts');
    await expect(page.getByTestId('search-input')).toBeVisible();
    await expect(tagsTrigger(page, CONTACT_TAGS_SECTION)).toBeHidden();
  });
});
