import type { Locator, Page } from '@playwright/test';

import type { TaskListsResponse } from '../../src/types/task-lists';
import { TestDataManager, utcDayOffset } from './data-management';
import { selectJournalInCombobox } from './utils/journal-combobox';
import type { TestContact } from './fixtures';
import { test, expect } from './fixtures';
import {
  expectNoHorizontalScroll,
  expectTouchHitArea,
  expectTouchTarget,
} from './utils/phone-layout';
import {
  addTask,
  addTaskRow,
  archivedListRow,
  archivedListRows,
  archivedListsHeading,
  archivedListsSummary,
  archivedListUnarchive,
  archivedNotice,
  filterArchivedLists,
  gotoArchivedLists,
  showMoreArchivedLists,
  cardTaskTexts,
  chooseTaskContact,
  chooseTaskDetailsList,
  completeTask,
  confirmRemoveFromList,
  completedRegion,
  completedTaskCheckbox,
  completedTaskTexts,
  completedToggle,
  desktopSidebar,
  dragHandleOnto,
  editTaskText,
  expandCompleted,
  gotoTaskList,
  gotoTasksOverview,
  listActionsTrigger,
  listCard,
  listLinkCard,
  newListButton,
  openListActions,
  openListForm,
  openListHistory,
  openTaskTexts,
  openTaskDetails,
  openTaskHistory,
  openTasksRegion,
  overviewOrder,
  overviewOrderOf,
  reopenTask,
  reorderAnnouncement,
  reorderHandle,
  saveForRemoval,
  sidebarListLink,
  sidebarOrderOf,
  sidebarTasksSection,
  stepKeyboardDrag,
  submitTaskDetails,
  taskCheckbox,
  taskContactSearch,
  taskDetailsTrigger,
  taskReorderHandle,
  taskHistoryTrigger,
  taskTextButton,
  taskTextEditor,
  unarchiveFromNotice,
  waitForCardsReady,
  waitForSidebarSettled,
} from './utils/task-lists';
import { waitForContactSearchIndexing } from './utils/test-helpers';
import { waitForHistoryEntry } from './utils/history';
import { chooseDueJournal } from './utils/retarget-dialog';

/**
 * Task lists in the web app: the Tasks overview, `/tasks`, and the list page,
 * `/tasks/[id]`.
 *
 * Every test makes its own list and tasks through the API, with a unique
 * name, so nothing here can be satisfied by another test's data. The list
 * page tests open a list by URL; the overview's tests reach it from the
 * dashboard and the overview. The icon picker's own
 * browser behaviour (search, keyboard, scrolling, phone layout) is tested here,
 * in the list form it ships in.
 */

function unique(what: string): string {
  return `${what} ${crypto.randomUUID().slice(0, 8)}`;
}

/**
 * Create a list through the sidebar's *New list* and return its id, tracked
 * for cleanup.
 */
async function createListFromSidebar(
  page: Page,
  data: TestDataManager,
  section: Locator,
  name: string
): Promise<string> {
  await expect(section.getByText('Loading lists...')).toHaveCount(0);
  return createListFromButton(
    page,
    data,
    section.getByRole('button', { name: 'New list' }),
    name
  );
}

/** Create a list in the form `button` opens, tracked for cleanup. */
async function createListFromButton(
  page: Page,
  data: TestDataManager,
  button: Locator,
  name: string
): Promise<string> {
  await button.click();
  const form = page.getByRole('dialog', { name: 'New list' });
  await form.getByRole('textbox', { name: 'Name' }).fill(name);
  const created = page.waitForResponse(
    response =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === '/api/task-lists'
  );
  await form.getByRole('button', { name: 'Create list' }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  const listId = ((await response.json()) as { data: { id: string } }).data.id;
  data.trackTaskList(listId);
  return listId;
}

/**
 * Radix moves focus on a timeout after the keydown, and an arrow checks the
 * radio it lands on only while the key is still down. A person's keypress
 * outlasts that timeout; Playwright's default press does not.
 */
const ARROW_HOLD = { delay: 50 };

/** The icon picker's `gap-2` between its search field and its status line. */
const SEARCH_ROW_GAP = 8;

function listBreadcrumb(page: Page) {
  return page.getByRole('navigation', { name: 'Breadcrumb' });
}

/** `TaskRow`'s short date, "Sat 5 Dec", for a UTC calendar date. */
function shortWeekdayDate(isoDate: string): string {
  const date = new Date(`${isoDate}T12:00:00Z`);
  const part = (option: Intl.DateTimeFormatOptions) =>
    date.toLocaleDateString('en-US', { ...option, timeZone: 'UTC' });
  return `${part({ weekday: 'short' })} ${date.getUTCDate()} ${part({ month: 'short' })}`;
}

test.describe('Task list page', () => {
  test('names the list in its header and breadcrumb', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('House'), { icon: 'house' });
    await data.createListTask({ taskListId: list.id, text: unique('Gutters') });

    await gotoTaskList(page, list.id);

    await expect(
      page.getByRole('heading', { level: 1, name: list.name })
    ).toBeVisible();
    await expect(page.getByTestId('task-list-icon')).toBeVisible();
    await expect(page.getByTestId('task-list-summary')).toHaveText('1 open');
    const breadcrumb = listBreadcrumb(page);
    await expect(breadcrumb.getByRole('listitem')).toHaveText([
      'Home',
      'Tasks',
      list.name,
    ]);
    await expect(breadcrumb.getByRole('link')).toHaveCount(2);
    await expect(
      breadcrumb.getByRole('link', { name: 'Tasks' })
    ).toHaveAttribute('href', '/tasks');
    await expect(breadcrumb.getByText(list.name)).toHaveAttribute(
      'aria-current',
      'page'
    );
    await expect(
      page.getByRole('navigation', { name: 'Breadcrumb navigation' })
    ).toHaveCount(0);
  });

  test('shows the open tasks in the order the user gave them', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Trip'));
    const trip = await data.createFutureJournal({
      title: 'Hobart trip',
      daysAhead: 5,
    });
    const tent = await data.createListTask({
      taskListId: list.id,
      text: unique('Pack the tent'),
    });
    const fuel = await data.createListTask({
      taskListId: list.id,
      text: unique('Buy fuel'),
      dueJournalId: trip.id,
    });
    const torch = await data.createListTask({
      taskListId: list.id,
      text: unique('Charge the torch'),
    });
    await data.reorderListTask(torch.id, null);

    await gotoTaskList(page, list.id);

    await expect(openTaskTexts(page)).toHaveText([
      torch.text,
      tent.text,
      fuel.text,
    ]);
    const fuelDue = openTasksRegion(page)
      .getByTestId(`task-row-${fuel.id}`)
      .getByTestId('task-row-due-journal');
    await expect(fuelDue).toContainText(trip.title);
    await expect(fuelDue).toHaveAttribute('href', `/journals/${trip.id}`);
  });

  test('completes a task in place', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Garden'));
    const [mow, weed, water] = await Promise.all(
      ['Mow', 'Weed', 'Water'].map(text =>
        data.createListTask({ taskListId: list.id, text: unique(text) })
      )
    );
    await data.reorderListTask(weed.id, mow.id);
    await data.reorderListTask(water.id, weed.id);
    await gotoTaskList(page, list.id);
    await expect(page.getByTestId('task-list-summary')).toHaveText('3 open');

    await completeTask(page, weed.text);

    await expect(openTaskTexts(page)).toHaveText([mow.text, water.text]);
    await expect(page.getByTestId('task-list-summary')).toHaveText('2 open');
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([mow.text, water.text]);
  });

  test('adds tasks at the bottom from the add row, then completes one', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Shed'));
    const existing = await data.createListTask({
      taskListId: list.id,
      text: unique('Oil the hinges'),
    });
    const rake = unique('Hang the rake');
    const shelf = unique('Fix the shelf');
    await gotoTaskList(page, list.id);

    await addTask(page, rake);
    await expect(addTaskRow(page)).toBeFocused();
    await addTask(page, shelf);

    await expect(openTaskTexts(page)).toHaveText([existing.text, rake, shelf]);
    await expect(page.getByTestId('task-list-summary')).toHaveText('3 open');
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([existing.text, rake, shelf]);

    await completeTask(page, rake);

    await expect(openTaskTexts(page)).toHaveText([existing.text, shelf]);
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([existing.text, shelf]);
  });

  test('rewords a task in place, and Escape leaves it as it was', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Kitchen'));
    const tap = await data.createListTask({
      taskListId: list.id,
      text: unique('Fix the tap'),
    });
    const reworded = unique('Replace the tap washer');
    await gotoTaskList(page, list.id);

    await editTaskText(page, tap.text, reworded);

    await expect(taskTextButton(page, reworded)).toBeFocused();
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([reworded]);

    await taskTextButton(page, reworded).click();
    await taskTextEditor(page).fill(unique('Call a plumber'));
    await taskTextEditor(page).press('Escape');

    await expect(taskTextEditor(page)).toBeHidden();
    await expect(openTaskTexts(page)).toHaveText([reworded]);
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([reworded]);
  });

  test('completes a task from the keyboard and keeps the place', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Desk'));
    const first = await data.createListTask({
      taskListId: list.id,
      text: unique('File receipts'),
    });
    const second = await data.createListTask({
      taskListId: list.id,
      text: unique('Pay the rates'),
    });
    const third = await data.createListTask({
      taskListId: list.id,
      text: unique('Renew the rego'),
    });
    await gotoTaskList(page, list.id);

    await taskCheckbox(page, first.text).focus();
    await page.keyboard.press('Tab');
    await expect(taskTextButton(page, first.text)).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(taskDetailsTrigger(page, first.text)).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(taskReorderHandle(page, second.text)).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(taskCheckbox(page, second.text)).toBeFocused();
    await page.keyboard.press('Space');

    await expect(taskCheckbox(page, second.text)).toBeHidden();
    await expect(taskCheckbox(page, third.text)).toBeFocused();
  });

  test('takes no focus back after the user clicks away from a ticked task', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Car'));
    const tyres = await data.createListTask({
      taskListId: list.id,
      text: unique('Check the tyres'),
    });
    const oil = await data.createListTask({
      taskListId: list.id,
      text: unique('Top up the oil'),
    });
    await gotoTaskList(page, list.id);
    let releaseRefetch: () => void = () => undefined;
    const refetchHeld = new Promise<void>(resolve => {
      releaseRefetch = resolve;
    });
    await page.route(`**/api/task-lists/${list.id}/tasks`, async route => {
      await refetchHeld;
      await route.continue();
    });

    await taskCheckbox(page, tyres.text).focus();
    await page.keyboard.press('Space');
    await expect(taskCheckbox(page, tyres.text)).toHaveAttribute(
      'aria-checked',
      'true'
    );
    await page.getByRole('heading', { level: 1, name: list.name }).click();
    releaseRefetch();

    await expect(taskCheckbox(page, tyres.text)).toBeHidden();
    await expect(taskCheckbox(page, oil.text)).not.toBeFocused();
    await expect
      .poll(() => page.evaluate(() => document.activeElement === document.body))
      .toBe(true);
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

  test('says so when the list has no open tasks, and invites the first', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Empty'));

    await gotoTaskList(page, list.id);

    const region = openTasksRegion(page);
    await expect(region.getByText('No open tasks on this list')).toBeVisible();
    await expect(region.getByRole('list')).toHaveCount(0);
    await expect(page.getByTestId('task-list-summary')).toHaveText('0 open');

    await region.getByRole('button', { name: 'Add the first task' }).click();
    await expect(addTaskRow(page)).toBeFocused();
    const first = unique('Sort the recycling');
    await page.keyboard.type(first);
    await page.keyboard.press('Enter');

    await expect(openTaskTexts(page)).toHaveText([first]);
    await expect(region.getByText('No open tasks on this list')).toBeHidden();
    await expect(page.getByTestId('task-list-summary')).toHaveText('1 open');
  });

  test('says a deleted list is not found, without waiting on retries', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Gone'));
    await data.deleteTaskList(list.id);

    await page.goto(`/tasks/${list.id}`);

    // Retrying the refusal would hold the skeleton for about seven seconds.
    await expect(
      page.getByRole('heading', { level: 1, name: 'List not found' })
    ).toBeVisible({ timeout: 5_000 });
    await expect(page.getByRole('link', { name: 'Go home' })).toBeVisible();
  });

  test('says an id that cannot name a list is not found', async ({
    authenticatedPage: page,
  }) => {
    await page.goto('/tasks/not-a-list');

    await expect(
      page.getByRole('heading', { level: 1, name: 'List not found' })
    ).toBeVisible();
  });

  test.describe('Completed group', () => {
    test('finds a task just completed under Completed, collapsed until opened', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Garden'));
      const text = unique('Prune the roses');

      await gotoTaskList(page, list.id);
      await addTask(page, text);
      await completeTask(page, text);

      const toggle = page.getByRole('button', { name: 'Completed tasks, 1' });
      await expect(toggle).toHaveText('Completed · 1');
      await expect(toggle).toHaveAttribute('aria-expanded', 'false');
      await expect(completedRegion(page)).toHaveCount(0);

      await toggle.focus();
      await page.keyboard.press('Enter');
      await expect(toggle).toHaveAttribute('aria-expanded', 'true');
      await expect(completedTaskTexts(page)).toHaveText([text]);
      await expect(completedTaskCheckbox(page, text)).toBeChecked();

      await page.reload();
      await expandCompleted(page, 1);
      await expect(completedTaskTexts(page)).toHaveText([text]);
    });

    test('lists closed tasks most recently closed first, marking the cancelled', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Errands'));
      const a = await data.createListTask({
        taskListId: list.id,
        text: unique('A'),
      });
      const b = await data.createListTask({
        taskListId: list.id,
        text: unique('B'),
      });
      const c = await data.createListTask({
        taskListId: list.id,
        text: unique('C'),
      });
      // Closed out of creation order, so the order read is not the id order.
      await data.setTaskStatus(c.id, 'done');
      await data.setTaskStatus(a.id, 'cancelled');
      await data.setTaskStatus(b.id, 'done');

      await gotoTaskList(page, list.id);
      await expandCompleted(page, 3);

      await expect(completedTaskTexts(page)).toHaveText([
        b.text,
        a.text,
        c.text,
      ]);
      const region = completedRegion(page);
      await expect(region.getByText('Cancelled', { exact: true })).toHaveCount(
        1
      );
      await expect(
        region
          .getByTestId(`task-row-${a.id}`)
          .getByText('Cancelled', { exact: true })
      ).toBeVisible();
    });

    test('reopens a task back to where it stood among the open tasks', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Kitchen'));
      const p = await data.createListTask({
        taskListId: list.id,
        text: unique('P'),
      });
      const q = await data.createListTask({
        taskListId: list.id,
        text: unique('Q'),
      });
      const r = await data.createListTask({
        taskListId: list.id,
        text: unique('R'),
      });
      await data.setTaskStatus(q.id, 'done');

      await gotoTaskList(page, list.id);
      await expect(openTaskTexts(page)).toHaveText([p.text, r.text]);
      await expandCompleted(page, 1);
      await reopenTask(page, q.text);

      await expect(openTaskTexts(page)).toHaveText([p.text, q.text, r.text]);
      await expect(completedToggle(page)).toHaveAccessibleName(
        'Completed tasks, 0'
      );

      await page.reload();
      await expect(openTaskTexts(page)).toHaveText([p.text, q.text, r.text]);
      await expect(completedToggle(page)).toHaveAccessibleName(
        'Completed tasks, 0'
      );
    });

    test('loads closed tasks a page at a time', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Archive box'));
      const tasks: Awaited<ReturnType<typeof data.createListTask>>[] = [];
      for (let index = 0; index < 21; index += 1) {
        tasks.push(
          await data.createListTask({
            taskListId: list.id,
            text: unique(`Box ${index}`),
          })
        );
      }
      await Promise.all(tasks.map(task => data.setTaskStatus(task.id, 'done')));

      await gotoTaskList(page, list.id);
      await expandCompleted(page, 21);
      await expect(completedTaskTexts(page)).toHaveCount(20);

      const more = completedRegion(page).getByRole('button', {
        name: 'Show 1 more',
      });
      // Repeated only while the page has not arrived, so a click lost to a
      // re-render is retried and a landed one is never sent twice.
      await expect(async () => {
        if ((await completedTaskTexts(page).count()) === 20) {
          await more.click({ timeout: 2_000 });
        }
        await expect(completedTaskTexts(page)).toHaveCount(21, {
          timeout: 3_000,
        });
      }).toPass({ timeout: 15_000 });
      await expect(more).toHaveCount(0);
    });
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('fits the not-found state without sideways scroll', async ({
      authenticatedPage: page,
    }) => {
      await page.goto('/tasks/not-a-list');
      await expect(
        page.getByRole('heading', { level: 1, name: 'List not found' })
      ).toBeVisible();

      await expectNoHorizontalScroll(page);
      await expectTouchTarget(page.getByRole('link', { name: 'Go home' }));
    });

    test('fits without sideways scroll and keeps 44px targets', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const longWord = 'Supercalifragilisticexpialidocious'.repeat(3);
      const list = await data.createTaskList(unique(longWord), {
        icon: 'house',
      });
      const journal = await data.createFutureJournal({
        title: `${longWord}${crypto.randomUUID().slice(0, 8)}`,
        exactTitle: true,
        daysAhead: 4,
      });
      const task = await data.createListTask({
        taskListId: list.id,
        text: `${longWord}${crypto.randomUUID().slice(0, 8)}`,
        dueJournalId: journal.id,
      });

      await gotoTaskList(page, list.id);
      await expect(
        page.getByRole('heading', { level: 1, name: list.name })
      ).toBeVisible();

      await expectNoHorizontalScroll(page);
      await expectTouchTarget(
        listBreadcrumb(page).getByRole('link', { name: 'Home' })
      );
      await expectTouchHitArea(taskCheckbox(page, task.text));
      await expectTouchTarget(
        openTasksRegion(page).getByTestId('task-row-due-journal')
      );
      await expectTouchTarget(addTaskRow(page));
      await expectTouchTarget(taskTextButton(page, task.text));

      await taskTextButton(page, task.text).click();
      await expect(taskTextEditor(page)).toBeFocused();
      await expectNoHorizontalScroll(page);
      await expectTouchTarget(taskTextEditor(page));
      const region = openTasksRegion(page);
      await expectTouchTarget(region.getByRole('button', { name: 'Save' }));
      await expectTouchTarget(region.getByRole('button', { name: 'Cancel' }));
    });

    test('fits the empty state and keeps its invitation 44px', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Empty'));

      await gotoTaskList(page, list.id);
      await expect(
        openTasksRegion(page).getByText('No open tasks on this list')
      ).toBeVisible();

      await expectNoHorizontalScroll(page);
      await expectTouchTarget(
        openTasksRegion(page).getByRole('button', {
          name: 'Add the first task',
        })
      );
      await expectTouchTarget(addTaskRow(page));
    });

    test('fits the Completed group without sideways scroll and keeps 44px targets', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const longWord = 'Supercalifragilisticexpialidocious'.repeat(3);
      const list = await data.createTaskList(unique('Shed'));
      const tasks: Awaited<ReturnType<typeof data.createListTask>>[] = [];
      for (let index = 0; index < 21; index += 1) {
        tasks.push(
          await data.createListTask({
            taskListId: list.id,
            text: `${longWord}${crypto.randomUUID().slice(0, 8)}`,
          })
        );
      }
      await Promise.all(tasks.map(task => data.setTaskStatus(task.id, 'done')));

      await gotoTaskList(page, list.id);
      await expandCompleted(page, 21);
      const more = completedRegion(page).getByRole('button', {
        name: 'Show 1 more',
      });
      await expect(more).toBeVisible();

      await expectNoHorizontalScroll(page);
      await expectTouchTarget(completedToggle(page));
      await expectTouchTarget(more);
    });
  });
});

