import type { Locator, Page } from '@playwright/test';

import { test, expect } from './fixtures';
import { TestDataManager } from './data-management';
import type { TestJournal } from './fixtures';
import {
  chooseCreatingJournal,
  createContactFromDialog,
  createJournalFromDialog,
  creatingJournalField,
  listTaskForm,
  listTaskListField,
  newButton,
  newTypeButton,
  openNewDialog,
  selectNewType,
  selectTaskDestination,
  submitListTaskFromDialog,
  submitTaskFromDialog,
  taskDestinationButton,
  taskPanel,
} from './utils/new-dialog';
import { selectRadixOption } from './utils/radix-select';
import { gotoTaskList, openTasksRegion } from './utils/task-lists';
import { chooseDueJournal } from './utils/retarget-dialog';
import {
  expectNoHorizontalScroll,
  expectTextNotCutOff,
  expectTouchTarget,
  expectWithinScreenWidth,
} from './utils/phone-layout';

/** The opened contact's first name, shown as its inline-edit control. */
function contactFirstName(page: Page) {
  return page
    .getByRole('region', { name: 'Contact Detail' })
    .getByRole('button', { name: 'First name' });
}

/** The opened journal's title, shown as its inline-edit field. */
function journalTitle(page: Page) {
  return page.getByTestId('journal-title-field');
}

function uniqueName(prefix: string): string {
  return `${prefix}${crypto.randomUUID().slice(0, 8)}`;
}

/**
 * Open a journal and wait for its tasks card: it renders nothing while the
 * listing is in flight, so its presence means the journal's tasks have loaded.
 */
async function openJournal(page: Page, journal: TestJournal): Promise<Locator> {
  await page.goto(`/journals/${journal.id}`);
  const section = page.getByTestId('journal-tasks-section');
  await expect(section).toBeVisible();
  return section;
}

/** The text of the tasks a journal shows as created in it. */
function createdHere(page: Page): Locator {
  return page
    .getByTestId('journal-tasks-group-created')
    .getByTestId('journal-task-text');
}

/** A day `days` ahead, as a date input takes it. The E2E user's zone is UTC. */
function isoDayAhead(days: number): string {
  return new Date(Date.now() + days * 24 * 60 * 60 * 1000)
    .toISOString()
    .slice(0, 10);
}

/** The row of one task on the list page being shown. */
function listTaskRow(page: Page, taskId: string): Locator {
  return openTasksRegion(page).getByTestId(`task-row-${taskId}`);
}

/** Two journals for a task: today's, where it arises, and a future one. */
async function taskJournals(dataManager: TestDataManager) {
  const creating = await dataManager.createRelativeJournal({
    title: uniqueName('Newdialog arose '),
    dayOffset: 0,
  });
  const due = await dataManager.createFutureJournal({
    title: uniqueName('Newdialog due '),
    daysAhead: 2,
  });
  return { creating, due };
}

