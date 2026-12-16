/**
 * Driving a phone section's Tags sheet: the section's tag tree as a bottom
 * sheet, opened from the Tags control on the section's page. Each helper takes
 * the {@link TagsSheetSection} it drives, so one spec covers every section.
 * The More page's tag rows open the same sheets.
 */

import {
  expect,
  type Locator,
  type Page,
  type Response,
} from '@playwright/test';
import type { TestDataManager } from '../data-management';

/** A tag or a tagged item the tests created. */
export interface CreatedRecord {
  readonly id: string;
  readonly name: string;
}

/** What differs between the sections whose page has a Tags control. */
export interface TagsSheetSection {
  /** Names the section in test titles. */
  readonly label: 'Journal' | 'Contact';
  readonly path: '/journals' | '/contacts';
  readonly triggerTestId: 'journal-tags-trigger' | 'contacts-tags-trigger';
  /** The sheet's title, which also names its tag list. */
  readonly sheetTitle: 'Journal tags' | 'Contact tags';
  readonly testIdPrefix: 'sheet-journal-' | 'sheet-contact-';
  readonly tagsApiPath: '/api/journals/tags' | '/api/tags';
  /** Follows the tag's name in the filtered page's heading. */
  readonly headingSuffix: 'Journals' | 'Contacts';
  /** Resolves once a tap on the page's controls is safe. */
  readonly waitUntilReady: (page: Page) => Promise<void>;
  readonly createTag: (
    dataManager: TestDataManager,
    tag: { readonly name: string; readonly parentId?: string }
  ) => Promise<CreatedRecord>;
  /** Creates an item of the section carrying the given tags. */
  readonly createItem: (
    dataManager: TestDataManager,
    name: string,
    tagIds: readonly string[]
  ) => Promise<CreatedRecord>;
  /** The item as the section's page lists it. */
  readonly itemCard: (page: Page, itemId: string) => Locator;
  /** Asserts the listed item carries the tag. */
  readonly expectItemTagged: (card: Locator, tagName: string) => Promise<void>;
}

export const JOURNAL_TAGS_SECTION: TagsSheetSection = {
  label: 'Journal',
  path: '/journals',
  triggerTestId: 'journal-tags-trigger',
  sheetTitle: 'Journal tags',
  testIdPrefix: 'sheet-journal-',
  tagsApiPath: '/api/journals/tags',
  headingSuffix: 'Journals',
  // The page scrolls itself while its first page lands, and a tap before then
  // can miss.
  waitUntilReady: page =>
    expect(page.getByTestId('journals-list-ready')).toBeVisible(),
  createTag: (dataManager, { name, parentId }) =>
    dataManager.createJournalTag({
      name,
      exactName: true,
      ...(parentId === undefined ? {} : { parent_id: parentId }),
    }),
  createItem: async (dataManager, name, tagIds) => {
    const journal = await dataManager.createRelativeJournal({
      title: name,
      dayOffset: -1,
    });
    await dataManager.assignTagsToJournal(journal.id, [...tagIds]);
    return { id: journal.id, name };
  },
  itemCard: (page, itemId) => page.getByTestId(`journal-${itemId}`),
  // Phone rows keep their tags in the page but show them from md up only.
  expectItemTagged: (card, tagName) =>
    expect(card.getByTestId(`tag-${tagName}`)).toBeAttached(),
};

export const CONTACT_TAGS_SECTION: TagsSheetSection = {
  label: 'Contact',
  path: '/contacts',
  triggerTestId: 'contacts-tags-trigger',
  sheetTitle: 'Contact tags',
  testIdPrefix: 'sheet-contact-',
  tagsApiPath: '/api/tags',
  headingSuffix: 'Contacts',
  // The page renders once the client has signed in, and does not scroll
  // itself.
  waitUntilReady: page =>
    expect(page.getByTestId('contacts-tags-trigger')).toBeVisible(),
  createTag: (dataManager, { name, parentId }) =>
    dataManager.createTag({
      name,
      ...(parentId === undefined ? {} : { parent_id: Number(parentId) }),
    }),
  createItem: async (dataManager, name, tagIds) => {
    const contact = await dataManager.createContact({
      firstName: name,
      lastName: 'TagsSheet',
    });
    await dataManager.assignTagsToContact(contact.id, [...tagIds]);
    return { id: contact.id, name };
  },
  itemCard: (page, itemId) => page.getByTestId(`contact-${itemId}`),
  expectItemTagged: (card, tagName) =>
    expect(card.getByTestId(`tag-${tagName}`)).toBeVisible(),
};

export const TAGS_SHEET_SECTIONS: readonly TagsSheetSection[] = [
  JOURNAL_TAGS_SECTION,
  CONTACT_TAGS_SECTION,
];

/**
 * The section's Tags control. By test id: while the sheet is open Radix hides
 * the rest of the page, the trigger included, from the accessibility tree.
 */
export function tagsTrigger(page: Page, section: TagsSheetSection): Locator {
  return page.getByTestId(section.triggerTestId);
}