test.describe('List form', () => {
  const nameField = (form: Locator) =>
    form.getByRole('textbox', { name: 'Name' });
  const iconTile = (form: Locator, name: string) =>
    form
      .getByRole('radiogroup', { name: 'Icon' })
      .getByRole('radio', { name, exact: true });
  const listHeading = (page: Page, name: string) =>
    page.getByRole('heading', { level: 1, name });

  test('renames the list from its header', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('House'));
    const renamed = unique('Our house');
    await gotoTaskList(page, list.id);

    const form = await openListForm(page, 'Rename');
    await expect(nameField(form)).toBeFocused();
    await expect(nameField(form)).toHaveValue(list.name);
    await nameField(form).fill(renamed);
    await form.getByRole('button', { name: 'Save' }).click();

    await expect(form).toBeHidden();
    await expect(listHeading(page, renamed)).toBeVisible();
    await expect(listBreadcrumb(page).getByText(renamed)).toHaveAttribute(
      'aria-current',
      'page'
    );
    await page.reload();
    await expect(listHeading(page, renamed)).toBeVisible();
  });

  test("sets and clears the list's icon", async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Camping'));
    await gotoTaskList(page, list.id);
    await expect(page.getByTestId('task-list-icon')).toHaveCount(0);

    let form = await openListForm(page, 'Change icon');
    await expect(iconTile(form, 'No icon')).toBeFocused();
    await form.getByRole('searchbox', { name: 'Search icons' }).fill('tent');
    await expect(form.getByText('1 icon', { exact: true })).toBeVisible();
    await iconTile(form, 'Tent').click();
    await form.getByRole('button', { name: 'Save' }).click();

    await expect(form).toBeHidden();
    await expect(page.getByTestId('task-list-icon')).toBeVisible();
    await page.reload();
    await expect(page.getByTestId('task-list-icon')).toBeVisible();

    form = await openListForm(page, 'Change icon');
    await expect(iconTile(form, 'Tent')).toBeFocused();
    await iconTile(form, 'No icon').click();
    await form.getByRole('button', { name: 'Save' }).click();

    await expect(form).toBeHidden();
    await expect(page.getByTestId('task-list-icon')).toHaveCount(0);
    await page.reload();
    await expect(listHeading(page, list.name)).toBeVisible();
    await expect(page.getByTestId('task-list-icon')).toHaveCount(0);
  });

  test('discards an edit on Cancel or Escape and gives focus back', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Garden'));
    await gotoTaskList(page, list.id);

    let form = await openListForm(page, 'Rename');
    await nameField(form).fill(unique('Not this'));
    await form.getByRole('button', { name: 'Cancel' }).click();
    await expect(form).toBeHidden();
    await expect(listActionsTrigger(page)).toBeFocused();

    form = await openListForm(page, 'Rename');
    await expect(nameField(form)).toHaveValue(list.name);
    await nameField(form).fill(unique('Nor this'));
    await page.keyboard.press('Escape');
    await expect(form).toBeHidden();
    await expect(listActionsTrigger(page)).toBeFocused();

    await expect(listHeading(page, list.name)).toBeVisible();
    await openListActions(page);
    await expect(page.getByRole('menuitem', { name: 'Rename' })).toBeVisible();
  });

  test('chooses and saves an icon from the keyboard alone', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Hobbies'));
    await gotoTaskList(page, list.id);

    const form = await openListForm(page, 'Rename');
    await expect(nameField(form)).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(
      form.getByRole('searchbox', { name: 'Search icons' })
    ).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(iconTile(form, 'No icon')).toBeFocused();
    await expect(iconTile(form, 'No icon')).toHaveCSS('outline-style', 'solid');

    await page.keyboard.press('ArrowRight', ARROW_HOLD);
    await expect(iconTile(form, 'List')).toBeChecked();

    await page.keyboard.press('End');
    await expect(iconTile(form, 'Camera')).toBeFocused();
    await page.keyboard.press('Space');
    await expect(iconTile(form, 'Camera')).toBeChecked();
    await expect(
      form.getByText('Chosen: Camera', { exact: true })
    ).toBeVisible();

    await page.keyboard.press('Tab');
    await expect(form.getByRole('button', { name: 'Cancel' })).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(form.getByRole('button', { name: 'Save' })).toBeFocused();
    await page.keyboard.press('Enter');

    await expect(form).toBeHidden();
    await expect(page.getByTestId('task-list-icon')).toBeVisible();
  });

  test('scrolls the icon grid to reach the rest of the set', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Photos'));
    await gotoTaskList(page, list.id);

    const form = await openListForm(page, 'Change icon');
    const grid = form.getByRole('radiogroup', { name: 'Icon' });
    const before = await grid.evaluate(el => ({
      scrollTop: el.scrollTop,
      overflows: el.scrollHeight > el.clientHeight,
    }));
    expect(before).toEqual({ scrollTop: 0, overflows: true });
    await expect(iconTile(form, 'Camera')).not.toBeInViewport();

    await iconTile(form, 'Camera').scrollIntoViewIfNeeded();

    await expect(iconTile(form, 'Camera')).toBeInViewport();
    expect(await grid.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('fits the menu and the form without sideways scroll, at 44px', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Groceries'));
      await gotoTaskList(page, list.id);

      await expectTouchTarget(listActionsTrigger(page));
      const menu = await openListActions(page);
      for (const item of await menu.getByRole('menuitem').all()) {
        await expectTouchTarget(item, { retry: true });
      }
      await expectNoHorizontalScroll(page);
      await page.keyboard.press('Escape');
      await expect(menu).toBeHidden();

      const form = await openListForm(page, 'Change icon');
      await expectNoHorizontalScroll(page);
      await expectTouchTarget(form.getByRole('button', { name: 'Close' }), {
        retry: true,
      });
      await expectTouchTarget(nameField(form));
      await expectTouchTarget(
        form.getByRole('searchbox', { name: 'Search icons' })
      );
      const tiles = form
        .getByRole('radiogroup', { name: 'Icon' })
        .getByRole('radio');
      await expect(tiles).toHaveCount(41);
      for (const tile of await tiles.all()) {
        await expectTouchTarget(tile);
      }
      await expectTouchTarget(form.getByRole('button', { name: 'Cancel' }));
      await expectTouchTarget(form.getByRole('button', { name: 'Save' }));
    });

    test('keeps the icon search usable when a long search matches nothing', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Errands'));
      await gotoTaskList(page, list.id);
      const form = await openListForm(page, 'Change icon');
      const search = form.getByRole('searchbox', { name: 'Search icons' });
      const query = 'a-very-long-search-that-matches-no-icon-at-all';

      await search.fill(query);

      const message = form.getByText(`No icons match "${query}"`, {
        exact: true,
      });
      await expect(message).toBeVisible();
      // Every box here is read after the dialog has finished zooming in from
      // 95% scale, which the retried touch-target check waits out.
      await expectTouchTarget(search, { retry: true });
      const field = await search.boundingBox();
      const beside = await message.boundingBox();
      expect(field).not.toBeNull();
      expect(beside).not.toBeNull();
      // The two share the row on fractional flex tracks, so compare whole pixels.
      expect(Math.round(field!.width)).toBeGreaterThanOrEqual(
        Math.round(beside!.width - SEARCH_ROW_GAP)
      );
      const overflow = await message.evaluate(el => ({
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
      }));
      expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.clientWidth);
    });
  });
});