test.describe('New dialog — desktop', () => {
  test('offers New in the top bar on authenticated pages', async ({
    authenticatedPage: page,
    isMobile,
  }) => {
    if (isMobile) test.skip();

    for (const path of ['/', '/contacts', '/journals']) {
      await page.goto(path);
      await expect(newButton(page)).toBeVisible();
      await expect(newButton(page)).toHaveAttribute('aria-haspopup', 'dialog');
    }
  });

  test('creates a contact from New', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const firstName = uniqueName('Newdialog');

    await page.goto('/journals');
    const dialog = await openNewDialog(page);
    await selectNewType(dialog, 'Contact');

    const contactId = await createContactFromDialog(page, dialog, firstName);
    dataManager.trackContact(contactId);

    await expect(page).toHaveURL(new RegExp(`/contacts/${contactId}$`));
    await expect(contactFirstName(page)).toHaveText(firstName);
    await expect(dialog).toBeHidden();
  });

  test('creates a journal from New', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const title = uniqueName('Newdialog journal ');

    await page.goto('/contacts');
    const dialog = await openNewDialog(page);
    // Task is the first type, so every opening starts on it.
    await expect(newTypeButton(dialog, 'Task')).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await selectNewType(dialog, 'Journal');

    const journalId = await createJournalFromDialog(page, dialog, title);
    dataManager.trackJournal(journalId);

    await expect(page).toHaveURL(new RegExp(`/journals/${journalId}$`));
    await expect(journalTitle(page)).toContainText(title);
    await expect(dialog).toBeHidden();
  });

  test('creates a task in the journal being viewed from New', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const { creating, due } = await taskJournals(dataManager);
    const text = uniqueName('Print the permit ');

    await openJournal(page, creating);
    const dialog = await openNewDialog(page);

    // New opens on Task, ready to type, with the journal being viewed as the
    // place the task arose.
    await expect(newTypeButton(dialog, 'Task')).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    const panel = taskPanel(dialog);
    await expect(panel.getByTestId('create-task-text')).toBeFocused();
    await expect(creatingJournalField(dialog)).toHaveValue(creating.title);

    await panel.getByTestId('create-task-text').fill(text);
    await chooseDueJournal(panel, due);
    const journalId = await submitTaskFromDialog(page, dialog);

    expect(journalId).toBe(String(creating.id));
    // Quick capture: the user stays where they were, and the page they are on
    // shows the new task.
    await expect(page).toHaveURL(new RegExp(`/journals/${creating.id}$`));
    await expect(createdHere(page)).toHaveText(text);
  });

  test('creates a task in a journal chosen from New', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const { creating, due } = await taskJournals(dataManager);
    const text = uniqueName('Book the hut ');

    await page.goto('/contacts');
    const dialog = await openNewDialog(page);
    const panel = taskPanel(dialog);
    // Away from a journal page the panel opens on a list.
    await selectTaskDestination(dialog, 'In a journal');

    // Away from a journal there is nothing to pre-fill, and nothing is sent
    // until the user chooses.
    await expect(creatingJournalField(dialog)).toHaveValue('');
    await panel.getByTestId('create-task-text').fill(text);
    await chooseDueJournal(panel, due);
    await panel.getByTestId('create-task-dialog-submit').click();
    await expect(
      panel.getByText('Choose the journal this task arose in.')
    ).toBeVisible();
    await expect(creatingJournalField(dialog)).toHaveAttribute(
      'aria-invalid',
      'true'
    );
    // Focus moves to the field, so its message is announced.
    await expect(creatingJournalField(dialog)).toBeFocused();

    // Escape in the open search closes its results, not the dialog and the
    // draft with it.
    await creatingJournalField(dialog).fill(creating.title);
    await expect(creatingJournalField(dialog)).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    await page.keyboard.press('Escape');
    await expect(creatingJournalField(dialog)).toHaveAttribute(
      'aria-expanded',
      'false'
    );
    await expect(dialog).toBeVisible();
    await expect(panel.getByTestId('create-task-text')).toHaveValue(text);

    await chooseCreatingJournal(dialog, creating);
    const journalId = await submitTaskFromDialog(page, dialog);

    expect(journalId).toBe(String(creating.id));
    await expect(page).toHaveURL(/\/contacts$/);
    await openJournal(page, creating);
    await expect(createdHere(page)).toHaveText(text);
  });

  test('creates a flagged task with an icon and a due date on the list being viewed', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const list = await dataManager.createTaskList(
      uniqueName('Newdialog list ')
    );
    const text = uniqueName('Pack the tent ');

    await gotoTaskList(page, list.id);
    const dialog = await openNewDialog(page);
    const form = listTaskForm(dialog);

    // On a list page the task goes on that list, ready to type.
    await expect(taskDestinationButton(dialog, 'On a list')).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await expect(form.getByLabel('What needs doing')).toBeFocused();
    await expect(listTaskListField(dialog)).toHaveText(list.name);

    await form.getByLabel('What needs doing').fill(text);
    await form.getByRole('button', { name: 'On a date' }).click();
    await form.getByLabel('Due date').fill(isoDayAhead(5));
    await form.getByRole('button', { name: 'Flag' }).click();
    await expect(form.getByRole('button', { name: 'Flag' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    const iconButton = form.getByRole('button', { name: /^Icon/ });
    await iconButton.click();
    await page.getByRole('radio', { name: 'Luggage' }).click();
    await iconButton.click();
    await expect(iconButton).toHaveAccessibleName('Icon: Luggage');

    const { listId, taskId } = await submitListTaskFromDialog(page, dialog);

    expect(listId).toBe(list.id);
    // Quick capture: the user stays on the list, which shows the new task.
    await expect(page).toHaveURL(new RegExp(`/tasks/${list.id}$`));
    const row = listTaskRow(page, taskId);
    await expect(row.getByTestId('task-row-text')).toHaveText(text);
    await expect(row.getByTestId('task-flag')).toBeVisible();
    await expect(row.getByTestId('task-row-icon')).toBeVisible();
    await expect(row.getByTestId('task-row-due-date')).toBeVisible();
  });

  test('tells two lists with one name apart by the day of their journals', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const title = uniqueName('Fortnightly engineering planning meeting ');
    const listName = uniqueName(
      `${'Supercalifragilisticexpialidocious'.repeat(2)} `
    );
    const lists = [];
    for (const daysAhead of [2, 9]) {
      const journal = await dataManager.createFutureJournal({
        title,
        exactTitle: true,
        daysAhead,
      });
      const list = await dataManager.createTaskList(listName);
      await dataManager.linkTaskListToJournal(list.id, journal.id);
      lists.push(list);
    }

    await page.goto('/contacts');
    const dialog = await openNewDialog(page);
    await listTaskForm(dialog)
      .getByLabel('What needs doing')
      .fill(uniqueName('Draft the agenda '));
    const field = listTaskListField(dialog);
    await expect(field).toBeEnabled();
    await field.click();

    const options = page.getByRole('option', {
      name: `${listName} — ${title}`,
    });
    await expect(options).toHaveCount(2);
    const later = (await options.nth(1).textContent()) ?? '';
    await expect(options.first()).not.toHaveText(later);
    await expectWithinScreenWidth(page.getByRole('listbox'));
    await expectTextNotCutOff(options.nth(1));

    await options.nth(1).click();
    await expect(field).toHaveText(later);
    await expectTextNotCutOff(field.locator('[data-slot="select-value"]'));
    const { listId } = await submitListTaskFromDialog(page, dialog);
    expect(listId).toBe(lists[1].id);
  });

  test('creates a task on a new list named in New', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const listName = uniqueName('Newdialog new list ');
    const text = uniqueName('Buy fuel ');

    await page.goto('/contacts');
    const dialog = await openNewDialog(page);
    const form = listTaskForm(dialog);

    await form.getByLabel('What needs doing').fill(text);
    await selectRadixOption(page, listTaskListField(dialog), 'New list…');
    await form.getByLabel('New list name').fill(listName);
    // Tracked from the list create's own answer, so the list is cleaned up
    // even if the task create after it fails.
    page.on('response', async response => {
      if (
        new URL(response.url()).pathname === '/api/task-lists' &&
        response.request().method() === 'POST' &&
        response.status() === 201
      ) {
        const body = (await response.json()) as { data: { id: string } };
        dataManager.trackTaskList(String(body.data.id));
      }
    });
    const { listId, taskId } = await submitListTaskFromDialog(page, dialog);

    await expect(page).toHaveURL(/\/contacts$/);
    await gotoTaskList(page, listId);
    await expect(
      page.getByRole('heading', { level: 1, name: listName })
    ).toBeVisible();
    await expect(
      listTaskRow(page, taskId).getByTestId('task-row-text')
    ).toHaveText(text);
  });

  test('creates a list task due in a future journal', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const list = await dataManager.createTaskList(
      uniqueName('Newdialog list ')
    );
    const { due } = await taskJournals(dataManager);
    const text = uniqueName('Book the campsite ');

    await gotoTaskList(page, list.id);
    const dialog = await openNewDialog(page);
    const form = listTaskForm(dialog);

    await form.getByLabel('What needs doing').fill(text);
    await expect(listTaskListField(dialog)).toHaveText(list.name);
    await form.getByRole('button', { name: 'In a journal' }).click();
    await chooseDueJournal(form, due);
    const { taskId } = await submitListTaskFromDialog(page, dialog);

    await expect(
      listTaskRow(page, taskId).getByTestId('task-row-due-journal')
    ).toContainText(due.title);
  });

  test('closes from Cancel and Escape without navigating', async ({
    authenticatedPage: page,
    isMobile,
  }) => {
    if (isMobile) test.skip();

    await page.goto('/journals');
    let dialog = await openNewDialog(page);
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();
    await expect(page).toHaveURL(/\/journals$/);

    dialog = await openNewDialog(page);
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(newButton(page)).toBeFocused();
  });
});

