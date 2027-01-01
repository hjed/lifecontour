/**
 * E2E Tests for the Outdoor Logbook overview page: the incomplete activities
 * review (flagging with reasons, linking to the journal, dismiss,
 * show-dismissed and un-dismiss flows) and the four dashboard widgets
 * (upcoming activities, recent activity totals, checked-out gear, and the
 * abseil templates done).
 */

import { test, expect } from './fixtures';
import { ContactTestHelpers } from './utils/test-helpers';

const LIST_API = '/api/journals/incomplete-outdoor-activities';
const DASHBOARD_API = '/api/journals/outdoor-dashboard';

/**
 * Noon local time offset by `days` from today, so entries fall on stable
 * calendar dates well clear of the timezone-anchored dashboard window
 * boundaries.
 */
function noonOffsetDays(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  d.setHours(12, 0, 0, 0);
  return d.toISOString();
}

/**
 * A date the incomplete review always considers "already started".
 *
 * The review only covers activities that have started (end-of-today in the
 * user's timezone), and the test user has no timezone configured, so the
 * backend anchors on UTC today. Local noon can already be tomorrow in UTC, so
 * review fixtures are dated a few days back to stay unambiguously in the past.
 */
function startedNoon(): string {
  return noonOffsetDays(-3);
}

test.describe('Outdoor Logbook — incomplete activities review', () => {
  test('flags an incomplete canyoning journal with its reasons and links to the journal', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    // A canyoning journal with no type attributes, no template, and no
    // participants matches all three incompleteness rules.
    const journal = await dataManager.createJournal({
      title: 'Incomplete Canyon Trip',
      content: 'A canyon trip missing its details',
      event_date_range: { start: startedNoon(), end: startedNoon() },
      types: ['canyoning'],
    });

    testCleanup(async () => {
      await dataManager.clearAllJournals();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    await expect(
      page.getByRole('heading', { name: 'Outdoor Logbook' })
    ).toBeVisible();

    const item = page.getByTestId(`incomplete-activity-item-${journal.id}`);
    await expect(item).toBeVisible({ timeout: 15000 });

    // All three reasons are shown as distinct badges
    await expect(item.getByTestId('reason-badge-no_attributes')).toHaveText(
      /No attributes set/
    );
    await expect(item.getByTestId('reason-badge-missing_template')).toHaveText(
      /Missing template/
    );
    await expect(item.getByTestId('reason-badge-no_participants')).toHaveText(
      /No participants/
    );

    // Type icons include the canyoning badge
    await expect(item.getByTestId('type-badge-canyoning')).toBeVisible();

    // The title links to the journal detail screen
    await item.getByRole('link', { name: journal.title }).click();
    await expect(page).toHaveURL(new RegExp(`/journals/${journal.id}$`));
  });

  test('keeps the incomplete list in place when the headline numbers load after it', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    const journal = await dataManager.createJournal({
      title: 'Steady Canyon',
      content: 'A canyon trip whose link must not move under the pointer',
      event_date_range: { start: startedNoon(), end: startedNoon() },
      types: ['canyoning'],
    });

    testCleanup(async () => {
      await dataManager.clearAllJournals();
    });

    let releaseDashboard = (): void => {};
    const dashboardReleased = new Promise<void>(resolve => {
      releaseDashboard = resolve;
    });
    await page.route(`**${DASHBOARD_API}`, async route => {
      await dashboardReleased;
      await route.continue();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    const link = page
      .getByTestId(`incomplete-activity-item-${journal.id}`)
      .getByRole('link', { name: journal.title });
    await expect(link).toBeVisible();
    await expect(page.getByTestId('logbook-stats-loading')).toBeVisible();
    const boxWhileLoading = await link.boundingBox();
    expect(boxWhileLoading).not.toBeNull();

    releaseDashboard();
    await expect(page.getByTestId('logbook-stats-ready')).toBeVisible();

    const boxOnceLoaded = await link.boundingBox();
    expect(boxOnceLoaded).not.toBeNull();
    expect(boxOnceLoaded!.y).toBeCloseTo(boxWhileLoading!.y, 0);
  });

  test('dismisses an entry, reveals it via show-dismissed, and un-dismisses it', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    const journal = await dataManager.createJournal({
      title: 'Genuinely Solo Canyon',
      content: 'A solo canyon trip that is fine as-is',
      event_date_range: { start: startedNoon(), end: startedNoon() },
      types: ['canyoning'],
    });

    testCleanup(async () => {
      await dataManager.clearAllJournals();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    const item = page.getByTestId(`incomplete-activity-item-${journal.id}`);
    await expect(item).toBeVisible({ timeout: 15000 });

    // Dismiss: wait for the POST and the subsequent React Query list refetch
    const dismissBtn = page.getByTestId(`incomplete-dismiss-btn-${journal.id}`);
    await dismissBtn.scrollIntoViewIfNeeded();
    await expect(dismissBtn).toBeEnabled();
    let dismissPostFinished = false;
    await Promise.all([
      page.waitForResponse(resp => {
        if (
          resp.url().includes(`${LIST_API}/${journal.id}/dismiss`) &&
          resp.request().method() === 'POST' &&
          resp.ok()
        ) {
          dismissPostFinished = true;
          return true;
        }
        return false;
      }),
      page.waitForResponse(
        resp =>
          dismissPostFinished &&
          resp.url().includes(LIST_API) &&
          !resp.url().includes('/dismiss') &&
          resp.request().method() === 'GET' &&
          resp.ok()
      ),
      dismissBtn.click(),
    ]);

    await expect(
      page.getByText('Activity dismissed from the incomplete review')
    ).toBeVisible();
    await expect(item).not.toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('incomplete-empty-state')).toBeVisible();

    // Show dismissed: the entry reappears muted with an un-dismiss control
    const showDismissedSwitch = page.getByRole('switch', {
      name: 'Show dismissed',
    });
    await Promise.all([
      page.waitForResponse(
        resp =>
          resp.url().includes('include_dismissed=true') &&
          resp.request().method() === 'GET' &&
          resp.ok()
      ),
      showDismissedSwitch.click(),
    ]);

    await expect(item).toBeVisible({ timeout: 15000 });
    await expect(item).toHaveAttribute('data-dismissed', 'true');

    // Un-dismiss: wait for the POST and the list refetch
    const undismissBtn = page.getByTestId(
      `incomplete-undismiss-btn-${journal.id}`
    );
    await undismissBtn.scrollIntoViewIfNeeded();
    await expect(undismissBtn).toBeEnabled();
    let undismissPostFinished = false;
    await Promise.all([
      page.waitForResponse(resp => {
        if (
          resp.url().includes(`${LIST_API}/${journal.id}/undismiss`) &&
          resp.request().method() === 'POST' &&
          resp.ok()
        ) {
          undismissPostFinished = true;
          return true;
        }
        return false;
      }),
      page.waitForResponse(
        resp =>
          undismissPostFinished &&
          resp.url().includes(LIST_API) &&
          !resp.url().includes('/undismiss') &&
          resp.request().method() === 'GET' &&
          resp.ok()
      ),
      undismissBtn.click(),
    ]);

    await expect(
      page.getByText('Activity restored to the incomplete review')
    ).toBeVisible();

    // Back in the default (non-dismissed) list, the entry is live again.
    // No refetch is awaited here: the stat row holds a permanent observer on
    // the non-dismissed list, so the un-dismiss invalidation above already
    // refetched it and toggling back is served from cache. Assert the
    // resulting UI rather than a network round-trip that no longer happens.
    await showDismissedSwitch.click();

    await expect(item).toBeVisible({ timeout: 15000 });
    await expect(item).toHaveAttribute('data-dismissed', 'false');
    await expect(
      page.getByTestId(`incomplete-dismiss-btn-${journal.id}`)
    ).toBeVisible();
  });

  test('does not flag a complete bushwalking journal', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    // Bushwalking with an attribute set: rule 1 satisfied, rule 2 not
    // applicable, rule 3 exempt (solo hikes are expected).
    const journal = await dataManager.createJournal({
      title: 'Complete Solo Hike',
      content: 'A well-recorded solo bushwalk',
      event_date_range: { start: startedNoon(), end: startedNoon() },
      types: ['bushwalking'],
      type_data: {
        bushwalking: { track_grading: 'Grade 3' },
      },
    });

    testCleanup(async () => {
      await dataManager.clearAllJournals();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    await expect(page.getByTestId('incomplete-list-ready')).toBeVisible({
      timeout: 15000,
    });
    await expect(
      page.getByTestId(`incomplete-activity-item-${journal.id}`)
    ).toBeHidden();
    await expect(page.getByTestId('incomplete-empty-state')).toBeVisible();
  });

  test('does not flag an activity that has not started yet', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    // Two canyoning journals with identical (missing) detail; only the one
    // that has already happened is a gap in the logbook. The other is a plan.
    const pastCanyon = await dataManager.createJournal({
      title: 'Last Week Canyon',
      content: 'A canyon trip missing its details',
      event_date_range: { start: startedNoon(), end: startedNoon() },
      types: ['canyoning'],
    });
    const plannedCanyon = await dataManager.createJournal({
      title: 'Next Week Canyon',
      content: 'A canyon trip that has not happened yet',
      event_date_range: { start: noonOffsetDays(7), end: noonOffsetDays(7) },
      types: ['canyoning'],
    });

    testCleanup(async () => {
      await dataManager.clearAllJournals();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    await expect(page.getByTestId('incomplete-list-ready')).toBeVisible({
      timeout: 15000,
    });
    await expect(
      page.getByTestId(`incomplete-activity-item-${pastCanyon.id}`)
    ).toBeVisible();
    await expect(
      page.getByTestId(`incomplete-activity-item-${plannedCanyon.id}`)
    ).toBeHidden();

    // The headline "needs attention" tile counts the started activity only.
    await expect(
      page.getByTestId('logbook-stat-incomplete').getByTestId('stat-value')
    ).toHaveText('1');
  });
});

test.describe('Outdoor Logbook — dashboard widgets', () => {
  test('shows upcoming, totals, checked-out gear and templates done for seeded data', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    // Future journals appear in the upcoming widget only; past journals count
    // in the totals windows only (−10d in both windows, −100d in 365d only).
    const futureCanyon = await dataManager.createJournal({
      title: 'Future Canyon',
      content: 'An upcoming canyoning trip',
      event_date_range: { start: noonOffsetDays(7), end: noonOffsetDays(7) },
      types: ['canyoning'],
    });
    const planning = await dataManager.createJournal({
      title: 'Winter Trip Planning',
      content: 'Planning session for the winter trip',
      event_date_range: { start: noonOffsetDays(14), end: noonOffsetDays(14) },
      types: ['outdoor_planning'],
    });
    const recentCanyon = await dataManager.createJournal({
      title: 'Recent Canyon',
      content: 'A canyoning trip from last week',
      event_date_range: {
        start: noonOffsetDays(-10),
        end: noonOffsetDays(-10),
      },
      types: ['canyoning'],
    });
    await dataManager.createJournal({
      title: 'Autumn Hike',
      content: 'A bushwalk from a few months back',
      event_date_range: {
        start: noonOffsetDays(-100),
        end: noonOffsetDays(-100),
      },
      types: ['bushwalking'],
    });

    // Gear: an open checkout (window spans now) and a returned one (window
    // fully in the past) — only the open item is currently checked out.
    const openGear = await dataManager.createGearItem('Static rope 60m');
    const returnedGear = await dataManager.createGearItem('Descender');
    await dataManager.createGearUsageJournal({
      title: 'Rope out for the season',
      gearItemIds: [openGear.id],
      start: noonOffsetDays(-2),
      end: noonOffsetDays(2),
    });
    await dataManager.createGearUsageJournal({
      title: 'Descender returned',
      gearItemIds: [returnedGear.id],
      start: noonOffsetDays(-20),
      end: noonOffsetDays(-18),
    });

    // Templates: a canyoning template done twice and a caving template done
    // once, so the widget groups by type and counts per template.
    const canyonTemplate = await dataManager.createTemplate(
      'Empress Falls',
      'canyoning'
    );
    const caveTemplate = await dataManager.createTemplate('Jenolan', 'caving');
    await dataManager.createAbseilingJournal({
      title: 'Empress first run',
      templateId: canyonTemplate.id,
      start: noonOffsetDays(-30),
      end: noonOffsetDays(-30),
    });
    await dataManager.createAbseilingJournal({
      title: 'Empress second run',
      templateId: canyonTemplate.id,
      start: noonOffsetDays(-15),
      end: noonOffsetDays(-15),
    });
    await dataManager.createAbseilingJournal({
      title: 'Jenolan trip',
      templateId: caveTemplate.id,
      start: noonOffsetDays(-40),
      end: noonOffsetDays(-40),
    });

    testCleanup(async () => {
      // Targeted cleanup first — it deletes the tracked journals by id, then
      // the gear items and templates they referenced. Purging journals first
      // would leave cleanup() 404ing on ids it had already lost, drowning any
      // real cleanup failure in noise. The global purge then runs as a
      // backstop so the next test's exact-count assertions start clean.
      await dataManager.cleanup();
      await dataManager.clearAllJournals();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    // Stat row: the headline numbers over the widget grid.
    const stats = page.getByTestId('logbook-stats-ready');
    await expect(stats).toBeVisible({ timeout: 15000 });
    // The two future entries.
    await expect(
      stats.getByTestId('logbook-stat-upcoming').getByTestId('stat-value')
    ).toHaveText('2');
    // Empress Falls only: its runs are −30d and −15d, while Jenolan's −40d
    // run falls outside the 30-day window. Done twice, counted once.
    await expect(
      stats.getByTestId('logbook-stat-templates').getByTestId('stat-value')
    ).toHaveText('1');
    // Distinct outdoor journals inside the 30-day window: the −10d canyon and
    // the two Empress abseiling trips. The −40d Jenolan trip, the −100d
    // bushwalk, the future trips and the gear-usage journals are all out.
    await expect(
      stats.getByTestId('logbook-stat-activities').getByTestId('stat-value')
    ).toHaveText('3');

    // Upcoming widget: both future entries visible, soonest first; the past
    // journal stays out of the list.
    const upcoming = page.getByTestId('upcoming-ready');
    await expect(upcoming).toBeVisible({ timeout: 15000 });

    const futureItem = upcoming.getByTestId(
      `upcoming-activity-item-${futureCanyon.id}`
    );
    await expect(futureItem).toBeVisible();
    await expect(
      upcoming.getByTestId(`upcoming-activity-item-${planning.id}`)
    ).toBeVisible();
    await expect(
      upcoming.getByTestId(`upcoming-activity-item-${recentCanyon.id}`)
    ).toBeHidden();

    // Soonest first: the +7d canyon precedes the +14d planning event
    // (createJournal suffixes titles for uniqueness, so assert on the
    // returned title)
    await expect(
      upcoming.getByRole('listitem').first().getByRole('link')
    ).toHaveText(futureCanyon.title);

    // Type badges: presence, not exact sets — canyoning renders its
    // dependency-added badges too.
    await expect(futureItem.getByTestId('type-badge-canyoning')).toBeVisible();
    const planningItem = upcoming.getByTestId(
      `upcoming-activity-item-${planning.id}`
    );
    await expect(
      planningItem.getByTestId('type-badge-outdoor_planning')
    ).toBeVisible();

    // Totals widget: −10d canyon in both windows; −100d bushwalk in the
    // 365-day window only; future journals count in neither.
    const totals = page.getByTestId('totals-ready');
    await expect(totals).toBeVisible({ timeout: 15000 });
    await expect(totals.getByTestId('totals-30d-canyoning')).toHaveText('1');
    await expect(totals.getByTestId('totals-365d-canyoning')).toHaveText('1');
    await expect(totals.getByTestId('totals-30d-bushwalking')).toHaveText('0');
    await expect(totals.getByTestId('totals-365d-bushwalking')).toHaveText('1');

    // Checked-out gear widget: the open checkout is listed with its
    // checked-out-since date; the returned item is not.
    const gear = page.getByTestId('checked-out-gear-ready');
    await expect(gear).toBeVisible({ timeout: 15000 });
    const openGearItem = gear.getByTestId(
      `checked-out-gear-item-${openGear.id}`
    );
    await expect(openGearItem).toBeVisible();
    await expect(openGearItem).toContainText(openGear.name);
    await expect(openGearItem).toContainText('Checked out since');
    await expect(
      gear.getByTestId(`checked-out-gear-item-${returnedGear.id}`)
    ).toHaveCount(0);

    // Templates-done widget: grouped by template type with per-template counts.
    const templates = page.getByTestId('templates-done-ready');
    await expect(templates).toBeVisible({ timeout: 15000 });

    const canyonGroup = templates.getByTestId('templates-done-group-canyoning');
    await expect(canyonGroup).toBeVisible();
    await expect(
      canyonGroup.getByTestId(`templates-done-count-${canyonTemplate.id}`)
    ).toHaveText('Done 2 times');

    const caveGroup = templates.getByTestId('templates-done-group-caving');
    await expect(caveGroup).toBeVisible();
    await expect(
      caveGroup.getByTestId(`templates-done-count-${caveTemplate.id}`)
    ).toHaveText('Done 1 time');

    // Each template links to the templates settings section.
    await expect(
      templates
        .getByTestId(`templates-done-item-${canyonTemplate.id}`)
        .getByRole('link', { name: canyonTemplate.name })
    ).toHaveAttribute('href', '/settings#templates');

    // The upcoming entry links to the journal detail screen
    await futureItem.getByRole('link', { name: futureCanyon.title }).click();
    await expect(page).toHaveURL(new RegExp(`/journals/${futureCanyon.id}$`));
  });

  test('shows empty states when there is no outdoor activity', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );
    const contactTestHelpers = new ContactTestHelpers(page);

    await dataManager.clearAllJournals();

    testCleanup(async () => {
      await dataManager.clearAllJournals();
    });

    await contactTestHelpers.navigateToAuthenticatedPage(
      '/journals/outdoor-logbook'
    );

    const stats = page.getByTestId('logbook-stats-ready');
    await expect(stats).toBeVisible({ timeout: 15000 });
    for (const tile of ['incomplete', 'upcoming', 'templates', 'activities']) {
      await expect(
        stats.getByTestId(`logbook-stat-${tile}`).getByTestId('stat-value')
      ).toHaveText('0');
    }

    await expect(page.getByTestId('upcoming-ready')).toBeVisible({
      timeout: 15000,
    });
    await expect(page.getByTestId('upcoming-empty-state')).toBeVisible();

    await expect(page.getByTestId('totals-ready')).toBeVisible({
      timeout: 15000,
    });
    await expect(page.getByTestId('totals-empty-state')).toBeVisible();

    await expect(page.getByTestId('checked-out-gear-ready')).toBeVisible({
      timeout: 15000,
    });
    await expect(
      page.getByTestId('checked-out-gear-empty-state')
    ).toBeVisible();

    await expect(page.getByTestId('templates-done-ready')).toBeVisible({
      timeout: 15000,
    });
    await expect(page.getByTestId('templates-done-empty-state')).toBeVisible();
  });
});