/**
 * A list's own history, from the header's List actions: created, renamed, its
 * icon and archiving, worded as a list's. History is projected after the
 * write, so each test reads the API until its rows are there.
 */
test.describe('List history', () => {
  const listHistoryPath = (listId: string) =>
    `/api/task-lists/${listId}/history`;
  const entries = (dialog: Locator) =>
    dialog.locator('[data-testid^="activity-item-"]');

  test('reads the list’s changes from its header, newest first', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Garage'));
    const renamed = unique('Workshop');
    await data.updateTaskList(list.id, { name: renamed });
    await data.updateTaskList(list.id, { icon: 'hammer' });
    await waitForHistoryEntry(
      page.request,
      listHistoryPath(list.id),
      attrs => attrs.field_name === 'icon'
    );

    await gotoTaskList(page, list.id);
    const dialog = await openListHistory(page, renamed);

    await expect(entries(dialog)).toHaveText([
      /^Icon set to Hammer/,
      new RegExp(`^Renamed from “${list.name}” to “${renamed}”`),
      new RegExp(`^List created: “${list.name}”`),
    ]);

    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(listActionsTrigger(page)).toBeFocused();
  });

  test('stays readable on an archived list, its only action', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Old shed'));
    await data.archiveTaskList(list.id);
    await waitForHistoryEntry(
      page.request,
      listHistoryPath(list.id),
      attrs => attrs.field_name === 'archived_at'
    );

    await gotoTaskList(page, list.id);
    await expect(archivedNotice(page)).toBeVisible();
    const menu = await openListActions(page);
    await expect(menu.getByRole('menuitem')).toHaveText(['History']);
    await page.keyboard.press('Escape');
    await expect(page.locator('[role="menu"]')).toHaveCount(0);

    const dialog = await openListHistory(page, list.name);
    await expect(entries(dialog).first()).toHaveText(/^Archived/);
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('fits without sideways scroll and keeps 44px targets', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(
        unique(`${'Supercalifragilistic'.repeat(3)}`)
      );
      await waitForHistoryEntry(
        page.request,
        listHistoryPath(list.id),
        attrs => attrs.field_name === '__created__'
      );

      await gotoTaskList(page, list.id);
      const menu = await openListActions(page);
      await expectTouchTarget(menu.getByRole('menuitem', { name: 'History' }), {
        retry: true,
      });
      await page.keyboard.press('Escape');
      await expect(page.locator('[role="menu"]')).toHaveCount(0);

      const dialog = await openListHistory(page, list.name);
      await expect(entries(dialog)).toHaveCount(1);
      await expectNoHorizontalScroll(page);
      expect(
        await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)
      ).toBe(true);
      await expectTouchTarget(dialog.getByRole('button', { name: 'Close' }), {
        retry: true,
      });
    });
  });
});

/**
 * The Tasks overview, `/tasks`: a card per active list from `sm` up, with its
 * first open tasks tickable in place, and a link row per list on a phone.
 *
 * The shared e2e user always has other tests' lists, so every test finds its
 * own lists by id and never counts the cards.
 */
test.describe('Tasks overview', () => {
  /** The calendar date `days` from today, as the backend judges days: UTC. */
  const utcIsoDate = (days: number) => utcDayOffset(days).slice(0, 10);

  test.describe('on a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test("creates a list, reached from the dashboard's All lists", async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      // The header's New list shows beside existing lists; with none, the
      // empty state's invitation stands in for it (tested on a phone below).
      await data.createTaskList(unique('Errands'));
      const name = unique('Camping');

      await page.goto('/');
      await expect(page.getByTestId('home-dashboard-ready')).toBeVisible();
      const allLists = page
        .getByTestId('tasks-card')
        .getByRole('link', { name: 'All lists' });
      // The dashboard's cards fill in after the ready marker shows, moving
      // the link under the pointer. Repeated only while still on the
      // dashboard, so a click lost to that shift is retried and a landed one
      // is never sent twice.
      await expect(async () => {
        if (new URL(page.url()).pathname === '/') {
          await allLists.click({ timeout: 2_000 });
        }
        await expect(page).toHaveURL(/\/tasks$/, { timeout: 3_000 });
      }).toPass({ timeout: 15_000 });
      await expect(
        page.getByRole('heading', { level: 1, name: 'Tasks' })
      ).toBeVisible();

      await newListButton(page).click();
      const form = page.getByRole('dialog', { name: 'New list' });
      await expect(form).toBeVisible();
      await form.getByRole('textbox', { name: 'Name' }).fill(name);
      await form.getByRole('searchbox', { name: 'Search icons' }).fill('tent');
      await form
        .getByRole('radiogroup', { name: 'Icon' })
        .getByRole('radio', { name: 'Tent', exact: true })
        .click();
      const created = page.waitForResponse(
        response =>
          response.request().method() === 'POST' &&
          new URL(response.url()).pathname === '/api/task-lists'
      );
      await form.getByRole('button', { name: 'Create list' }).click();
      const response = await created;
      expect(response.status()).toBe(201);
      const listId = ((await response.json()) as { data: { id: string } }).data
        .id;
      data.trackTaskList(listId);

      await expect(page).toHaveURL(new RegExp(`/tasks/${listId}$`));
      await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();

      await page
        .getByRole('navigation', { name: 'Breadcrumb' })
        .getByRole('link', { name: 'Tasks' })
        .click();
      await expect(page).toHaveURL(/\/tasks$/);
      const card = listCard(page, listId);
      await waitForCardsReady(page, card);
      await expect(card.getByRole('heading', { level: 2 })).toHaveText(name);
      await expect(card.getByTestId('task-list-card-icon')).toBeVisible();
      await expect(card.getByText('0 open')).toBeVisible();
      await expect(card.getByText('No open tasks')).toBeVisible();
    });

    test('previews the first three open tasks and links to the rest', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('House'), {
        icon: 'house',
      });
      const texts = ['Gutters', 'Plumber', 'Fence', 'Garden'].map(unique);
      for (const text of texts) {
        await data.createListTask({ taskListId: list.id, text });
      }

      await gotoTasksOverview(page);
      const card = listCard(page, list.id);
      await waitForCardsReady(page, card);

      await expect(cardTaskTexts(card)).toHaveText(texts.slice(0, 3));
      await expect(card.getByText('4 open')).toBeVisible();
      await expect(listLinkCard(page, list.id)).toBeHidden();

      await card
        .getByRole('link', { name: `1 more task on ${list.name}` })
        .click();
      await expect(page).toHaveURL(new RegExp(`/tasks/${list.id}$`));

      await gotoTasksOverview(page);
      await waitForCardsReady(page, card);
      await card.getByRole('link', { name: list.name, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(`/tasks/${list.id}$`));
    });

    test('completes a task in place, bringing the next one into view', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Errands'));
      const texts = ['Post', 'Bank', 'Chemist', 'Library'].map(unique);
      for (const text of texts) {
        await data.createListTask({ taskListId: list.id, text });
      }

      await gotoTasksOverview(page);
      const card = listCard(page, list.id);
      await waitForCardsReady(page, card);

      await completeTask(page, texts[1], card);

      await expect(cardTaskTexts(card)).toHaveText([
        texts[0],
        texts[2],
        texts[3],
      ]);
      await expect(card.getByText('3 open')).toBeVisible();

      await page.reload();
      await waitForCardsReady(page, card);
      await expect(cardTaskTexts(card)).toHaveText([
        texts[0],
        texts[2],
        texts[3],
      ]);
    });

    test('ticks a preview by keyboard and keeps focus in the card', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Packing'));
      const texts = ['Tent', 'Stove', 'Torch'].map(unique);
      for (const text of texts) {
        await data.createListTask({ taskListId: list.id, text });
      }

      await gotoTasksOverview(page);
      const card = listCard(page, list.id);
      await waitForCardsReady(page, card);
      const first = taskCheckbox(page, texts[0], card);

      await expect(async () => {
        const stillOpen =
          (await first.count()) > 0 &&
          (await first.getAttribute('aria-checked')) === 'false';
        if (stillOpen) {
          await first.focus({ timeout: 2_000 });
          await page.keyboard.press('Space');
        }
        await expect(first).toBeHidden({ timeout: 3_000 });
      }).toPass({ timeout: 15_000 });

      await expect(taskCheckbox(page, texts[1], card)).toBeFocused();
    });
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('rows say what is next and go to the list, with nothing to tick', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const house = await data.createTaskList(unique('House'), {
        icon: 'house',
      });
      // No write makes a task due in the past, so the first task is made due
      // in a future journal and the journal is then moved back.
      const journal = await data.createFutureJournal({
        title: 'Inspection',
        daysAhead: 2,
      });
      await data.createListTask({
        taskListId: house.id,
        text: unique('Gutters'),
        dueJournalId: journal.id,
      });
      expect((await data.moveJournalToPast(journal.id, 2)).status()).toBe(200);
      const garden = unique('Water the garden');
      const gardenDay = utcIsoDate(5);
      await data.createListTask({
        taskListId: house.id,
        text: garden,
        dueDate: gardenDay,
      });
      const groceries = await data.createTaskList(unique('Groceries'));
      const items = ['Oat milk', 'Coffee beans', 'Bread', 'Eggs'].map(unique);
      for (const text of items) {
        await data.createListTask({ taskListId: groceries.id, text });
      }

      await gotoTasksOverview(page);

      const houseRow = listLinkCard(page, house.id);
      await waitForCardsReady(page, houseRow);
      await expect(houseRow.getByText('1 overdue')).toBeVisible();
      await expect(
        houseRow.getByText(`Next: ${garden} · ${shortWeekdayDate(gardenDay)}`)
      ).toBeVisible();
      await expect(
        listLinkCard(page, groceries.id).getByText(
          `${items.slice(0, 3).join(', ')}…`
        )
      ).toBeVisible();
      await expect(listCard(page, house.id)).toBeHidden();
      await expect(page.getByRole('checkbox')).toHaveCount(0);

      await houseRow.click();
      await expect(page).toHaveURL(new RegExp(`/tasks/${house.id}$`));
    });

    test('fits the width, with 44px targets in and out of it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(
        unique('Averyveryverylongunbrokenlistnamethatmustwrap')
      );
      await data.createListTask({
        taskListId: list.id,
        text: unique('Anequallylongunbrokentasktextthatthenotemusttruncate'),
      });

      await gotoTasksOverview(page);
      const row = listLinkCard(page, list.id);
      await waitForCardsReady(page, row);
      await expect(row.getByText(/^Anequally/)).toBeVisible();
      await expectNoHorizontalScroll(page);
      await expectTouchTarget(row);
      expect((await row.boundingBox())!.height).toBeGreaterThanOrEqual(72);

      await expectTouchTarget(newListButton(page));
      await newListButton(page).click();
      await expect(
        page.getByRole('dialog', { name: 'New list' })
      ).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(page.getByRole('dialog', { name: 'New list' })).toBeHidden();
      await expect(newListButton(page)).toBeFocused();

      await row.click();
      await expect(page).toHaveURL(new RegExp(`/tasks/${list.id}$`));
      await expectTouchTarget(
        page
          .getByRole('navigation', { name: 'Breadcrumb' })
          .getByRole('link', { name: 'Tasks' })
      );

      await page.goto('/');
      await expect(page.getByTestId('home-dashboard-ready')).toBeVisible();
      await expectTouchTarget(
        page.getByTestId('tasks-card').getByRole('link', { name: 'All lists' })
      );
    });

    test('invites the first list when there are none', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      // The shared e2e user always has other tests' lists, so the active
      // listing is answered empty.
      const empty = { data: [] } satisfies TaskListsResponse;
      testCleanup(async () => {
        await page.unrouteAll({ behavior: 'ignoreErrors' });
      });
      await page.route(
        url =>
          url.pathname === '/api/task-lists' &&
          url.searchParams.get('archived') === 'active',
        route => route.fulfill({ json: empty })
      );

      await page.goto('/tasks');
      await expect(page.getByText('No lists yet')).toBeVisible();
      await expectNoHorizontalScroll(page);
      const invite = page.getByRole('button', {
        name: 'Create your first list',
      });
      await expectTouchTarget(invite);
      await expect(newListButton(page)).toHaveCount(0);

      await invite.click();
      await expect(
        page.getByRole('dialog', { name: 'New list' })
      ).toBeVisible();
    });
  });
});

