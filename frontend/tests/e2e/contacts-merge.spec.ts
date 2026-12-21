import { test, expect } from './fixtures';
import type { Page } from '@playwright/test';

import {
  chooseMergeSource,
  openMergeDialog,
  waitUntilSearchable,
} from './utils/contact-merge';

/**
 * Browser E2E for the ITER13-003 web contact-merge flow (Phases 2 & 3).
 *
 * Covers the two required paths from the iteration doc:
 *   1. Full conflict-resolution merge (survivor / source / custom per field).
 *   2. No-conflict direct merge (resolution dialog skips straight to confirm).
 *
 * Each test creates its own deterministic data via the contacts REST API and
 * cleans it up afterwards. The contact search combobox is MeiliSearch-backed
 * (async indexing), so the fill+select sequence is wrapped in `toPass` to retry
 * until the freshly-created source is indexed and selectable.
 */

interface RawContact {
  id: string;
  firstName: string;
  lastName: string;
}

/** Create a contact via the REST API with exact field values (no uniquifying). */
async function createContact(
  page: Page,
  attrs: { firstName: string; lastName: string; nickName?: string }
): Promise<RawContact> {
  const response = await page.request.post('/api/contacts', {
    headers: { 'Content-Type': 'application/json' },
    data: JSON.stringify({
      data: {
        type: 'contacts',
        attributes: {
          first_name: attrs.firstName,
          last_name: attrs.lastName,
          ...(attrs.nickName ? { nick_name: attrs.nickName } : {}),
          is_favourite: false,
        },
      },
    }),
  });
  expect(response.ok()).toBeTruthy();
  const body = await response.json();
  return {
    id: body.data.id,
    firstName: attrs.firstName,
    lastName: attrs.lastName,
  };
}

async function deleteContactQuietly(page: Page, id: string): Promise<void> {
  // The source is removed by the merge; a follow-up delete may 404 — ignore it.
  await page.request.delete(`/api/contacts/${id}`).catch(() => undefined);
}

