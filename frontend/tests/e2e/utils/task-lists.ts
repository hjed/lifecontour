import { expect, type Locator, type Page } from '@playwright/test';

/**
 * The list page (`/tasks/[id]`), as the task-lists specs drive it.
 *
 * The open-tasks region renders only once the list and its tasks have loaded,
 * so reaching it means the page is ready to be acted on.
 */

export function openTasksRegion(page: Page): Locator {
  return page.getByRole('region', { name: 'Open tasks' });
}

export async function gotoTaskList(page: Page, listId: string): Promise<void> {
  await page.goto(`/tasks/${listId}`);
  await expect(openTasksRegion(page)).toBeVisible();
}

export function openTaskTexts(page: Page): Locator {
  return openTasksRegion(page).getByTestId('task-row-text');
}

/** The always-present row at the foot of the open tasks that adds one. */
export function addTaskRow(page: Page): Locator {
  return openTasksRegion(page).getByRole('textbox', {
    name: /^Add a task to /,
  });
}

/**
 * Add a task through the add row and wait for it to land at the bottom.
 *
 * The row clears once the add is answered, and the task shows once the list's
 * refetch has brought it back.
 */
export async function addTask(page: Page, text: string): Promise<void> {
  const row = addTaskRow(page);
  await row.fill(text);
  await row.press('Enter');
  await expect(row).toHaveValue('');
  await expect(openTaskTexts(page).last()).toHaveText(text);
}

/** The button that opens a task's text for editing. */
export function taskTextButton(page: Page, text: string): Locator {
  return openTasksRegion(page).getByRole('button', { name: `Edit: ${text}` });
}

export function taskTextEditor(page: Page): Locator {
  return openTasksRegion(page).getByRole('textbox', { name: 'Task text' });
}

/**
 * Reword a task in place and wait for the save to be answered.
 *
 * The row shows the new text before the save is sent, so the wait is on the
 * update's own response: a reload any sooner could read the old text.
 */
export async function editTaskText(
  page: Page,
  from: string,
  to: string
): Promise<void> {
  await taskTextButton(page, from).click();
  const editor = taskTextEditor(page);
  await editor.fill(to);
  const saved = page.waitForResponse(
    response =>
      response.request().method() === 'PATCH' &&
      /\/api\/tasks\/\d+$/.test(new URL(response.url()).pathname)
  );
  await editor.press('Enter');
  expect((await saved).ok()).toBe(true);
  await expect(taskTextButton(page, to)).toBeVisible();
}

/** A task's checkbox in `scope`: the list page's open tasks by default. */
export function taskCheckbox(
  page: Page,
  text: string,
  scope: Locator = openTasksRegion(page)
): Locator {
  return scope.getByRole('checkbox', { name: `Done: ${text}` });
}

/**
 * Tick a task off and wait for it to leave the open tasks.
 *
 * The click is repeated only while the box is still unticked, so a click lost
 * to a re-render is retried and a landed one is never undone by a second.
 */
export async function completeTask(
  page: Page,
  text: string,
  scope: Locator = openTasksRegion(page)
): Promise<void> {
  const checkbox = taskCheckbox(page, text, scope);
  await expect(async () => {
    const stillOpen =
      (await checkbox.count()) > 0 &&
      (await checkbox.getAttribute('aria-checked')) === 'false';
    if (stillOpen) await checkbox.click({ timeout: 2_000 });
    await expect(checkbox).toBeHidden({ timeout: 3_000 });
  }).toPass({ timeout: 15_000 });
}

/** The note an archived list's page carries under its header. */
export function archivedNotice(page: Page): Locator {
  return page.getByTestId('task-list-archived-notice');
}

/**
 * Unarchive the open list from its notice, and wait for the page to become
 * editable: the notice leaves and the add row appears. The click is repeated
 * only while the notice is still there and no unarchive is out.
 */