/**
 * The task details panel, opened from a list task's row.
 *
 * Days are whole UTC days well ahead of today: the E2E user has no timezone,
 * so the server's "today" is UTC's, and a day near midnight could be refused.
 */
/**
 * A task on a new list that may leave it: created in one journal and due in
 * another a week ahead, then moved onto the list.
 */
async function seedRemovableListTask(data: TestDataManager) {
  const list = await data.createTaskList(unique('Hut trip'));
  const [creating, due] = await data.createTaskAnchorJournals(unique('Remove'));
  const task = await data.createTask({
    creatingJournalId: creating.id,
    dueJournalId: due.id,
    text: unique('Book the hut'),
  });
  await data.moveTaskToList(task.id, list.id);
  return { list, due, task };
}

test.describe('Task details', () => {
  const tenDaysAhead = () => utcDayOffset(10).slice(0, 10);

  /** A contact only `term` finds, searchable before it is returned. */
  async function searchableContact(
    page: Page,
    data: TestDataManager,
    firstName: string
  ): Promise<{ contact: TestContact; term: string; name: string }> {
    const term = `Tsk${crypto.randomUUID().slice(0, 8)}`;
    const contact = await data.createContact({
      firstName,
      lastName: term,
      exactName: true,
    });
    const name = `${firstName} ${term}`;
    await waitForContactSearchIndexing(page, term, name);
    return { contact, term, name };
  }

  function taskRow(page: Page, taskId: string): Locator {
    return openTasksRegion(page).getByTestId(`task-row-${taskId}`);
  }

  async function expectDetailsShown(row: Locator, day: string): Promise<void> {
    await expect(
      row.getByTestId('task-row-due-date').locator('time')
    ).toHaveAttribute('datetime', day);
    await expect(row.getByRole('img', { name: 'Flagged' })).toBeVisible();
    await expect(row.getByTestId('task-row-icon')).toHaveText('Tent icon');
  }

  test('sets a due day, the flag and an icon, kept after a reload', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Hut trip'));
    const task = await data.createListTask({
      taskListId: list.id,
      text: unique('Pack the tent'),
    });
    const day = tenDaysAhead();

    await gotoTaskList(page, list.id);
    const panel = await openTaskDetails(
      page,
      taskDetailsTrigger(page, task.text)
    );
    await panel.getByRole('button', { name: 'On a date' }).click();
    await panel.getByLabel('Due date').fill(day);
    await panel.getByRole('switch', { name: 'Flag' }).click();
    await panel.getByRole('radio', { name: 'Tent' }).click();
    await submitTaskDetails(page);

    await expectDetailsShown(taskRow(page, task.id), day);
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([task.text]);
    await expectDetailsShown(taskRow(page, task.id), day);
  });

  test('swaps a task’s contact, kept after a reload', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Hut trip'));
    const task = await data.createListTask({
      taskListId: list.id,
      text: unique('Return the harness'),
    });
    const ana = await searchableContact(page, data, 'Ana');
    const ben = await searchableContact(page, data, 'Ben');
    await data.linkTaskToContact(task.id, ana.contact.id);

    await gotoTaskList(page, list.id);
    const trigger = taskDetailsTrigger(page, task.text);
    let panel = await openTaskDetails(page, trigger);
    await panel.getByRole('button', { name: `Remove ${ana.name}` }).click();
    await chooseTaskContact(page, panel, ben.term, ben.name);
    await submitTaskDetails(page, 'Save', ['unlink', 'link']);

    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([task.text]);
    panel = await openTaskDetails(page, trigger);
    await expect(
      panel.getByRole('button', { name: /^Remove / })
    ).toHaveAccessibleName(`Remove ${ben.name}`);
  });

  test('reads the task’s history over its panel, keeping its edits', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Hut trip'));
    const task = await data.createListTask({
      taskListId: list.id,
      text: unique('Pack the stove'),
    });
    await data.setTaskFlagAndIcon(task.id, { flagged: true, icon: null });
    await waitForHistoryEntry(
      page.request,
      `/api/tasks/${task.id}/history`,
      attrs => attrs.field_name === 'flagged'
    );

    await gotoTaskList(page, list.id);
    const panel = await openTaskDetails(
      page,
      taskDetailsTrigger(page, task.text)
    );
    await panel.getByRole('radio', { name: 'Tent' }).click();
    const dialog = await openTaskHistory(page, task.text);
    await expect(
      dialog.locator('[data-testid^="activity-item-"]').filter({
        hasText: 'Flagged',
      })
    ).toHaveCount(1);

    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(panel).toBeVisible();
    await expect(taskHistoryTrigger(page)).toBeFocused();
    await expect(panel.getByRole('radio', { name: 'Tent' })).toBeChecked();
  });

  test('moves a dated task into a journal, then leaves it undated', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Club'));
    const journal = await data.createFutureJournal({
      title: unique('Club night'),
      exactTitle: true,
      daysAhead: 12,
    });
    const task = await data.createListTask({
      taskListId: list.id,
      text: unique('Bring the projector'),
      dueDate: tenDaysAhead(),
    });

    await gotoTaskList(page, list.id);
    const trigger = taskDetailsTrigger(page, task.text);
    let panel = await openTaskDetails(page, trigger);
    await panel.getByRole('button', { name: 'In a journal' }).click();
    await chooseDueJournal(panel, journal);
    await submitTaskDetails(page);

    const row = taskRow(page, task.id);
    await expect(row.getByTestId('task-row-due-journal')).toContainText(
      journal.title
    );
    await expect(row.getByTestId('task-row-due-date')).toHaveCount(0);

    panel = await openTaskDetails(page, trigger);
    await expect(panel.getByText(/^Currently due in/)).toContainText(
      journal.title
    );
    await panel.getByRole('button', { name: 'No date' }).click();
    await submitTaskDetails(page);

    await expect(row.getByTestId('task-row-due-journal')).toHaveCount(0);
    await page.reload();
    await expect(taskRow(page, task.id)).toBeVisible();
    await expect(
      taskRow(page, task.id).getByTestId('task-row-due-journal')
    ).toHaveCount(0);
    await expect(
      taskRow(page, task.id).getByTestId('task-row-due-date')
    ).toHaveCount(0);
  });

  test('moves a task to the bottom of another list', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const shed = await data.createTaskList(unique('Shed'));
    const garden = await data.createTaskList(unique('Garden'));
    const waiting = await data.createListTask({
      taskListId: garden.id,
      text: unique('Prune the roses'),
    });
    const task = await data.createListTask({
      taskListId: shed.id,
      text: unique('Oil the shears'),
    });

    await gotoTaskList(page, shed.id);
    const panel = await openTaskDetails(
      page,
      taskDetailsTrigger(page, task.text)
    );
    await chooseTaskDetailsList(page, panel, garden.name);
    await submitTaskDetails(page, 'Save', ['move']);

    await expect(openTaskTexts(page)).toHaveCount(0);
    await gotoTaskList(page, garden.id);
    await expect(openTaskTexts(page)).toHaveText([waiting.text, task.text]);
    await page.reload();
    await expect(openTaskTexts(page)).toHaveText([waiting.text, task.text]);
  });

  test('takes a task off its list, warning first that it will lapse', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const { list, due, task } = await seedRemovableListTask(data);
    const moved = await data.moveJournalToPast(due.id, 3);
    expect(moved.status()).toBe(200);

    await gotoTaskList(page, list.id);
    await expect(
      taskRow(page, task.id).getByTestId('task-row-overdue')
    ).toBeVisible();
    const panel = await openTaskDetails(
      page,
      taskDetailsTrigger(page, task.text)
    );
    await chooseTaskDetailsList(page, panel, 'No list (journal task)');
    const confirm = await saveForRemoval(page, panel);
    await expect(confirm).toContainText(
      'It will be lapsed as soon as it leaves the list.'
    );
    await confirm.getByRole('button', { name: 'Keep on list' }).click();
    await expect(confirm).toBeHidden();
    await expect(panel).toBeVisible();

    await saveForRemoval(page, panel);
    await confirmRemoveFromList(page);

    await expect(openTaskTexts(page)).toHaveCount(0);
    await page.goto(`/journals/${due.id}`);
    await expect(
      page
        .getByTestId('journal-tasks-group-due')
        .getByTestId(`journal-task-${task.id}`)
        .getByTestId('journal-task-lapsed')
    ).toHaveText('Lapsed · date passed');
  });

  test('cancels a task, which then waits under Completed', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Errands'));
    const task = await data.createListTask({
      taskListId: list.id,
      text: unique('Return the drill'),
    });
    const next = await data.createListTask({
      taskListId: list.id,
      text: unique('Post the parcel'),
    });

    await gotoTaskList(page, list.id);
    await openTaskDetails(page, taskDetailsTrigger(page, task.text));
    await submitTaskDetails(page, 'Cancel task');

    await expect(taskCheckbox(page, task.text)).toBeHidden();
    await expect(taskCheckbox(page, next.text)).toBeFocused();
    await expandCompleted(page, 1);
    const closed = completedRegion(page).getByTestId(`task-row-${task.id}`);
    await expect(closed).toContainText(task.text);
    await expect(closed).toContainText('Cancelled');
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('fits without sideways scroll and keeps 44px targets', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Shed'));
      const day = tenDaysAhead();
      const task = await data.createListTask({
        taskListId: list.id,
        text: `${'Supercalifragilisticexpialidocious'.repeat(3)}${crypto.randomUUID().slice(0, 8)}`,
        dueDate: day,
      });

      await gotoTaskList(page, list.id);
      const trigger = taskDetailsTrigger(page, task.text);
      await expectTouchTarget(trigger);
      const panel = await openTaskDetails(page, trigger);
      await expect(panel.getByLabel('Due date')).toHaveValue(day);

      await expectNoHorizontalScroll(page);
      await expectTouchTarget(panel.getByRole('button', { name: 'Close' }));
      for (const kind of ['No date', 'On a date', 'In a journal']) {
        await expectTouchTarget(panel.getByRole('button', { name: kind }));
      }
      await expectTouchHitArea(panel.getByRole('switch', { name: 'Flag' }));
      await expectTouchTarget(panel.getByRole('button', { name: 'Save' }));
      await expectTouchTarget(
        panel.getByRole('button', { name: 'Cancel task' })
      );
      await expectTouchTarget(panel.getByRole('combobox', { name: 'List' }));
    });

    test('opens the task’s history without sideways scroll', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Shed'));
      const task = await data.createListTask({
        taskListId: list.id,
        text: `${'Supercalifragilisticexpialidocious'.repeat(3)}${crypto.randomUUID().slice(0, 8)}`,
      });
      await waitForHistoryEntry(
        page.request,
        `/api/tasks/${task.id}/history`,
        attrs => attrs.field_name === '__created__'
      );

      await gotoTaskList(page, list.id);
      await openTaskDetails(page, taskDetailsTrigger(page, task.text));
      await expectTouchTarget(taskHistoryTrigger(page));
      const dialog = await openTaskHistory(page, task.text);
      await expect(
        dialog.locator('[data-testid^="activity-item-"]')
      ).toHaveCount(1);
      await expectNoHorizontalScroll(page);
      expect(
        await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)
      ).toBe(true);
      await expectTouchTarget(dialog.getByRole('button', { name: 'Close' }));
    });

    test('keeps 44px targets on a task’s contacts', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Shed'));
      const task = await data.createListTask({
        taskListId: list.id,
        text: unique('Return the ladder'),
      });
      const contact = await data.createContact({
        firstName: 'Bartholomew',
        lastName: `Featherstonehaugh${crypto.randomUUID().slice(0, 8)}`,
        exactName: true,
      });
      await data.linkTaskToContact(task.id, contact.id);

      await gotoTaskList(page, list.id);
      const panel = await openTaskDetails(
        page,
        taskDetailsTrigger(page, task.text)
      );

      await expectNoHorizontalScroll(page);
      await expectTouchHitArea(
        panel.getByRole('button', {
          name: `Remove ${contact.firstName} ${contact.lastName}`,
        })
      );
      await expectTouchTarget(taskContactSearch(panel));
    });

    test('asks before taking a task off its list, without sideways scroll', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { list, task } = await seedRemovableListTask(data);

      await gotoTaskList(page, list.id);
      const panel = await openTaskDetails(
        page,
        taskDetailsTrigger(page, task.text)
      );
      await chooseTaskDetailsList(page, panel, 'No list (journal task)');
      const confirm = await saveForRemoval(page, panel);
      await expect(confirm).not.toContainText('lapsed');

      await expectNoHorizontalScroll(page);
      await expectTouchTarget(
        confirm.getByRole('button', { name: 'Keep on list' })
      );
      await expectTouchTarget(
        confirm.getByRole('button', { name: 'Remove from list' })
      );
      await confirm.getByRole('button', { name: 'Keep on list' }).click();
      await expect(confirm).toBeHidden();
    });
  });
});

