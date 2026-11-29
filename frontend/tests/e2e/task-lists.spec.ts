import type { Locator, Page } from '@playwright/test';

import { TestDataManager } from './data-management';
import { test, expect } from './fixtures';
import {
  expectNoHorizontalScroll,
  expectTouchHitArea,
  expectTouchTarget,
} from './utils/phone-layout';
import {
  addTask,
  addTaskRow,
  completeTask,
  completedRegion,
  completedTaskCheckbox,
  completedTaskTexts,
  completedToggle,
  editTaskText,
  expandCompleted,
  gotoTaskList,
  listActionsTrigger,
  openListActions,
  openListForm,
  openTaskTexts,
  openTasksRegion,
  reopenTask,
  taskCheckbox,
  taskTextButton,
  taskTextEditor,
} from './utils/task-lists';

/**
 * Task lists in the web app: the list page, `/tasks/[id]`.
 *
 * Every test makes its own list and tasks through the API, with a unique
 * name, so nothing here can be satisfied by another test's data. No control
 * reaches a list page yet, so each test opens it by URL. The icon picker's own
 * browser behaviour (search, keyboard, scrolling, phone layout) is tested here,
 * in the list form it ships in.
 */

function unique(what: string): string {
  return `${what} ${crypto.randomUUID().slice(0, 8)}`;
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
    await expect(breadcrumb.getByRole('link')).toHaveCount(1);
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