export async function unarchiveFromNotice(page: Page): Promise<void> {
  const notice = archivedNotice(page);
  await expect(async () => {
    const button = notice.getByRole('button', { name: 'Unarchive' });
    const ready =
      (await button.count()) > 0 &&
      (await button.getAttribute('aria-busy')) !== 'true';
    if (ready) await button.click({ timeout: 2_000 });
    await expect(notice).toHaveCount(0, { timeout: 3_000 });
  }).toPass({ timeout: 15_000 });
  await expect(addTaskRow(page)).toBeVisible();
}

export function archivedListsHeading(page: Page): Locator {
  return page.getByRole('heading', { level: 1, name: 'Archived lists' });
}

export function archivedListsSummary(page: Page): Locator {
  return page.getByTestId('archived-lists-summary');
}

export async function gotoArchivedLists(page: Page): Promise<void> {
  await page.goto('/tasks/archived');
  await expect(archivedListsHeading(page)).toBeVisible();
  await expect(archivedListsSummary(page)).toContainText('newest first.');
}

/** Every row on the archived lists page, newest first. */
export function archivedListRows(page: Page): Locator {
  return page.locator('li[data-list-id]');
}

export function archivedListRow(page: Page, listId: string): Locator {
  return page.locator(`li[data-list-id="${listId}"]`);
}

export function archivedListUnarchive(page: Page, name: string): Locator {
  return page.getByRole('button', { name: `Unarchive ${name}` });
}

/**
 * Type into the archived lists filter. The page asks once typing pauses, so
 * the caller waits on what the answer shows.
 */
export async function filterArchivedLists(
  page: Page,
  name: string
): Promise<void> {
  await page
    .getByRole('searchbox', { name: 'Filter archived lists by name' })
    .fill(name);
}

/**
 * Press *Show N more* and wait for the rows to reach `rows`. The press is
 * repeated only while the rows are still short and no read is out.
 */
export async function showMoreArchivedLists(
  page: Page,
  rows: number
): Promise<void> {
  const button = page.getByRole('button', { name: /^Show \d+ more$/ });
  await expect(async () => {
    const ready =
      (await archivedListRows(page).count()) < rows &&
      (await button.getAttribute('aria-busy')) !== 'true';
    if (ready) await button.click({ timeout: 2_000 });
    await expect(archivedListRows(page)).toHaveCount(rows, { timeout: 3_000 });
  }).toPass({ timeout: 15_000 });
}

export function listActionsTrigger(page: Page): Locator {
  return page.getByRole('button', { name: 'List actions' });
}

/**
 * Open the header's List actions menu.
 *
 * The click is repeated only while the menu is still shut, so a click lost to
 * a re-render is retried and a landed one never closes the menu again.
 */
export async function openListActions(page: Page): Promise<Locator> {
  const trigger = listActionsTrigger(page);
  const menu = page.getByRole('menu');
  await expect(async () => {
    if ((await trigger.getAttribute('aria-expanded')) !== 'true') {
      await trigger.click({ timeout: 2_000 });
    }
    await expect(menu).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 15_000 });
  return menu;
}

/**
 * Open the list form from the header and wait for the menu to have left the
 * page, so its focus hand-back — which runs as its content unmounts, after the
 * exit animation — has had its chance before the test looks at where focus
 * is. A role locator cannot wait for that: the open dialog hides the menu
 * from the accessibility tree at once, so the menu is located by CSS.
 */
export async function openListForm(
  page: Page,
  action: 'Rename' | 'Change icon'
): Promise<Locator> {
  const menu = await openListActions(page);
  await menu.getByRole('menuitem', { name: action }).click();
  await expect(page.locator('[role="menu"]')).toHaveCount(0);
  const form = page.getByRole('dialog', { name: 'Edit list' });
  await expect(form).toBeVisible();
  return form;
}

/**
 * Open the list's history from the header and wait for the menu to have left
 * the page, as `openListForm` does. A menu item is not a dialog trigger, so
 * the dialog is found by its name rather than through `aria-expanded`.
 */
