import { test, expect } from './fixtures';
import { APIRequestContext, Locator, Page } from '@playwright/test';
import { FRONTEND_TEST_URL } from './utils/frontend-test-config';

// Helper to create a journal via API
async function createJournalViaApi(
  request: APIRequestContext,
  title: string,
  start: string = new Date().toISOString(),
  parentId?: string
): Promise<string> {
  const response = await request.post(`${FRONTEND_TEST_URL}/api/journals`, {
    data: {
      data: {
        type: 'journals',
        attributes: {
          title,
          content: '',
          event_date_range: { start, end: start },
          ...(parentId ? { parent_id: parentId } : {}),
        },
      },
    },
  });
  expect(response.ok()).toBeTruthy();
  const body = await response.json();
  return body.data.id;
}

// Helper to create a series via API
async function createSeriesViaApi(
  request: APIRequestContext,
  name: string
): Promise<string> {
  const response = await request.post(
    `${FRONTEND_TEST_URL}/api/journals/series`,
    {
      data: {
        data: {
          type: 'journal-series',
          attributes: { name },
        },
      },
    }
  );
  expect(response.ok()).toBeTruthy();
  const body = await response.json();
  return body.data.id;
}

// Helper to add a journal to a series via API
async function addToSeriesViaApi(
  request: APIRequestContext,
  journalId: string,
  seriesId: string
): Promise<void> {
  const response = await request.post(
    `${FRONTEND_TEST_URL}/api/journals/${journalId}/relationships/series`,
    {
      data: { data: { type: 'journal-series', id: seriesId } },
    }
  );
  expect(response.ok()).toBeTruthy();
}

/** A date well clear of today, whichever timezone the backend judges by. */
function daysFromNow(days: number): string {
  return new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString();
}

/** Opens a picker through whichever of its two triggers this width shows. */
async function openPicker(scope: Page | Locator, testId: string) {
  await scope
    .getByTestId(new RegExp(`^${testId}-(sheet-)?trigger$`))
    .filter({ visible: true })
    .click();
}

interface SameDayMergeSeed {
  sourceId: string;
  destinationId: string;
  sourceName: string;
  sourceJournalId: string;
  destinationJournalId: string;
  sourceTitle: string;
}

/**
 * Two series with one journal each on the same UTC day (the e2e user has no
 * timezone, so the backend pairs by UTC day). With `destinationIsChild` the
 * destination journal is the source journal's child, and a journal cannot
 * absorb its own ancestor, so the pair's merge is refused.
 */
async function seedSameDayMerge(
  request: APIRequestContext,
  label: string,
  sameDay: string,
  destinationIsChild = false
): Promise<SameDayMergeSeed> {
  const suffix = Date.now();
  const sourceName = `E2E Series ${label} Source - ${suffix}`;
  const sourceTitle = `E2E Series ${label} Old - ${suffix}`;
  const sourceJournalId = await createJournalViaApi(
    request,
    sourceTitle,
    sameDay
  );
  const destinationJournalId = await createJournalViaApi(
    request,
    `E2E Series ${label} New - ${suffix}`,
    sameDay,
    destinationIsChild ? sourceJournalId : undefined
  );
  const sourceId = await createSeriesViaApi(request, sourceName);
  const destinationId = await createSeriesViaApi(
    request,
    `E2E Series ${label} Destination - ${suffix}`
  );
  await addToSeriesViaApi(request, sourceJournalId, sourceId);
  await addToSeriesViaApi(request, destinationJournalId, destinationId);
  return {
    sourceId,
    destinationId,
    sourceName,
    sourceJournalId,
    destinationJournalId,
    sourceTitle,
  };
}

/** Open the merge dialog on the destination's page with the source chosen. */
async function openMergeDialog(page: Page, seed: SameDayMergeSeed) {
  await page.goto(`/journals/series/${seed.destinationId}`);
  await page.getByTestId('merge-series-button').click();
  const dialog = page.getByRole('dialog', { name: /^Merge a series into/ });
  await openPicker(dialog, 'merge-series-source');
  await page
    .getByRole('combobox', { name: 'Series to merge in' })
    .fill(seed.sourceName);
  await page.getByRole('option', { name: seed.sourceName }).click();
  return dialog;
}