test.describe('Sidebar Tasks section', () => {
  test.describe('on a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test('shows no lists, and asks for none, until someone signs in', async ({
      unauthenticatedPage: page,
    }) => {
      const listingReads: string[] = [];
      page.on('request', request => {
        if (new URL(request.url()).pathname === '/api/task-lists') {
          listingReads.push(request.url());
        }
      });

      // AuthGuard redirects only once the session check has settled.
      await page.goto('/tasks');
      await expect(page).toHaveURL(/\/auth\/login/);
      await expect(
        page.getByRole('heading', { name: 'Welcome Back' })
      ).toBeVisible();

      const section = sidebarTasksSection(desktopSidebar(page));
      await expect(
        section.getByRole('link', { name: 'All lists', exact: true })
      ).toBeVisible();
      await expect(
        section.getByRole('list', { name: 'Task lists' })
      ).toHaveCount(0);
      expect(listingReads).toEqual([]);
    });

    test('lists each list in order with its icon and count, and goes to it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const house = await data.createTaskList(unique('House'), {
        icon: 'house',
      });
      const groceries = await data.createTaskList(unique('Groceries'));
      for (const text of ['Gutters', 'Fence'].map(unique)) {
        await data.createListTask({ taskListId: house.id, text });
      }

      await page.goto('/journals');
      await waitForSidebarSettled(desktopSidebar(page));
      const section = sidebarTasksSection(desktopSidebar(page));
      const houseLink = sidebarListLink(section, house.name);
      const groceriesLink = sidebarListLink(section, groceries.name);
      await expect(houseLink).toHaveAttribute('href', `/tasks/${house.id}`);
      await expect(houseLink).toHaveAccessibleDescription('2 open');
      await expect(
        houseLink.getByTestId('sidebar-task-list-icon').locator('svg')
      ).toBeVisible();
      await expect(groceriesLink).toHaveAccessibleDescription('0 open');

      // Lists are created at the end of the user's order, so House is first.
      const hrefs = await Promise.all(
        (await section.getByRole('link').all()).map(link =>
          link.getAttribute('href')
        )
      );
      expect(hrefs.indexOf(`/tasks/${house.id}`)).toBeLessThan(
        hrefs.indexOf(`/tasks/${groceries.id}`)
      );
      expect(hrefs[0]).toBe('/tasks');

      await groceriesLink.click();
      await expect(page).toHaveURL(new RegExp(`/tasks/${groceries.id}$`));
      await expect(groceriesLink).toHaveAttribute('aria-current', 'page');
      await expect(houseLink).not.toHaveAttribute('aria-current');

      const allLists = section.getByRole('link', { name: 'All lists' });
      await allLists.click();
      await expect(page).toHaveURL(/\/tasks$/);
      await expect(allLists).toHaveAttribute('aria-current', 'page');
      await expect(groceriesLink).not.toHaveAttribute('aria-current');
    });

    test('marks All lists on the archived lists page, reached from it', async ({
      authenticatedPage: page,
    }) => {
      await page.goto('/tasks/archived');
      await expect(
        page.getByRole('heading', { level: 1, name: 'Archived lists' })
      ).toBeVisible();

      await expect(
        sidebarTasksSection(desktopSidebar(page)).getByRole('link', {
          name: 'All lists',
          exact: true,
        })
      ).toHaveAttribute('aria-current', 'page');
    });

    test("follows a task ticked off on the list's page", async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Errands'));
      const texts = ['Post office', 'Bank'].map(unique);
      for (const text of texts) {
        await data.createListTask({ taskListId: list.id, text });
      }

      await gotoTaskList(page, list.id);
      const entry = sidebarListLink(
        sidebarTasksSection(desktopSidebar(page)),
        list.name
      );
      await expect(entry).toHaveAccessibleDescription('2 open');

      await completeTask(page, texts[0]);

      await expect(entry).toHaveAccessibleDescription('1 open');
    });

    test('creates a list from New list and goes to it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const name = unique('Camping');

      await page.goto('/journals');
      await waitForSidebarSettled(desktopSidebar(page));
      const section = sidebarTasksSection(desktopSidebar(page));
      const listId = await createListFromSidebar(page, data, section, name);

      await expect(page).toHaveURL(new RegExp(`/tasks/${listId}$`));
      await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();
      await expect(sidebarListLink(section, name)).toHaveAttribute(
        'aria-current',
        'page'
      );
    });
  });
});

test.describe('Deleting a list from its header', () => {
  function deleteDialog(page: Page, name: string): Locator {
    return page.getByRole('alertdialog', { name: `Delete “${name}”?` });
  }

  async function openDelete(page: Page, name: string): Promise<Locator> {
    const menu = await openListActions(page);
    await menu.getByRole('menuitem', { name: 'Delete…' }).click();
    await expect(page.locator('[role="menu"]')).toHaveCount(0);
    const dialog = deleteDialog(page, name);
    await expect(dialog).toBeVisible();
    return dialog;
  }

  /** A fresh list named `name`, cleaned up after the test, and its manager. */
  async function seedList(
    page: Page,
    testCleanup: (cleanupFn: () => Promise<void>) => void,
    name: string
  ) {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    return { data, list: await data.createTaskList(unique(name)) };
  }

  test.describe('on a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test('asks first, and leaves for the overview once the list is gone', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { data, list } = await seedList(page, testCleanup, 'Shoebox');
      // Keeps the overview's lists showing once Shoebox has gone.
      const kept = await data.createTaskList(unique('Drawer'));
      const section = sidebarTasksSection(desktopSidebar(page));

      await gotoTaskList(page, list.id);
      const cancelled = await openDelete(page, list.name);
      await cancelled.getByRole('button', { name: 'Cancel' }).click();
      await expect(cancelled).toHaveCount(0);
      await expect(listActionsTrigger(page)).toBeFocused();
      await expect(sidebarListLink(section, list.name)).toBeVisible();

      const dialog = await openDelete(page, list.name);
      // The page left must never re-read the list or say it is not found.
      const listReads: string[] = [];
      page.on('request', request => {
        const { pathname } = new URL(request.url());
        if (
          request.method() === 'GET' &&
          pathname === `/api/task-lists/${list.id}`
        ) {
          listReads.push(pathname);
        }
      });
      await page.evaluate(() => {
        const seen = { notFound: false };
        (window as unknown as { __notFound: typeof seen }).__notFound = seen;
        new MutationObserver(() => {
          if (document.body.textContent?.includes('List not found')) {
            seen.notFound = true;
          }
        }).observe(document.body, { childList: true, subtree: true });
      });
      const deleted = page.waitForResponse(
        response =>
          response.request().method() === 'DELETE' &&
          new URL(response.url()).pathname === `/api/task-lists/${list.id}`
      );
      await dialog.getByRole('button', { name: 'Delete list' }).click();

      expect((await deleted).status()).toBe(204);
      await expect(page).toHaveURL(/\/tasks$/);
      await expect(listCard(page, kept.id)).toBeVisible();
      await expect(listCard(page, list.id)).toHaveCount(0);
      await expect(sidebarListLink(section, list.name)).toHaveCount(0);
      expect(
        await page.evaluate(
          () =>
            (window as unknown as { __notFound: { notFound: boolean } })
              .__notFound.notFound
        )
      ).toBe(false);
      expect(listReads).toEqual([]);
    });
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('fits the confirmation, with 44px buttons', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { list } = await seedList(
        page,
        testCleanup,
        'Supercalifragilisticexpialidocious'.repeat(3)
      );

      await gotoTaskList(page, list.id);
      const dialog = await openDelete(page, list.name);
      const heading = dialog.getByRole('heading');
      await expect(heading).toHaveText(`Delete “${list.name}”?`);

      await expectNoHorizontalScroll(page);
      // The dialog is fixed, so the page cannot show its overflow: its
      // content must wrap the long name rather than outgrow it.
      await expect
        .poll(() =>
          dialog.evaluate(element => element.scrollWidth <= element.clientWidth)
        )
        .toBe(true);
      await expectTouchTarget(dialog.getByRole('button', { name: 'Cancel' }), {
        retry: true,
      });
      await expectTouchTarget(
        dialog.getByRole('button', { name: 'Delete list' }),
        { retry: true }
      );
    });
  });
});