export async function openListHistory(
  page: Page,
  listName: string
): Promise<Locator> {
  const menu = await openListActions(page);
  await menu.getByRole('menuitem', { name: 'History' }).click();
  await expect(page.locator('[role="menu"]')).toHaveCount(0);
  const dialog = page.getByRole('dialog', { name: `History: ${listName}` });
  await expect(dialog).toBeVisible();
  return dialog;
}

/**
 * The *Completed* group's toggle. Its name carries the count once the first
 * page has answered ("Completed tasks, 3"), so it is matched by its prefix.
 */
export function completedToggle(page: Page): Locator {
  return page.getByRole('button', { name: /^Completed tasks/ });
}

/** The *Completed* group's panel, present only while it is open. */
export function completedRegion(page: Page): Locator {
  return page.getByRole('region', { name: /^Completed tasks/ });
}

export function completedTaskTexts(page: Page): Locator {
  return completedRegion(page).getByTestId('task-row-text');
}

export function completedTaskCheckbox(page: Page, text: string): Locator {
  return completedRegion(page).getByRole('checkbox', {
    name: `Done: ${text}`,
  });
}

/**
 * Open the *Completed* group once it has counted `count` closed tasks.
 *
 * Gated on `aria-expanded`, not on the panel's visibility, so a click lost to
 * a re-render is repeated and a landed one is never undone by a second.
 */
export async function expandCompleted(
  page: Page,
  count: number
): Promise<void> {
  const toggle = page.getByRole('button', {
    name: `Completed tasks, ${count}`,
  });
  await expect(toggle).toBeVisible();
  await expect(async () => {
    if ((await toggle.getAttribute('aria-expanded')) === 'false') {
      await toggle.click({ timeout: 2_000 });
    }
    await expect(toggle).toHaveAttribute('aria-expanded', 'true', {
      timeout: 2_000,
    });
  }).toPass({ timeout: 10_000 });
}

/**
 * Untick a task in the *Completed* group and wait for it to leave the group.
 *
 * As with {@link completeTask}, the click is repeated only while the box is
 * still ticked.
 */
export async function reopenTask(page: Page, text: string): Promise<void> {
  const checkbox = completedTaskCheckbox(page, text);
  await expect(async () => {
    const stillClosed =
      (await checkbox.count()) > 0 &&
      (await checkbox.getAttribute('aria-checked')) === 'true';
    if (stillClosed) await checkbox.click({ timeout: 2_000 });
    await expect(checkbox).toBeHidden({ timeout: 3_000 });
  }).toPass({ timeout: 15_000 });
}

/**
 * The Tasks overview (`/tasks`). Its list of lists renders once the listing
 * has loaded; each card then reads its own tasks.
 */
export async function gotoTasksOverview(page: Page): Promise<void> {
  await page.goto('/tasks');
  await expect(
    page.getByRole('list', { name: 'Lists', exact: true })
  ).toBeVisible();
}

/** A list's desktop card on the overview, shown from `sm` up. */
export function listCard(page: Page, listId: string): Locator {
  return page.getByTestId(`task-list-card-${listId}`);
}

/** A list's phone link row on the overview, shown below `sm`. */
export function listLinkCard(page: Page, listId: string): Locator {
  return page.getByTestId(`task-list-link-card-${listId}`);
}

/**
 * Wait until no list on the overview is still loading its tasks, in either
 * layout, then for `card` to show. Each list's arrival can change its height
 * (rows on a desktop card, an overdue line on a phone row) and move the lists
 * below it, so a click taken sooner can land on a shifted target.
 */