test.describe('Journal Series', () => {
  test.afterEach(async ({ request }) => {
    try {
      // Delete E2E series (member journals are left; deleted below)
      const seriesResponse = await request.get(
        `${FRONTEND_TEST_URL}/api/journals/series`
      );
      if (seriesResponse.ok()) {
        const body = await seriesResponse.json();
        for (const series of body.data) {
          if (series.attributes.name.startsWith('E2E Series')) {
            await request.delete(
              `${FRONTEND_TEST_URL}/api/journals/series/${series.id}`
            );
          }
        }
      }
      // Delete E2E journals
      const searchResponse = await request.get(
        `${FRONTEND_TEST_URL}/api/journals?search=E2E Series`
      );
      if (searchResponse.ok()) {
        const body = await searchResponse.json();
        for (const journal of body.data) {
          await request.delete(
            `${FRONTEND_TEST_URL}/api/journals/${journal.id}`
          );
        }
      }
    } catch (e) {
      console.debug('Cleanup failed:', e);
    }
  });

  test('creates a series from the journal detail view', async ({
    authenticatedPage,
    request,
  }) => {
    const page = authenticatedPage;
    const suffix = Date.now();
    const journalTitle = `E2E Series Member - ${suffix}`;
    const seriesName = `E2E Series Created - ${suffix}`;
    const journalId = await createJournalViaApi(request, journalTitle);

    await page.goto(`/journals/${journalId}`);
    await expect(
      page.getByRole('heading', { name: journalTitle, exact: true }).first()
    ).toBeVisible();

    await openPicker(page, 'series-picker');
    await page
      .getByRole('combobox', { name: 'Add to series' })
      .fill(seriesName);

    const addResponsePromise = page.waitForResponse(
      response =>
        response.url().includes('/relationships/series') &&
        response.request().method() === 'POST' &&
        response.status() === 204
    );
    await page.getByRole('option', { name: `Create “${seriesName}”` }).click();
    await addResponsePromise;

    // The badge for the new series appears on the detail page
    await expect(
      page.getByTestId('series-badges').getByText(seriesName)
    ).toBeVisible();
  });

  test('finds a series to add, with active series before inactive ones', async ({
    authenticatedPage,
    request,
  }) => {
    const page = authenticatedPage;
    const suffix = Date.now();
    const over = `E2E Series Aardvark - ${suffix}`;
    const running = `E2E Series Zebra - ${suffix}`;
    for (const [name, start] of [
      [over, daysFromNow(-60)],
      [running, daysFromNow(60)],
    ]) {
      const memberId = await createJournalViaApi(
        request,
        `${name} member`,
        start
      );
      await addToSeriesViaApi(
        request,
        memberId,
        await createSeriesViaApi(request, name)
      );
    }
    const journalTitle = `E2E Series Joiner - ${suffix}`;
    const journalId = await createJournalViaApi(request, journalTitle);

    await page.goto(`/journals/${journalId}`);
    await openPicker(page, 'series-picker');
    const search = page.getByRole('combobox', { name: 'Add to series' });
    await expect(search).toBeFocused();
    await search.fill(`series ${suffix}`);

    await expect(
      page.getByRole('option').filter({ hasNotText: 'Create' })
    ).toHaveText([`${running}Active`, `${over}Inactive`]);

    await search.fill(`aardvark ${suffix}`);
    await expect(page.getByRole('option', { name: running })).toHaveCount(0);
    await page.getByRole('option', { name: over }).click();

    await expect(
      page.getByTestId('series-badges').getByText(over)
    ).toBeVisible();
    await expect(search).toBeHidden();
  });

  test('series badge navigates to the series page listing members', async ({
    authenticatedPage,
    request,
  }) => {
    const page = authenticatedPage;
    const suffix = Date.now();
    const journalTitle = `E2E Series Nav Member - ${suffix}`;
    const seriesName = `E2E Series Nav - ${suffix}`;
    const journalId = await createJournalViaApi(request, journalTitle);
    const seriesId = await createSeriesViaApi(request, seriesName);
    await addToSeriesViaApi(request, journalId, seriesId);

    await page.goto(`/journals/${journalId}`);
    const badgeLink = page
      .getByTestId(`series-badge-${seriesId}`)
      .getByRole('link', { name: new RegExp(seriesName) });
    await expect(badgeLink).toBeVisible();
    await badgeLink.click();

    await page.waitForURL(`**/journals/series/${seriesId}`);
    await expect(page.getByTestId('series-name')).toHaveText(seriesName);
    await expect(page.getByTestId(`series-member-${journalId}`)).toBeVisible();
    await expect(
      page.getByTestId('series-members').getByText(journalTitle)
    ).toBeVisible();
  });

  test('removes a journal from a series on the series page', async ({
    authenticatedPage,
    request,
  }) => {
    const page = authenticatedPage;
    const suffix = Date.now();
    const journalTitle = `E2E Series Remove Member - ${suffix}`;
    const seriesName = `E2E Series Remove - ${suffix}`;
    const journalId = await createJournalViaApi(request, journalTitle);
    const seriesId = await createSeriesViaApi(request, seriesName);
    await addToSeriesViaApi(request, journalId, seriesId);

    await page.goto(`/journals/series/${seriesId}`);
    await expect(page.getByTestId(`series-member-${journalId}`)).toBeVisible();

    const removeResponsePromise = page.waitForResponse(
      response =>
        response.url().includes('/relationships/series/') &&
        response.request().method() === 'DELETE' &&
        response.status() === 204
    );
    await page.getByTestId(`remove-member-${journalId}`).click();
    await removeResponsePromise;

    await expect(page.getByTestId(`series-member-${journalId}`)).toBeHidden();
    await expect(
      page.getByText('No journals in this series yet.')
    ).toBeVisible();
  });

  test('merges another series into this one, merging same-day journals', async ({
    authenticatedPage,
    request,
  }) => {
    const page = authenticatedPage;
    const seed = await seedSameDayMerge(
      request,
      'Merge',
      '2025-03-03T09:00:00.000Z'
    );

    const dialog = await openMergeDialog(page, seed);
    await dialog
      .getByRole('radiogroup', { name: 'Title' })
      .getByRole('radio', { name: 'Use merged-in series' })
      .click();

    const day = dialog.getByTestId('series-merge-day-2025-03-03');
    await expect(day).toContainText('Will merge; title differs');
    await expect(
      day.getByRole('checkbox', { name: 'Merge 3 Mar 2025' })
    ).toBeChecked();

    const mergeResponsePromise = page.waitForResponse(
      response =>
        response
          .url()
          .endsWith(`/api/journals/series/${seed.destinationId}/merge`) &&
        response.request().method() === 'POST'
    );
    await dialog.getByTestId('confirm-merge-series').click();
    expect((await mergeResponsePromise).status()).toBe(200);

    await expect(dialog).toBeHidden();
    await expect(
      page.getByTestId(`series-member-${seed.destinationJournalId}`)
    ).toContainText(seed.sourceTitle);
    await expect(
      page.getByTestId(`series-member-${seed.sourceJournalId}`)
    ).toHaveCount(0);

    await page.goto(`/journals/series/${seed.sourceId}`);
    await expect(page.getByText(/Failed to load series/)).toBeVisible();
  });

  test('keeps the merge dialog within the screen when a long-named series is chosen', async ({
    authenticatedPage,
    request,
  }) => {
    const seed = await seedSameDayMerge(
      request,
      'Working bee with the whole neighbourhood association and friends',
      '2025-03-17T09:00:00.000Z'
    );

    const dialog = await openMergeDialog(authenticatedPage, seed);
    await expect(
      dialog.getByTestId('series-merge-day-2025-03-17')
    ).toBeVisible();

    const hiddenWidth = await dialog.evaluate(
      element => element.scrollWidth - element.clientWidth
    );
    expect(hiddenWidth).toBe(0);
  });

  test('scrolls a long series list with the wheel inside the merge dialog', async ({
    authenticatedPage,
    request,
    isMobile,
  }) => {
    test.skip(isMobile, 'a phone has no wheel');
    const page = authenticatedPage;
    const suffix = Date.now();
    const destinationId = await createSeriesViaApi(
      request,
      `E2E Series Scroll Destination - ${suffix}`
    );
    for (let number = 10; number < 30; number++) {
      await createSeriesViaApi(
        request,
        `E2E Series Scroll ${number} - ${suffix}`
      );
    }

    await page.goto(`/journals/series/${destinationId}`);
    await page.getByTestId('merge-series-button').click();
    await openPicker(
      page.getByRole('dialog', { name: /^Merge a series into/ }),
      'merge-series-source'
    );
    await page
      .getByRole('combobox', { name: 'Series to merge in' })
      .fill(`scroll ${suffix}`);
    const last = page.getByRole('option', { name: 'E2E Series Scroll 29' });
    await expect(last).not.toBeInViewport();

    await page.getByRole('option', { name: 'E2E Series Scroll 12' }).hover();
    await page.mouse.wheel(0, 2000);

    await expect(last).toBeInViewport();
  });

  test('shows which same-day journals could not be merged', async ({
    authenticatedPage,
    request,
  }) => {
    const page = authenticatedPage;
    const seed = await seedSameDayMerge(
      request,
      'Merge Fail',
      '2025-03-10T09:00:00.000Z',
      true
    );

    const dialog = await openMergeDialog(page, seed);
    const day = dialog.getByTestId('series-merge-day-2025-03-10');
    await expect(day).toContainText('Will merge');

    await dialog.getByTestId('confirm-merge-series').click();

    await expect(day).toContainText('could not be merged');
    await expect(dialog.getByRole('status')).toContainText(
      'some same-day journals could not be merged'
    );
    await dialog.getByTestId('close-merge-series-result').click();
    await expect(dialog).toBeHidden();
    for (const journalId of [seed.sourceJournalId, seed.destinationJournalId]) {
      await expect(
        page.getByTestId(`series-member-${journalId}`)
      ).toBeVisible();
    }
  });
});