test.describe('Archived lists', () => {
  /** A list with one open and one done task, archived through the API. */
  async function seedArchivedList(data: TestDataManager, name: string) {
    const list = await data.createTaskList(unique(name));
    const open = await data.createListTask({
      taskListId: list.id,
      text: unique('Sand the deck'),
    });
    const done = await data.createListTask({
      taskListId: list.id,
      text: unique('Buy the oil'),
    });
    await data.setTaskStatus(done.id, 'done');
    const { archivedAt } = await data.archiveTaskList(list.id);
    return { list, open, done, archivedAt };
  }

  test.describe('the list page', () => {
    test('opens an archived list read-only, saying why', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { list, open, done } = await seedArchivedList(data, 'Deck');

      await gotoTaskList(page, list.id);

      await expect(archivedNotice(page)).toContainText(
        'This list is read-only until you unarchive it.'
      );
      // Its history stays readable; nothing else in the menu is offered.
      const menu = await openListActions(page);
      await expect(menu.getByRole('menuitem')).toHaveText(['History']);
      await page.keyboard.press('Escape');
      await expect(page.locator('[role="menu"]')).toHaveCount(0);
      await expect(addTaskRow(page)).toHaveCount(0);
      await expect(taskCheckbox(page, open.text)).toBeDisabled();
      await expect(taskTextButton(page, open.text)).toHaveCount(0);
      await expect(taskDetailsTrigger(page, open.text)).toHaveCount(0);
      await expandCompleted(page, 1);
      await expect(completedTaskCheckbox(page, done.text)).toBeDisabled();
    });

    test('becomes editable again once unarchived from its page', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { list, open } = await seedArchivedList(data, 'Shed');
      const added = unique('Oil the hinges');

      await gotoTaskList(page, list.id);
      await unarchiveFromNotice(page);

      await expect(listActionsTrigger(page)).toBeVisible();
      await addTask(page, added);
      await completeTask(page, open.text);

      await page.reload();
      await expect(openTasksRegion(page)).toBeVisible();
      await expect(archivedNotice(page)).toHaveCount(0);
      await expect(openTaskTexts(page)).toHaveText([added]);
    });

    test.describe('on a desktop', () => {
      test.use({ viewport: { width: 1280, height: 800 } });

      test('archives from the header, then unarchives from the notice', async ({
        authenticatedPage: page,
        testCleanup,
      }) => {
        const data = new TestDataManager(page);
        testCleanup(async () => await data.cleanup());
        const list = await data.createTaskList(unique('Garage'));
        // Keeps the overview's lists showing once Garage has left them.
        const kept = await data.createTaskList(unique('Pantry'));
        const section = sidebarTasksSection(desktopSidebar(page));

        await gotoTaskList(page, list.id);
        await expect(sidebarListLink(section, list.name)).toBeVisible();
        const menu = await openListActions(page);
        await menu.getByRole('menuitem', { name: 'Archive' }).click();
        await expect(page.locator('[role="menu"]')).toHaveCount(0);

        await expect(archivedNotice(page)).toBeVisible();
        await expect(addTaskRow(page)).toHaveCount(0);
        await expect(
          (await openListActions(page)).getByRole('menuitem')
        ).toHaveText(['History']);
        await page.keyboard.press('Escape');
        await expect(page.locator('[role="menu"]')).toHaveCount(0);
        await expect(sidebarListLink(section, list.name)).toHaveCount(0);

        await gotoTasksOverview(page);
        await expect(listCard(page, kept.id)).toBeVisible();
        await expect(listCard(page, list.id)).toHaveCount(0);

        await gotoTaskList(page, list.id);
        await unarchiveFromNotice(page);
        await expect(sidebarListLink(section, list.name)).toBeVisible();
      });
    });

    test.describe('on a phone', () => {
      test.use({ viewport: { width: 390, height: 844 } });

      test('fits the header menu with Archive in it', async ({
        authenticatedPage: page,
        testCleanup,
      }) => {
        const data = new TestDataManager(page);
        testCleanup(async () => await data.cleanup());
        const list = await data.createTaskList(unique('Attic'));

        await gotoTaskList(page, list.id);
        const menu = await openListActions(page);
        const archive = menu.getByRole('menuitem', { name: 'Archive' });
        await expect(archive).toBeVisible();

        await expectNoHorizontalScroll(page);
        await expectTouchTarget(archive, { retry: true });
      });

      test('fits the read-only page and keeps Unarchive a 44px target', async ({
        authenticatedPage: page,
        testCleanup,
      }) => {
        const data = new TestDataManager(page);
        testCleanup(async () => await data.cleanup());
        const longWord = 'Supercalifragilisticexpialidocious'.repeat(3);
        const { list } = await seedArchivedList(data, longWord);

        await gotoTaskList(page, list.id);
        await expect(archivedNotice(page)).toBeVisible();

        await expectNoHorizontalScroll(page);
        await expectTouchTarget(
          archivedNotice(page).getByRole('button', { name: 'Unarchive' })
        );
      });
    });
  });

  test.describe('the archived lists page', () => {
    /** The month heading and day a list archived now reads under, in UTC: the e2e user has no timezone. */
    function archivedOn(archivedAt: string) {
      const instant = new Date(archivedAt);
      const format = (options: Intl.DateTimeFormatOptions) =>
        new Intl.DateTimeFormat('en-AU', {
          ...options,
          timeZone: 'UTC',
        }).format(instant);
      return {
        month: format({ month: 'long', year: 'numeric' }),
        day: format({ day: 'numeric', month: 'short' }),
      };
    }

    test('is reached from an archived list, and opens it read-only', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { list, archivedAt } = await seedArchivedList(data, 'Porch');
      const { month, day } = archivedOn(archivedAt);

      await gotoTaskList(page, list.id);
      await page
        .getByRole('navigation', { name: 'Breadcrumb' })
        .getByRole('link', { name: 'Archived lists' })
        .click();
      await expect(page).toHaveURL(/\/tasks\/archived$/);
      await expect(archivedListsHeading(page)).toBeVisible();
      await filterArchivedLists(page, list.name);

      const row = page
        .getByRole('region', { name: month })
        .locator(`li[data-list-id="${list.id}"]`);
      await expect(row).toContainText(`Archived ${day} · 1 task still open`);
      await row.getByRole('link', { name: list.name }).click();
      await expect(page).toHaveURL(new RegExp(`/tasks/${list.id}$`));
      await expect(archivedNotice(page)).toBeVisible();
    });

    test('filters the archived lists by name', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const prefix = unique('Filter');
      const garage = await data.createTaskList(`${prefix} garage`);
      const attic = await data.createTaskList(`${prefix} attic`);
      await data.archiveTaskList(garage.id);
      await data.archiveTaskList(attic.id);

      await gotoArchivedLists(page);
      await filterArchivedLists(page, prefix);
      await expect(archivedListsSummary(page)).toContainText('2 lists match.');
      await expect(archivedListRows(page)).toHaveCount(2);

      await filterArchivedLists(page, `${prefix} gar`);
      await expect(archivedListsSummary(page)).toContainText('1 list matches.');
      await expect(archivedListRows(page)).toHaveCount(1);
      await expect(archivedListRow(page, garage.id)).toBeVisible();

      await filterArchivedLists(page, `${prefix} cellar`);
      await expect(
        page.getByText(`No archived lists match “${prefix} cellar”`)
      ).toBeVisible();
    });

    test('loads the archived lists a page at a time', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const prefix = unique('Paged');
      const ids: string[] = [];
      for (let n = 1; n <= 21; n += 1) {
        const list = await data.createTaskList(`${prefix} ${n}`);
        await data.archiveTaskList(list.id);
        ids.push(list.id);
      }

      await gotoArchivedLists(page);
      await filterArchivedLists(page, prefix);
      await expect(archivedListsSummary(page)).toContainText('21 lists match.');
      await expect(archivedListRows(page)).toHaveCount(20);
      await expect(archivedListRows(page).first()).toHaveAttribute(
        'data-list-id',
        ids[20]!
      );

      await showMoreArchivedLists(page, 21);
      await expect(archivedListRows(page).last()).toHaveAttribute(
        'data-list-id',
        ids[0]!
      );
      await expect(
        page.getByRole('button', { name: /^Show \d+ more$/ })
      ).toHaveCount(0);
    });

    test('unarchives a list from the keyboard, back among the active lists', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const prefix = unique('Keys');
      const older = await data.createTaskList(`${prefix} older`);
      const newer = await data.createTaskList(`${prefix} newer`);
      await data.archiveTaskList(older.id);
      await data.archiveTaskList(newer.id);

      await gotoArchivedLists(page);
      await filterArchivedLists(page, prefix);
      await expect(archivedListRows(page)).toHaveCount(2);

      await archivedListUnarchive(page, newer.name).focus();
      await page.keyboard.press('Enter');

      await expect(archivedListRow(page, newer.id)).toHaveCount(0);
      await expect(archivedListUnarchive(page, older.name)).toBeFocused();
      await expect(archivedListsSummary(page)).toContainText('1 list matches.');

      await gotoTasksOverview(page);
      await expect(
        page
          .getByRole('list', { name: 'Lists', exact: true })
          .getByRole('link', { name: newer.name })
      ).toBeVisible();

      await gotoTaskList(page, newer.id);
      await expect(archivedNotice(page)).toHaveCount(0);
      await expect(addTaskRow(page)).toBeVisible();
    });

    test.describe('on a phone', () => {
      test.use({ viewport: { width: 390, height: 844 } });

      test('fits the page and keeps its controls 44px targets', async ({
        authenticatedPage: page,
        testCleanup,
      }) => {
        const data = new TestDataManager(page);
        testCleanup(async () => await data.cleanup());
        const longWord = 'Supercalifragilisticexpialidocious'.repeat(3);
        const { list } = await seedArchivedList(data, longWord);

        await gotoArchivedLists(page);
        await filterArchivedLists(page, list.name);
        await expect(archivedListRows(page)).toHaveCount(1);

        await expectNoHorizontalScroll(page);
        await expectTouchTarget(archivedListUnarchive(page, list.name));
        await expectTouchTarget(
          archivedListRow(page, list.id).getByRole('link', { name: list.name })
        );
        await expectTouchTarget(
          page.getByRole('searchbox', { name: 'Filter archived lists by name' })
        );
      });
    });
  });

  test.describe('the Tasks overview link', () => {
    function archivedListsLink(page: Page): Locator {
      return page.getByRole('link', { name: /^Archived lists/ });
    }

    test('leads from the Tasks overview to the archived lists', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { list } = await seedArchivedList(data, 'Loft');
      await data.createTaskList(unique('Landing'));

      await gotoTasksOverview(page);
      await waitForCardsReady(page, archivedListsLink(page));
      await archivedListsLink(page).click();

      await expect(page).toHaveURL(/\/tasks\/archived$/);
      await filterArchivedLists(page, list.name);
      await expect(archivedListRow(page, list.id)).toBeVisible();
    });

    test.describe('on a phone', () => {
      test.use({ viewport: { width: 390, height: 844 } });

      test('follows New list as a 44px row', async ({
        authenticatedPage: page,
        testCleanup,
      }) => {
        const data = new TestDataManager(page);
        testCleanup(async () => await data.cleanup());
        await data.createTaskList(unique('Hall'));

        await gotoTasksOverview(page);
        const newList = page.getByTestId('tasks-overview-new-list-phone');
        await waitForCardsReady(page, archivedListsLink(page));

        const newListBox = await newList.boundingBox();
        const linkBox = await archivedListsLink(page).boundingBox();
        expect(linkBox!.y).toBeGreaterThanOrEqual(
          newListBox!.y + newListBox!.height
        );
        await expectTouchTarget(archivedListsLink(page));
        await expectNoHorizontalScroll(page);
      });
    });
  });
});