test.describe('New dialog — phone', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('opens as a top sheet with no horizontal scroll and 44px targets', async ({
    authenticatedPage: page,
    isMobile,
  }) => {
    if (!isMobile) test.skip();

    await page.goto('/contacts');
    await expectNoHorizontalScroll(page);

    // Measured before opening: the open modal hides the rest of the page
    // from the accessibility tree.
    await expectTouchTarget(newButton(page), { retry: true });
    const dialog = await openNewDialog(page);

    // The sheet is pinned to the top edge and spans the viewport.
    await expect(async () => {
      const box = await dialog.boundingBox();
      expect(box).not.toBeNull();
      expect(Math.round(box!.y)).toBe(0);
      expect(Math.round(box!.width)).toBe(390);
    }).toPass();
    await expectNoHorizontalScroll(page);

    await expectTouchTarget(newTypeButton(dialog, 'Task'), { retry: true });
    await expectTouchTarget(newTypeButton(dialog, 'Journal'), { retry: true });
    await expectTouchTarget(newTypeButton(dialog, 'Contact'), { retry: true });
    await expectTouchTarget(dialog.getByRole('button', { name: 'Close' }), {
      retry: true,
    });
  });

  test('creates a contact from the New sheet', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (!isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const firstName = uniqueName('Newsheet');

    await page.goto('/contacts');
    const dialog = await openNewDialog(page);
    await selectNewType(dialog, 'Contact');
    const contactId = await createContactFromDialog(page, dialog, firstName);
    dataManager.trackContact(contactId);

    await expect(page).toHaveURL(new RegExp(`/contacts/${contactId}$`));
    await expect(contactFirstName(page)).toHaveText(firstName);
    await expect(dialog).toBeHidden();
  });

  test('creates a journal from the New sheet', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (!isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const title = uniqueName('Newsheet journal ');

    await page.goto('/journals');
    const dialog = await openNewDialog(page);
    await selectNewType(dialog, 'Journal');
    // The whole journal form fits the 390px sheet without sideways scroll.
    await expectNoHorizontalScroll(page);
    await expect(async () => {
      const box = await dialog.boundingBox();
      expect(box).not.toBeNull();
      expect(Math.round(box!.width)).toBe(390);
    }).toPass();
    // The sheet scrolls itself, so overflow inside it never widens the page.
    expect(
      await dialog.evaluate(sheet => sheet.scrollWidth <= sheet.clientWidth)
    ).toBe(true);

    const journalId = await createJournalFromDialog(page, dialog, title);
    dataManager.trackJournal(journalId);

    await expect(page).toHaveURL(new RegExp(`/journals/${journalId}$`));
    await expect(journalTitle(page)).toContainText(title);
    await expect(dialog).toBeHidden();
  });

  test('creates a task in a journal from the New sheet', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (!isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const { creating, due } = await taskJournals(dataManager);
    const text = uniqueName('Pack the stove ');

    await page.goto('/journals');
    const dialog = await openNewDialog(page);
    const panel = taskPanel(dialog);
    await expect(newTypeButton(dialog, 'Task')).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await selectTaskDestination(dialog, 'In a journal');

    await panel.getByTestId('create-task-text').fill(text);
    await chooseCreatingJournal(dialog, creating);
    await chooseDueJournal(panel, due);

    // The task form fits the 390px sheet: nothing widens it sideways, and its
    // primary action is a full touch target.
    expect(
      await dialog.evaluate(sheet => sheet.scrollWidth <= sheet.clientWidth)
    ).toBe(true);
    await expectNoHorizontalScroll(page);
    await expectTouchTarget(panel.getByTestId('create-task-dialog-submit'), {
      retry: true,
    });

    const journalId = await submitTaskFromDialog(page, dialog);

    expect(journalId).toBe(String(creating.id));
    await openJournal(page, creating);
    await expect(createdHere(page)).toHaveText(text);
  });

  test('creates a task on a list from the New sheet', async ({
    authenticatedPage: page,
    isMobile,
    testCleanup,
  }) => {
    if (!isMobile) test.skip();
    const dataManager = new TestDataManager(page);
    testCleanup(() => dataManager.cleanup());
    const list = await dataManager.createTaskList(uniqueName('Newsheet list '));
    const text = uniqueName('Charge the torch ');

    await gotoTaskList(page, list.id);
    const dialog = await openNewDialog(page);
    const form = listTaskForm(dialog);

    await form.getByLabel('What needs doing').fill(text);
    await expect(listTaskListField(dialog)).toHaveText(list.name);
    await form.getByRole('button', { name: 'Flag' }).click();
    await form.getByRole('button', { name: 'On a date' }).click();
    await form.getByLabel('Due date').fill(isoDayAhead(3));

    // The list form fits the 390px sheet, and its controls are full touch
    // targets.
    expect(
      await dialog.evaluate(sheet => sheet.scrollWidth <= sheet.clientWidth)
    ).toBe(true);
    await expectNoHorizontalScroll(page);
    for (const target of [
      taskDestinationButton(dialog, 'On a list'),
      taskDestinationButton(dialog, 'In a journal'),
      listTaskListField(dialog),
      form.getByRole('button', { name: 'No date' }),
      form.getByLabel('Due date'),
      form.getByRole('button', { name: 'Flag' }),
      form.getByRole('button', { name: /^Icon/ }),
      form.getByRole('button', { name: 'Create task' }),
    ]) {
      await expectTouchTarget(target, { retry: true });
    }

    const { taskId } = await submitListTaskFromDialog(page, dialog);

    const row = listTaskRow(page, taskId);
    await expect(row.getByTestId('task-row-text')).toHaveText(text);
    await expect(row.getByTestId('task-flag')).toBeVisible();
  });
});