/** The open Tags sheet. */
export function tagsSheet(page: Page, section: TagsSheetSection): Locator {
  return page.getByRole('dialog', { name: section.sheetTitle });
}

/** A tag's link in the sheet, located by the tag's id. */
export function sheetTagLink(
  page: Page,
  section: TagsSheetSection,
  tagId: string
): Locator {
  return tagsSheet(page, section).getByTestId(
    `nav-link-${section.testIdPrefix}tag-${tagId}`
  );
}

/** A branch's expand/collapse toggle in the sheet. */
export function sheetTagToggle(
  page: Page,
  section: TagsSheetSection,
  tagId: string
): Locator {
  return tagsSheet(page, section).getByTestId(
    `${section.testIdPrefix}tag-toggle-${tagId}`
  );
}

/** A write to one tag: an edit, a delete, or a merge into another tag. */
export type TagWriteKind = 'PATCH' | 'DELETE' | 'MERGE';

const TAG_WRITE_REQUESTS: Readonly<
  Record<TagWriteKind, { readonly method: string; readonly suffix: string }>
> = {
  PATCH: { method: 'PATCH', suffix: '' },
  DELETE: { method: 'DELETE', suffix: '' },
  MERGE: { method: 'POST', suffix: '/merge' },
};

/** Waits for the response to one write of one tag, matched on its exact path. */
export function tagWrite(
  page: Page,
  section: TagsSheetSection,
  tagId: string,
  kind: TagWriteKind
): Promise<Response> {
  const { method, suffix } = TAG_WRITE_REQUESTS[kind];
  const path = `${section.tagsApiPath}/${tagId}${suffix}`;
  return page.waitForResponse(
    response =>
      new URL(response.url()).pathname === path &&
      response.request().method() === method
  );
}

/**
 * Open the section's page, filtered by `filterTagId` when given, and its Tags
 * sheet.
 *
 * The sheet's state is read from the trigger's `aria-expanded`, which Radix
 * flips at once, not from the sheet's visibility. It returns once the
 * slide-in has finished, so a touch aimed at a row lands where the row stays.
 */
export async function openTagsSheet(
  page: Page,
  section: TagsSheetSection,
  filterTagId?: string
): Promise<Locator> {
  await page.goto(
    filterTagId === undefined
      ? section.path
      : `${section.path}?tag=${filterTagId}`
  );
  await section.waitUntilReady(page);
  return openSheetFrom(page, section, tagsTrigger(page, section));
}

/**
 * The section's row on the More page, which opens the same sheet. By its
 * text, as the open sheet hides the page from the accessibility tree.
 */
export function moreTagsRow(page: Page, section: TagsSheetSection): Locator {
  return page
    .locator('main button')
    .filter({ hasText: new RegExp(`^${section.sheetTitle}$`) });
}

/** Open the More page and, from the section's row, its Tags sheet. */
export async function openTagsSheetFromMore(
  page: Page,
  section: TagsSheetSection
): Promise<Locator> {
  await page.goto('/more');
  return openSheetFrom(page, section, moreTagsRow(page, section));
}

async function openSheetFrom(
  page: Page,
  section: TagsSheetSection,
  trigger: Locator
): Promise<Locator> {
  await trigger.click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');

  const sheet = tagsSheet(page, section);
  await expect(sheet).toBeVisible();
  await sheet.evaluate(element =>
    Promise.all(element.getAnimations().map(animation => animation.finished))
  );
  return sheet;
}

/**
 * Create a tag from the open sheet's New tag: type its name, let
 * `fillOtherFields` set anything else on the dialog, and submit. Returns the
 * created tag's id once the dialog has closed.
 */
export async function createTagFromSheet(
  page: Page,
  section: TagsSheetSection,
  name: string,
  fillOtherFields: (dialog: Locator) => Promise<void> = async () => {}
): Promise<string> {
  await tagsSheet(page, section)
    .getByRole('button', { name: 'New tag' })
    .click();

  const dialog = page.getByRole('dialog', { name: 'Create Tag' });
  await dialog.getByLabel('Name', { exact: true }).pressSequentially(name);
  await fillOtherFields(dialog);
  const [created] = await Promise.all([
    page.waitForResponse(
      response =>
        new URL(response.url()).pathname === section.tagsApiPath &&
        response.request().method() === 'POST'
    ),
    dialog.getByRole('button', { name: 'Create Tag' }).click(),
  ]);
  expect(created.ok()).toBe(true);
  await expect(dialog).toBeHidden();
  return String((await created.json()).data.id);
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
  section: TagsSheetSection,
  tagId: string
): Promise<Locator> {
  const link = sheetTagLink(page, section, tagId);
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
  section: TagsSheetSection,
  tagId: string
): Promise<Locator> {
  const tagName = await sheetTagLink(page, section, tagId).innerText();
  const editMenuItem = await openSheetTagMenu(page, section, tagId);

  const dialog = page.getByRole('dialog', { name: 'Edit Tag' });
  await editMenuItem.click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel('Name', { exact: true })).toHaveValue(tagName);
  return dialog;
}