test.describe('Contact Merge Workflow (web UI)', () => {
  test('resolves field conflicts then merges, deleting the source', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    // Short unique token: timestamp + random so names can't collide across
    // parallel/same-millisecond runs, while staying compact (long names overflow
    // the identity row and can push the action buttons under the sticky header).
    const suffix = `${Date.now().toString(36)}${crypto.randomUUID().slice(0, 4)}`;

    const survivor = await createContact(page, {
      firstName: `Survivor${suffix}`,
      lastName: 'Keeper',
    });
    const source = await createContact(page, {
      firstName: `Source${suffix}`,
      lastName: 'Absorbed',
    });

    testCleanup(async () => {
      await deleteContactQuietly(page, survivor.id);
      await deleteContactQuietly(page, source.id);
    });

    await waitUntilSearchable(page, `Source${suffix}`, source.id);

    await page.goto(`/contacts/${survivor.id}`);
    await expect(page.getByTestId('first-name-field')).toContainText(
      `Survivor${suffix}`
    );

    const dialog = await openMergeDialog(page);

    await chooseMergeSource(dialog, `Source${suffix}`);
    await dialog.getByRole('button', { name: /next/i }).click();

    const resolution = page
      .getByRole('dialog')
      .filter({ hasText: 'Resolve Merge Conflicts' });
    await expect(resolution).toBeVisible();

    // first_name: take the source value.
    await resolution.getByTestId('radio-source-first_name').click();
    // last_name: type a custom value.
    await resolution.getByTestId('radio-custom-last_name').click();
    const customLastName = resolution.getByPlaceholder(
      /enter custom last name/i
    );
    await customLastName.fill('MergedSurname');

    const mergeResponsePromise = page.waitForResponse(
      response =>
        response.url().includes(`/api/contacts/${survivor.id}/merge`) &&
        response.request().method() === 'POST'
    );

    await resolution
      .getByRole('button', { name: /resolve and merge/i })
      .click();
    const mergeResponse = await mergeResponsePromise;
    expect(mergeResponse.status()).toBe(200);

    await expect(resolution).toBeHidden();

    // Survivor now reflects the resolved values.
    await expect(page.getByTestId('first-name-field')).toContainText(
      `Source${suffix}`
    );
    await expect(page.getByTestId('last-name-field')).toContainText(
      'MergedSurname'
    );

    // The source contact no longer exists.
    const sourceGet = await page.request.get(`/api/contacts/${source.id}`);
    expect(sourceGet.status()).toBe(404);
  });

  test('keeps a name stored in one part as it is', async ({
    authenticatedPage: page,
    testCleanup,
  }) => {
    const suffix = `${Date.now().toString(36)}${crypto.randomUUID().slice(0, 4)}`;
    const fullName = `Caterina${suffix} De Sousa`;
    const survivor = await createContact(page, {
      firstName: fullName,
      lastName: '',
    });
    const source = await createContact(page, {
      firstName: `Cat${suffix}`,
      lastName: 'De Sousa',
    });
    testCleanup(async () => {
      await deleteContactQuietly(page, survivor.id);
      await deleteContactQuietly(page, source.id);
    });

    await waitUntilSearchable(page, `Cat${suffix}`, source.id);
    await page.goto(`/contacts/${survivor.id}`);
    const dialog = await openMergeDialog(page);
    await chooseMergeSource(dialog, `Cat${suffix}`);
    await dialog.getByRole('button', { name: /next/i }).press('Enter');

    // The surname only the source has is offered, not added by itself.
    const resolution = page
      .getByRole('dialog')
      .filter({ hasText: 'Resolve Merge Conflicts' });
    await expect(
      resolution.getByTestId('radio-target-last_name')
    ).toBeChecked();
    await resolution
      .getByRole('button', { name: /resolve and merge/i })
      .press('Enter');
    await expect(resolution).toBeHidden();

    const merged = await page.request.get(`/api/contacts/${survivor.id}`);
    expect((await merged.json()).data.attributes).toMatchObject({
      first_name: fullName,
      last_name: '',
    });
  });

  test('merges directly when there are no conflicts', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    // Short unique token: timestamp + random so names can't collide across
    // parallel/same-millisecond runs, while staying compact (long names overflow
    // the identity row and can push the action buttons under the sticky header).
    const suffix = `${Date.now().toString(36)}${crypto.randomUUID().slice(0, 4)}`;

    // Identical surfaced fields → no conflicts. The combobox excludes the
    // current (survivor) contact, so only the source matches the shared name.
    const survivor = await createContact(page, {
      firstName: `Twin${suffix}`,
      lastName: `Same${suffix}`,
    });
    const source = await createContact(page, {
      firstName: `Twin${suffix}`,
      lastName: `Same${suffix}`,
    });

    testCleanup(async () => {
      await deleteContactQuietly(page, survivor.id);
      await deleteContactQuietly(page, source.id);
    });

    await waitUntilSearchable(page, `Twin${suffix}`, source.id);

    await page.goto(`/contacts/${survivor.id}`);
    await expect(page.getByTestId('first-name-field')).toContainText(
      `Twin${suffix}`
    );

    const dialog = await openMergeDialog(page);

    await chooseMergeSource(dialog, `Twin${suffix}`);

    // No conflicts → advancing past the source step shows the confirm state.
    const confirm = page
      .getByRole('dialog')
      .filter({ hasText: /No conflicts detected/i });
    // On the narrow mobile viewport the merge dialog can overflow, leaving the
    // footer "Next" button's click point covered by the dialog content
    // (pointer-event interception → 30s click timeout). Activate it via keyboard
    // to bypass pointer hit-testing, retrying until the confirm dialog appears.
    const nextButton = dialog.getByRole('button', { name: /next/i });
    await expect(nextButton).toBeEnabled();
    await expect(async () => {
      await nextButton.focus();
      await nextButton.press('Enter');
      await expect(confirm).toBeVisible({ timeout: 3000 });
    }).toPass({ timeout: 20000 });

    const mergeResponsePromise = page.waitForResponse(
      response =>
        response.url().includes(`/api/contacts/${survivor.id}/merge`) &&
        response.request().method() === 'POST'
    );

    await confirm.getByRole('button', { name: /^merge$/i }).click();
    const mergeResponse = await mergeResponsePromise;
    expect(mergeResponse.status()).toBe(200);

    await expect(confirm).toBeHidden();

    // Survivor remains; source is gone.
    await expect(page.getByTestId('first-name-field')).toContainText(
      `Twin${suffix}`
    );
    const sourceGet = await page.request.get(`/api/contacts/${source.id}`);
    expect(sourceGet.status()).toBe(404);
  });
});