export async function waitForCardsReady(
  page: Page,
  card: Locator
): Promise<void> {
  await expect(
    page.getByRole('status', { name: /^Loading .*'s tasks$/ })
  ).toHaveCount(0);
  await expect(
    page.getByTestId('task-list-link-card-note-loading')
  ).toHaveCount(0);
  await expect(card).toBeVisible();
}

export function cardTaskTexts(card: Locator): Locator {
  return card.getByTestId('task-row-text');
}

/**
 * The overview's *New list*: the header's from `sm` up, the dashed one below
 * it. Only one is visible at each width. Scoped to the page's content, since
 * the sidebar's Tasks section has a *New list* of its own.
 */
export function newListButton(page: Page): Locator {
  return page
    .getByRole('main')
    .getByRole('button', { name: 'New list', exact: true });
}

/**
 * A task's *Task details* button, on any row that shows the task. Found even
 * while the panel is open, when the modal hides the page behind it.
 */
export function taskDetailsTrigger(
  scope: Page | Locator,
  text: string
): Locator {
  return scope.getByRole('button', {
    name: `Task details: ${text}`,
    includeHidden: true,
  });
}

export function taskDetailsPanel(page: Page): Locator {
  return page.getByRole('dialog', { name: 'Task', exact: true });
}

/**
 * Open a task's details panel from its row.
 *
 * Gated on the trigger's `aria-expanded`, not on the panel's visibility, which
 * races its slide-in: a click lost to a re-render is repeated, and a landed
 * one is never undone by a second. It returns once the slide-in has finished,
 * so a measurement of the panel's controls is not taken mid-flight.
 */
export async function openTaskDetails(
  page: Page,
  trigger: Locator
): Promise<Locator> {
  await expect(async () => {
    if ((await trigger.getAttribute('aria-expanded')) !== 'true') {
      await trigger.click({ timeout: 2_000 });
    }
    await expect(trigger).toHaveAttribute('aria-expanded', 'true', {
      timeout: 2_000,
    });
  }).toPass({ timeout: 15_000 });
  const panel = taskDetailsPanel(page);
  await expect(panel).toBeVisible();
  await panel.evaluate(element =>
    Promise.all(element.getAnimations().map(animation => animation.finished))
  );
  return panel;
}

/**
 * A write the details panel sends: a contact link or unlink, its `PATCH`, or
 * the move after it.
 */
export type TaskDetailsWrite = 'link' | 'unlink' | 'patch' | 'move';

const TASK_DETAILS_WRITES: Record<
  TaskDetailsWrite,
  { readonly method: string; readonly path: RegExp }
> = {
  link: {
    method: 'POST',
    path: /^\/api\/tasks\/\d+\/relationships\/contacts$/,
  },
  unlink: {
    method: 'DELETE',
    path: /^\/api\/tasks\/\d+\/relationships\/contacts\/\d+$/,
  },
  patch: { method: 'PATCH', path: /^\/api\/tasks\/\d+$/ },
  move: { method: 'POST', path: /^\/api\/tasks\/\d+\/move$/ },
};

/**
 * Press one of the panel's write buttons (*Save* or *Cancel task*) and wait
 * for the last write it sends (`awaits`, in the order sent: a `PATCH` by
 * default) to be answered and the panel to close.
 */
export async function submitTaskDetails(
  page: Page,
  button: 'Save' | 'Cancel task' = 'Save',
  awaits: readonly [TaskDetailsWrite, ...TaskDetailsWrite[]] = ['patch']
): Promise<void> {
  const panel = taskDetailsPanel(page);
  const last = TASK_DETAILS_WRITES[awaits[awaits.length - 1] ?? 'patch'];
  const saved = page.waitForResponse(
    response =>
      response.request().method() === last.method &&
      last.path.test(new URL(response.url()).pathname)
  );
  await panel.getByRole('button', { name: button }).click();
  expect((await saved).ok()).toBe(true);
  await expect(panel).toBeHidden();
}

/**
 * The details panel's History button, which opens the task's history. Found
 * with hidden elements included: while the history is open Radix hides the
 * panel, and the button in it, from the accessibility tree.
 */
export function taskHistoryTrigger(page: Page): Locator {
  return page
    .getByRole('dialog', { name: 'Task', exact: true, includeHidden: true })
    .getByRole('button', {
      name: 'History',
      exact: true,
      includeHidden: true,
    });
}

/**
 * Open the task's history from its details panel, gated on the History
 * button's `aria-expanded` as `openTaskDetails` is on its trigger, and wait
 * for the dialog's zoom-in to finish.
 */
export async function openTaskHistory(
  page: Page,
  text: string
): Promise<Locator> {
  const trigger = taskHistoryTrigger(page);
  await expect(async () => {
    if ((await trigger.getAttribute('aria-expanded')) !== 'true') {
      await trigger.click({ timeout: 2_000 });
    }
    await expect(trigger).toHaveAttribute('aria-expanded', 'true', {
      timeout: 2_000,
    });
  }).toPass({ timeout: 15_000 });
  const dialog = page.getByRole('dialog', { name: `History: ${text}` });
  await expect(dialog).toBeVisible();
  await dialog.evaluate(element =>
    Promise.all(element.getAnimations().map(animation => animation.finished))
  );
  return dialog;
}

/** The details panel's search for a contact to add. */
export function taskContactSearch(panel: Locator): Locator {
  return panel.getByRole('combobox', { name: 'Contacts (optional)' });
}

/**
 * Add a contact in the details panel through its search, by a term that
 * finds only them. The contact must already be indexed for search.
 */
export async function chooseTaskContact(
  page: Page,
  panel: Locator,
  term: string,
  name: string
): Promise<void> {
  await taskContactSearch(panel).fill(term);
  await page
    .getByRole('listbox', { name: 'Contact search results' })
    .getByRole('button', { name: new RegExp(name) })
    .click();
  await expect(
    panel.getByRole('button', { name: `Remove ${name}` })
  ).toBeVisible();
}

/** The confirmation a Save asks for before taking a task off its list. */
export function removeFromListConfirm(page: Page): Locator {
  return page.getByRole('alertdialog', { name: 'Remove from its list?' });
}

/**
 * Save a panel whose List is *No list*, and return the confirmation it asks
 * for once its zoom-in has finished, so its buttons are measured at size.
 */
export async function saveForRemoval(
  page: Page,
  panel: Locator
): Promise<Locator> {
  await panel.getByRole('button', { name: 'Save' }).click();
  const confirm = removeFromListConfirm(page);
  await expect(confirm).toBeVisible();
  await confirm.evaluate(element =>
    Promise.all(element.getAnimations().map(animation => animation.finished))
  );
  return confirm;
}

/**
 * Confirm taking the task off its list, and wait for the removal to be
 * answered and the panel to close.
 */
export async function confirmRemoveFromList(page: Page): Promise<void> {
  const removed = page.waitForResponse(
    response =>
      response.request().method() === 'POST' &&
      /^\/api\/tasks\/\d+\/remove-from-list$/.test(
        new URL(response.url()).pathname
      )
  );
  await removeFromListConfirm(page)
    .getByRole('button', { name: 'Remove from list' })
    .click();
  expect((await removed).ok()).toBe(true);
  await expect(taskDetailsPanel(page)).toBeHidden();
}

/** Choose where the task goes in the panel's List field, by the list's name. */
export async function chooseTaskDetailsList(
  page: Page,
  panel: Locator,
  name: string
): Promise<void> {
  const field = panel.getByRole('combobox', { name: 'List' });
  await expect(field).toBeEnabled();
  await field.click();
  await page.getByRole('option', { name, exact: true }).click();
  await expect(field).toHaveText(name);
}

/**
 * The sidebar's Tasks section in `scope`: the desktop rail, or the open
 * navigation sheet on a phone.
 */
export function sidebarTasksSection(scope: Locator): Locator {
  return scope.getByRole('group', { name: 'Tasks' });
}

/** The desktop sidebar rail, shown from `md` up. */
export function desktopSidebar(page: Page): Locator {
  return page.getByRole('complementary', {
    name: 'Desktop navigation sidebar',
  });
}

/** A list's entry in the sidebar's Tasks section, named by the list alone. */
export function sidebarListLink(section: Locator, name: string): Locator {
  return section.getByRole('link', { name, exact: true });
}

/**
 * Wait until the sidebar in `scope` has stopped loading. Its lists and the
 * contact tags above them each replace a "Loading" row as they arrive, which
 * moves everything below, so a click taken sooner can land on a shifted row.
 */
export async function waitForSidebarSettled(scope: Locator): Promise<void> {
  await expect(scope.getByText('Loading lists...')).toHaveCount(0);
  await expect(scope.getByText('Loading tags...')).toHaveCount(0);
}

/** A list's reorder handle on the overview, named by the list. */
export function reorderHandle(page: Page, name: string): Locator {
  return page
    .getByRole('list', { name: 'Lists', exact: true })
    .getByRole('button', { name: `Reorder ${name}`, exact: true });
}

/** A task's reorder handle on the list page, named by the task's text. */
export function taskReorderHandle(page: Page, text: string): Locator {
  return openTasksRegion(page).getByRole('button', {
    name: `Reorder ${text}`,
    exact: true,
  });
}

/**
 * dnd-kit's live region: what a screen reader last heard of a drag. Each
 * keyboard step waits on it, since the next step starts from where the
 * last one was announced.
 */
export function reorderAnnouncement(page: Page): Locator {
  return page.locator('[id^="DndLiveRegion-"]');
}

/** Every list's id, in the order the overview shows them. */
export async function overviewOrder(page: Page): Promise<string[]> {
  return page
    .getByRole('list', { name: 'Lists', exact: true })
    .locator(':scope > li')
    .evaluateAll(items =>
      items.map(item =>
        (item.getAttribute('data-testid') ?? '').replace('task-list-item-', '')
      )
    );
}

/** The ids of `ids` in the order the overview shows them. */
export async function overviewOrderOf(
  page: Page,
  ids: readonly string[]
): Promise<string[]> {
  return (await overviewOrder(page)).filter(id => ids.includes(id));
}

/**
 * The ids of `ids` in the order the sidebar section links to them. Read link
 * by link, as the section's other tests do: reading every link's text in one
 * call has crashed Firefox's page.
 */
export async function sidebarOrderOf(
  section: Locator,
  ids: readonly string[]
): Promise<string[]> {
  const hrefs = await Promise.all(
    (await section.getByRole('link').all()).map(link =>
      link.getAttribute('href')
    )
  );
  return hrefs.flatMap(href => ids.filter(id => href === `/tasks/${id}`));
}

/**
 * Drag `handle` with the mouse and drop it on the middle of `target`, both
 * brought into view first. The drag starts only after a few pixels, and
 * dnd-kit follows the pointer by its moves, so the path is taken in steps.
 */
export async function dragHandleOnto(
  page: Page,
  handle: Locator,
  target: Locator
): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  await handle.scrollIntoViewIfNeeded();
  const from = await handle.boundingBox();
  const to = await target.boundingBox();
  if (!from || !to) throw new Error('The handle or its target is not shown');
  const start = { x: from.x + from.width / 2, y: from.y + from.height / 2 };
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(start.x, start.y + 10, { steps: 5 });
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, {
    steps: 20,
  });
  await page.mouse.up();
}

/**
 * Press `key` once during a keyboard drag and wait for where it was
 * announced. dnd-kit starts listening for keys, and measures the picked-up
 * item, a moment after it announces the pick-up, so a key pressed at once can
 * be dropped. It is pressed again only while the pick-up is still the last
 * thing said, so a key that landed is never sent twice.
 */
export async function stepKeyboardDrag(
  page: Page,
  key: string,
  announced: string | RegExp
): Promise<void> {
  const announcement = reorderAnnouncement(page);
  await expect(async () => {
    if ((await announcement.textContent())?.startsWith('Grabbed ')) {
      await page.keyboard.press(key);
    }
    await expect(announcement).toHaveText(announced, { timeout: 1_000 });
  }).toPass({ timeout: 10_000 });
}