test.describe('Reordering lists', () => {
  /**
   * The overview, opened once two lists of this test's own are ready, made one
   * after the other so `second` lands directly below `first`. Other specs'
   * lists may sit above them; only these two are compared.
   */
  async function openWithTwoLists(
    page: Page,
    testCleanup: (cleanupFn: () => Promise<void>) => void,
    cardOf: (page: Page, listId: string) => Locator
  ) {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const first = await data.createTaskList(unique('Packing'));
    const second = await data.createTaskList(unique('House'));
    await gotoTasksOverview(page);
    await waitForCardsReady(page, cardOf(page, second.id));
    return { first, second, ids: [first.id, second.id] };
  }

  /** The move a drop sends, answered. */
  function moveResponse(page: Page, listId: string) {
    return page.waitForResponse(
      response =>
        response.request().method() === 'POST' &&
        new URL(response.url()).pathname === `/api/task-lists/${listId}/move`
    );
  }

  async function expectOrderAfterReload(page: Page, ids: readonly string[]) {
    await page.reload();
    await expect(
      page.getByRole('list', { name: 'Lists', exact: true })
    ).toBeVisible();
    expect(await overviewOrderOf(page, ids)).toEqual(ids);
  }

  /**
   * Picks `list` up by keyboard and moves it one place up, the arrow pressed
   * once the pick-up is announced. On a phone the lists are one column, so
   * ArrowUp lands on the list above.
   */
  async function pickUpAndMoveUp(page: Page, name: string, to: number) {
    await reorderHandle(page, name).focus();
    await page.keyboard.press('Space');
    await expect(reorderAnnouncement(page)).toHaveText(
      new RegExp(`^Grabbed ${name}, position ${to + 1} of `)
    );
    await stepKeyboardDrag(
      page,
      'ArrowUp',
      new RegExp(`^${name}, position ${to} of \\d+\\.$`)
    );
  }

  test.describe('on a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test('moves a list by dragging its handle, and the sidebar follows', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { first, second, ids } = await openWithTwoLists(
        page,
        testCleanup,
        listCard
      );
      expect(await overviewOrderOf(page, ids)).toEqual(ids);

      const moved = moveResponse(page, first.id);
      await dragHandleOnto(
        page,
        reorderHandle(page, first.name),
        listCard(page, second.id)
      );

      expect((await moved).status()).toBe(200);
      expect(await overviewOrderOf(page, ids)).toEqual([second.id, first.id]);

      const section = sidebarTasksSection(desktopSidebar(page));
      await waitForSidebarSettled(desktopSidebar(page));
      await expect
        .poll(() => sidebarOrderOf(section, ids))
        .toEqual([second.id, first.id]);

      await expectOrderAfterReload(page, [second.id, first.id]);
    });
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('moves a list up by keyboard', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { first, second, ids } = await openWithTwoLists(
        page,
        testCleanup,
        listLinkCard
      );
      const order = await overviewOrder(page);
      const place = order.indexOf(first.id) + 1;
      const total = order.length;
      expect(order.indexOf(second.id)).toBe(place);

      await pickUpAndMoveUp(page, second.name, place);
      const moved = moveResponse(page, second.id);
      await page.keyboard.press('Space');

      expect((await moved).status()).toBe(200);
      await expect(reorderAnnouncement(page)).toHaveText(
        `Dropped ${second.name} at position ${place} of ${total}.`
      );
      await expect(reorderHandle(page, second.name)).toBeFocused();
      expect(await overviewOrderOf(page, ids)).toEqual([second.id, first.id]);
      await expectOrderAfterReload(page, [second.id, first.id]);
    });

    test('leaves the order alone when a keyboard move is cancelled', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const moves: string[] = [];
      page.on('request', request => {
        if (new URL(request.url()).pathname.endsWith('/move')) {
          moves.push(request.url());
        }
      });
      const { first, second, ids } = await openWithTwoLists(
        page,
        testCleanup,
        listLinkCard
      );
      const place = (await overviewOrder(page)).indexOf(first.id) + 1;

      await pickUpAndMoveUp(page, second.name, place);
      await page.keyboard.press('Escape');

      await expect(reorderAnnouncement(page)).toHaveText(
        new RegExp(
          `^Cancelled\\. ${second.name} is back at position ${place + 1} of `
        )
      );
      expect(await overviewOrderOf(page, ids)).toEqual(ids);
      await expectOrderAfterReload(page, ids);
      expect(moves).toEqual([]);
    });

    test('moves a list by its handle, which fits a finger', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { first, second, ids } = await openWithTwoLists(
        page,
        testCleanup,
        listLinkCard
      );
      const handle = reorderHandle(page, first.name);
      await expectTouchTarget(handle);
      await expectNoHorizontalScroll(page);

      const moved = moveResponse(page, first.id);
      await dragHandleOnto(page, handle, listLinkCard(page, second.id));

      expect((await moved).status()).toBe(200);
      expect(await overviewOrderOf(page, ids)).toEqual([second.id, first.id]);
      await expectOrderAfterReload(page, [second.id, first.id]);
    });
  });
});

test.describe('Reordering tasks', () => {
  /**
   * A list of this test's own holding three tasks, opened once they show, in
   * the order they were made.
   */
  async function openWithThreeTasks(
    page: Page,
    testCleanup: (cleanupFn: () => Promise<void>) => void,
    { longText = false }: { readonly longText?: boolean } = {}
  ) {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('House'));
    const gutters = await data.createListTask({
      taskListId: list.id,
      text: longText
        ? unique('Clean-the-gutters-and-downpipes-before-the-storm-season')
        : unique('Clean the gutters'),
    });
    const plumber = await data.createListTask({
      taskListId: list.id,
      text: unique('Book the plumber'),
    });
    const paint = await data.createListTask({
      taskListId: list.id,
      text: unique('Buy paint'),
    });
    await gotoTaskList(page, list.id);
    await expect(openTaskTexts(page)).toHaveText([
      gutters.text,
      plumber.text,
      paint.text,
    ]);
    return { list, gutters, plumber, paint };
  }

  /** The reorder a drop sends, answered. */
  function reorderResponse(page: Page, taskId: string) {
    return page.waitForResponse(
      response =>
        response.request().method() === 'POST' &&
        new URL(response.url()).pathname === `/api/tasks/${taskId}/reorder`
    );
  }

  async function expectOrderAfterReload(page: Page, texts: string[]) {
    await page.reload();
    await expect(openTasksRegion(page)).toBeVisible();
    await expect(openTaskTexts(page)).toHaveText(texts);
  }

  /** Picks `text` up by keyboard and moves it one place up. */
  async function pickUpAndMoveUp(page: Page, text: string, toPosition: number) {
    await taskReorderHandle(page, text).focus();
    await page.keyboard.press('Space');
    await expect(reorderAnnouncement(page)).toHaveText(
      new RegExp(`^Grabbed ${text}, position ${toPosition + 1} of 3\\. `)
    );
    await stepKeyboardDrag(
      page,
      'ArrowUp',
      `${text}, position ${toPosition} of 3.`
    );
  }

  test.describe('on a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test('moves a task by dragging its handle', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { gutters, plumber, paint } = await openWithThreeTasks(
        page,
        testCleanup
      );

      const reordered = reorderResponse(page, gutters.id);
      await dragHandleOnto(
        page,
        taskReorderHandle(page, gutters.text),
        openTasksRegion(page).getByTestId(`task-row-${paint.id}`)
      );

      expect((await reordered).status()).toBe(200);
      const moved = [plumber.text, paint.text, gutters.text];
      await expect(openTaskTexts(page)).toHaveText(moved);
      await expectOrderAfterReload(page, moved);
    });
  });

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('moves a task up by keyboard, keeping focus on its handle', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { gutters, plumber, paint } = await openWithThreeTasks(
        page,
        testCleanup
      );

      await pickUpAndMoveUp(page, paint.text, 2);
      const reordered = reorderResponse(page, paint.id);
      await page.keyboard.press('Space');

      expect((await reordered).status()).toBe(200);
      await expect(reorderAnnouncement(page)).toHaveText(
        `Dropped ${paint.text} at position 2 of 3.`
      );
      await expect(taskReorderHandle(page, paint.text)).toBeFocused();
      const moved = [gutters.text, paint.text, plumber.text];
      await expect(openTaskTexts(page)).toHaveText(moved);
      await expectOrderAfterReload(page, moved);
    });

    test('leaves the order alone when a keyboard move is cancelled', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const reorders: string[] = [];
      page.on('request', request => {
        if (new URL(request.url()).pathname.endsWith('/reorder')) {
          reorders.push(request.url());
        }
      });
      const { gutters, plumber, paint } = await openWithThreeTasks(
        page,
        testCleanup
      );

      await pickUpAndMoveUp(page, paint.text, 2);
      await page.keyboard.press('Escape');

      await expect(reorderAnnouncement(page)).toHaveText(
        `Cancelled. ${paint.text} is back at position 3 of 3.`
      );
      const unmoved = [gutters.text, plumber.text, paint.text];
      await expect(openTaskTexts(page)).toHaveText(unmoved);
      await expectOrderAfterReload(page, unmoved);
      expect(reorders).toEqual([]);
    });

    test('gives each task a handle that fits a finger, with no sideways scroll', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const { gutters } = await openWithThreeTasks(page, testCleanup, {
        longText: true,
      });

      const handle = taskReorderHandle(page, gutters.text);
      await expect(handle).toBeVisible();
      await expectTouchTarget(handle);
      await expectNoHorizontalScroll(page);
    });
  });
});

/**
 * A list's associated journal, as the server resolves it. The e2e user has no
 * timezone, so the journal's day is its start's UTC day.
 */
test.describe('List journal link', () => {
  function journalDay(start: string): string {
    return start.slice(0, 10);
  }

  test('links the journal from the list header', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Meeting prep'));
    const meeting = await data.createFutureJournal({
      title: 'Club meeting',
      daysAhead: 4,
    });
    await data.linkTaskListToJournal(list.id, meeting.id);

    await gotoTaskList(page, list.id);

    const link = page.getByTestId('task-list-journal');
    await expect(link).toContainText(meeting.title);
    await expect(link).toHaveAttribute('href', `/journals/${meeting.id}`);
    await expect(link.locator('time')).toHaveAttribute(
      'datetime',
      journalDay(meeting.event_date_range.start)
    );
    await link.click();
    await expect(page).toHaveURL(new RegExp(`/journals/${meeting.id}$`));
  });

  test('still links the journal from an archived list, with History its only action', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const data = new TestDataManager(page);
    testCleanup(async () => await data.cleanup());
    const list = await data.createTaskList(unique('Old trip'));
    const trip = await data.createFutureJournal({
      title: 'Hut trip',
      daysAhead: 6,
    });
    await data.linkTaskListToJournal(list.id, trip.id);
    await data.archiveTaskList(list.id);

    await gotoTaskList(page, list.id);

    await expect(archivedNotice(page)).toBeVisible();
    await expect(page.getByTestId('task-list-journal')).toContainText(
      trip.title
    );
    const menu = await openListActions(page);
    await expect(menu.getByRole('menuitem')).toHaveText(['History']);
  });

  test.describe('on the overview from a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test("links the journal from the list's card, and the sidebar notes it", async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Meeting prep'));
      const meeting = await data.createFutureJournal({
        title: 'Club meeting',
        daysAhead: 3,
      });
      await data.linkTaskListToJournal(list.id, meeting.id);
      const day = journalDay(meeting.event_date_range.start);

      await gotoTasksOverview(page);

      const wording = `${meeting.title} · ${shortWeekdayDate(day)}`;
      const card = listCard(page, list.id);
      await waitForCardsReady(page, card);
      const link = card.getByTestId('task-list-card-journal');
      await expect(link).toHaveText(wording);
      const sidebar = desktopSidebar(page);
      await waitForSidebarSettled(sidebar);
      const entry = sidebarListLink(sidebarTasksSection(sidebar), list.name);
      await expect(entry.getByTestId('sidebar-task-list-journal')).toHaveText(
        wording
      );
      await expect(entry).toHaveAccessibleDescription(`${wording}, 0 open`);
      await link.click();
      await expect(page).toHaveURL(new RegExp(`/journals/${meeting.id}$`));
    });
  });

  test.describe('on the overview from a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test("notes the journal on the list's row", async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Hut trip'));
      await data.createListTask({
        taskListId: list.id,
        text: unique('Pack the stove'),
      });
      const trip = await data.createFutureJournal({
        title: 'Feathertop hut trip',
        daysAhead: 5,
      });
      await data.linkTaskListToJournal(list.id, trip.id);
      const day = journalDay(trip.event_date_range.start);

      await gotoTasksOverview(page);

      const row = listLinkCard(page, list.id);
      await waitForCardsReady(page, row);
      await expect(
        row.getByText(`${trip.title} · ${shortWeekdayDate(day)}`)
      ).toBeVisible();
      await expectNoHorizontalScroll(page);
    });
  });

  /** The journal dialog of the list named `name`, once open. */
  function journalDialog(page: Page, name: string): Locator {
    return page.getByRole('dialog', { name: `Link “${name}” to a journal` });
  }

  /**
   * Choose `title` in the open dialog and link it, waiting for the PATCH to
   * answer and the dialog to close.
   */
  async function linkJournal(
    page: Page,
    dialog: Locator,
    listId: string,
    title: string
  ): Promise<void> {
    await expect(async () => {
      await selectJournalInCombobox(dialog, title);
      await expect(
        dialog.getByRole('button', { name: 'Link journal' })
      ).toBeEnabled({ timeout: 2_000 });
    }).toPass({ timeout: 30_000 });
    const saved = page.waitForResponse(
      response =>
        response.url().endsWith(`/api/task-lists/${listId}`) &&
        response.request().method() === 'PATCH'
    );
    await dialog.getByRole('button', { name: 'Link journal' }).click();
    expect((await saved).status()).toBe(200);
    await expect(dialog).toBeHidden();
  }

  test.describe('linked from the header on a desktop', () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test('links a journal, which stays linked across a reload', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Meeting prep'));
      const meeting = await data.createFutureJournal({
        title: 'Club meeting',
        daysAhead: 3,
      });

      await gotoTaskList(page, list.id);
      await expect(page.getByText('Not linked to a journal')).toBeVisible();
      await page.getByRole('button', { name: 'Link to a journal' }).click();
      await linkJournal(
        page,
        journalDialog(page, list.name),
        list.id,
        meeting.title
      );

      const link = page.getByTestId('task-list-journal');
      await expect(link).toContainText(meeting.title);
      await expect(
        page.getByRole('button', { name: 'Change journal' })
      ).toBeVisible();
      await page.reload();
      await expect(link).toContainText(meeting.title);
      await expect(link).toHaveAttribute('href', `/journals/${meeting.id}`);
    });

    test('changes the journal, then removes the link', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(unique('Trip'));
      const first = await data.createFutureJournal({
        title: 'Hut trip',
        daysAhead: 4,
      });
      const second = await data.createFutureJournal({
        title: 'Coast walk',
        daysAhead: 6,
      });
      await data.linkTaskListToJournal(list.id, first.id);

      await gotoTaskList(page, list.id);
      const button = page.getByRole('button', { name: 'Change journal' });
      await button.click();
      const dialog = journalDialog(page, list.name);
      await expect(
        dialog.getByTestId('task-list-journal-current')
      ).toContainText(first.title);
      await linkJournal(page, dialog, list.id, second.title);
      await expect(page.getByTestId('task-list-journal')).toContainText(
        second.title
      );

      await button.click();
      const removed = page.waitForResponse(
        response =>
          response.url().endsWith(`/api/task-lists/${list.id}`) &&
          response.request().method() === 'PATCH'
      );
      await dialog.getByRole('button', { name: 'Remove link' }).click();
      expect((await removed).status()).toBe(200);
      await expect(dialog).toBeHidden();

      await expect(page.getByText('Not linked to a journal')).toBeVisible();
      await expect(page.getByTestId('task-list-journal')).toHaveCount(0);
      await expect(
        page.getByRole('button', { name: 'Link to a journal' })
      ).toBeFocused();
    });
  });

  test.describe('linked from the menu on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('links a journal through List actions, every target 44px', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const list = await data.createTaskList(
        unique('Supercalifragilisticexpialidocious'.repeat(3))
      );
      const trip = await data.createFutureJournal({
        title: 'Feathertop hut trip',
        daysAhead: 5,
      });

      await gotoTaskList(page, list.id);
      await expect(
        page.getByRole('button', { name: 'Link to a journal' })
      ).toBeHidden();
      const menu = await openListActions(page);
      const item = menu.getByRole('menuitem', { name: 'Link to a journal…' });
      await expectTouchTarget(item, { retry: true });
      await item.click();

      const dialog = journalDialog(page, list.name);
      await expect(dialog).toBeVisible();
      await expectTouchTarget(dialog.getByRole('combobox'), { retry: true });
      await expectTouchTarget(dialog.getByRole('button', { name: 'Cancel' }), {
        retry: true,
      });
      await expectTouchTarget(
        dialog.getByRole('button', { name: 'Link journal' }),
        { retry: true }
      );
      await expectNoHorizontalScroll(page);
      await expect
        .poll(() =>
          dialog.evaluate(element => element.scrollWidth <= element.clientWidth)
        )
        .toBe(true);
      await linkJournal(page, dialog, list.id, trip.title);

      const link = page.getByTestId('task-list-journal');
      await expect(link).toContainText(trip.title);
      await expectTouchTarget(link);
      await expectNoHorizontalScroll(page);
    });
  });
});

/** The journal page's Lists card, and the Tasks card it takes tasks from. */
test.describe('Journal page lists', () => {
  function listOnJournal(page: Page, listId: string): Locator {
    return page.getByTestId(`journal-list-${listId}`);
  }

  function dueGroup(page: Page): Locator {
    return page.getByTestId('journal-tasks-group-due');
  }

  /** A list linked to an upcoming journal, with one task due in it. */
  async function linkedList(data: TestDataManager) {
    const trip = await data.createFutureJournal({
      title: 'Hut trip',
      daysAhead: 5,
    });
    const list = await data.createTaskList(unique('Packing'), { icon: 'tent' });
    const task = await data.createListTask({
      taskListId: list.id,
      text: unique('Pack the stove'),
      dueJournalId: trip.id,
    });
    await data.linkTaskListToJournal(list.id, trip.id);
    return { trip, list, task };
  }

  test.describe('from a desktop', () => {
    test.use({ viewport: { width: 1280, height: 900 } });

    test('shows a due task on its list alone, then under Due once done', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { trip, list, task } = await linkedList(data);

      await page.goto(`/journals/${trip.id}`);

      const card = listOnJournal(page, list.id);
      await expect(card.getByText('1 open · 0 done')).toBeVisible();
      await expect(
        page.getByText('Tasks on a list above are not repeated here.')
      ).toBeVisible();
      await expect(dueGroup(page)).toHaveCount(0);

      await completeTask(page, task.text, card);

      await expect(card.getByText('0 open · 1 done')).toBeVisible();
      await expect(card.getByText('No open tasks')).toBeVisible();
      await expect(dueGroup(page)).toContainText(task.text);
      await expect(
        dueGroup(page).getByRole('button', { name: 'Return to not done' })
      ).toBeVisible();
    });

    test('links an existing list, then adds a task to it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const trip = await data.createFutureJournal({
        title: 'Hut trip',
        daysAhead: 5,
      });
      const list = await data.createTaskList(unique('Packing'));
      await page.goto(`/journals/${trip.id}`);
      await expect(
        page.getByText('No lists are linked to this journal yet.')
      ).toBeVisible();

      const opener = page.getByRole('button', { name: 'Link a list' });
      await opener.click();
      const dialog = page.getByRole('dialog', { name: 'Link a list' });
      await chooseTaskDetailsList(page, dialog, list.name);
      await dialog.getByRole('button', { name: 'Link list' }).click();

      await expect(dialog).toBeHidden();
      await expect(opener).toBeFocused();
      const card = listOnJournal(page, list.id);
      await expect(card.getByText('No open tasks')).toBeVisible();

      const text = unique('Pack the tent');
      const addRow = card.getByRole('textbox', { name: /^Add a task to / });
      await addRow.fill(text);
      await addRow.press('Enter');
      await expect(taskCheckbox(page, text, card)).toBeVisible();
      await expect(addRow).toBeFocused();
      await expect(addRow).toHaveValue('');

      await page.reload();
      await expect(taskCheckbox(page, text, card)).toBeVisible();
    });

    test('creates a list linked to the journal, then unlinks it', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const trip = await data.createFutureJournal({
        title: 'Hut trip',
        daysAhead: 5,
      });
      const name = unique('Food');
      await page.goto(`/journals/${trip.id}`);

      const section = page.getByTestId('journal-lists-section');
      const listId = await createListFromButton(
        page,
        data,
        section.getByRole('button', { name: 'New list' }),
        name
      );

      const card = listOnJournal(page, listId);
      await expect(card.getByRole('heading', { name })).toBeVisible();
      await expect(
        section.getByRole('button', { name: 'New list' })
      ).toBeFocused();

      await card.getByRole('button', { name: `Actions for ${name}` }).click();
      await page
        .getByRole('menuitem', { name: 'Unlink from this journal' })
        .click();

      await expect(card).toHaveCount(0);
      await expect(
        section.getByRole('heading', { name: 'Lists' })
      ).toBeFocused();
      await page.reload();
      await expect(
        section.getByText('No lists are linked to this journal yet.')
      ).toBeVisible();
      await gotoTaskList(page, listId);
      await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
    });

    test('marks an archived list read-only until it is unarchived', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { trip, list, task } = await linkedList(data);
      await data.archiveTaskList(list.id);

      await page.goto(`/journals/${trip.id}`);

      const section = page.getByTestId('journal-lists-section');
      const row = section.getByRole('listitem').filter({ hasText: list.name });
      await expect(row.getByText('Archived', { exact: true })).toBeVisible();
      await expect(row.getByText('Read-only · 1 open')).toBeVisible();
      await expect(dueGroup(page)).toContainText(task.text);

      await row.getByRole('button', { name: `Unarchive ${list.name}` }).click();

      await expect(
        listOnJournal(page, list.id).getByText(task.text)
      ).toBeVisible();
      await expect(dueGroup(page)).toHaveCount(0);
    });
  });

  test.describe('from a phone', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('fits the screen, with targets a finger can hit', async ({
      authenticatedPage: page,
      testCleanup,
    }) => {
      const data = new TestDataManager(page);
      testCleanup(async () => await data.cleanup());
      const { trip, list, task } = await linkedList(data);
      const archived = await data.createTaskList(unique('Gear check'));
      await data.linkTaskListToJournal(archived.id, trip.id);
      await data.archiveTaskList(archived.id);

      await page.goto(`/journals/${trip.id}`);

      const card = listOnJournal(page, list.id);
      await expect(card.getByText(task.text)).toBeVisible();
      await expectTouchTarget(
        page.getByRole('button', { name: 'Link a list' })
      );
      await expectTouchTarget(card.getByRole('link', { name: 'Open list' }));
      await expectTouchTarget(
        card.getByRole('button', { name: `Actions for ${list.name}` })
      );
      await expectTouchTarget(
        page
          .getByTestId('journal-lists-section')
          .getByRole('button', { name: 'New list' })
      );
      const checkbox = taskCheckbox(page, task.text, card);
      await checkbox.scrollIntoViewIfNeeded();
      await expectTouchHitArea(checkbox);
      await expectTouchTarget(
        page.getByRole('button', { name: `Unarchive ${archived.name}` })
      );
      await expectNoHorizontalScroll(page);

      await page.getByRole('button', { name: 'Link a list' }).click();
      const linkDialog = page.getByRole('dialog', { name: 'Link a list' });
      await expectTouchTarget(linkDialog.getByRole('combobox'), {
        retry: true,
      });
      await expectTouchTarget(
        linkDialog.getByRole('button', { name: 'Cancel' }),
        { retry: true }
      );
      await expectNoHorizontalScroll(page);
      await linkDialog.getByRole('button', { name: 'Cancel' }).click();
      await expect(linkDialog).toBeHidden();

      await card
        .getByRole('button', { name: `Actions for ${list.name}` })
        .click();
      await expectTouchTarget(
        page.getByRole('menuitem', { name: 'Unlink from this journal' }),
        { retry: true }
      );
      await expectTouchTarget(page.getByRole('menuitem', { name: 'Archive' }), {
        retry: true,
      });
    });
  });
});
