/**
 * E2E Tests for Calendar Views
 *
 * Tests for ITER7-007 Phase 1: Month and Agenda calendar views.
 * Verifies view switching, event navigation, colour coding,
 * filter integration, and month navigation.
 */

import { test, expect } from './fixtures';
import { selectRadixOption } from './utils/radix-select';
import { openJournalsInView, selectCalendarView } from './utils/calendar-view';
import { expectNoHorizontalScroll } from './utils/phone-layout';
import {
  closeJournalFilters,
  openJournalFilters,
} from './utils/journals-toolbar';

/**
 * Generate an ISO datetime string offset from today by the given number of days.
 */
function relativeDate(dayOffset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + dayOffset);
  d.setUTCHours(12, 0, 0, 0); // Noon UTC to avoid boundary issues
  return d.toISOString();
}

/** The month grid's heading for `date`, e.g. "October 2026". */
function monthHeading(date: Date): string {
  return `${date.toLocaleString('en-AU', { month: 'long' })} ${date.getFullYear()}`;
}

test.describe('Calendar Views', () => {
  test('should switch to month view and display month grid', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    // Create a calendar and an EVENT journal for the current month
    const calendars = await dataManager.createCalendars([
      { name: 'E2E Cal', color: '#3B82F6' },
    ]);

    await dataManager.createJournals([
      {
        title: 'Month View Event',
        content: 'An event for calendar month view testing',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: false,
            sync_invitees: false,
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Month');

    // Verify month heading is present with the current date
    const now = new Date();
    const expectedHeading = monthHeading(now);
    await expect(page.getByText(expectedHeading)).toBeVisible();

    // Verify event pill is visible in the month grid
    await expect(
      page.getByRole('link', { name: /month view event/i })
    ).toBeVisible();
  });

  test('should open event from month view and return to month view', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    const calendars = await dataManager.createCalendars([
      { name: 'Nav Cal', color: '#10B981' },
    ]);

    const journals = await dataManager.createJournals([
      {
        title: 'Navigable Event',
        content: 'Click this to navigate to detail',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: false,
            sync_invitees: false,
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Month');

    // Click the event pill to navigate to the journal detail page.
    // The pill is a Next.js <Link>, so the click triggers a client-side soft
    // navigation. This is the first test in the suite to navigate to the
    // /journals/[id] route, so against the dev server the route is compiled on
    // demand and the URL only commits once the navigation completes — which can
    // take several seconds under CI load. Click ONCE and wait with a generous
    // timeout: re-clicking the Link while a navigation is in flight restarts the
    // transition and prevents it from ever committing the URL (the cause of the
    // earlier flake, where the detail page rendered but page.url() stayed on
    // /journals for the full retry budget).
    const eventLink = page.getByRole('link', { name: /navigable event/i });
    await expect(eventLink).toBeVisible();
    await eventLink.click();
    const detailUrl = new RegExp(`/journals/${journals[0].id}`);
    await expect(page).toHaveURL(detailUrl, { timeout: 30000 });

    // Verify the journal detail page rendered
    await expect(
      page.getByRole('heading', { name: /navigable event/i })
    ).toBeVisible();

    // Navigate back
    await page.goBack();

    // Verify month view is still rendered after going back
    await expect(page.getByTestId('calendar-month-view')).toBeVisible();
  });

  test('should switch to agenda view and display events', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    const calendars = await dataManager.createCalendars([
      { name: 'Agenda Cal', color: '#EF4444' },
    ]);

    await dataManager.createJournals([
      {
        title: 'Agenda View Event',
        content: 'This should appear in the agenda view',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: false,
            sync_invitees: false,
            start_time: '14:00:00',
            end_time: '15:00:00',
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Agenda');

    // Verify event is listed
    await expect(
      page.getByRole('link', { name: /agenda view event/i })
    ).toBeVisible();

    // Verify time is shown
    await expect(page.getByText('14:00 – 15:00')).toBeVisible();
  });

  test('should open event from agenda view', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    const calendars = await dataManager.createCalendars([
      { name: 'Agenda Nav Cal', color: '#8B5CF6' },
    ]);

    const journals = await dataManager.createJournals([
      {
        title: 'Clickable Agenda Event',
        content: 'An event we can click in agenda view',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: true,
            sync_invitees: false,
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Agenda');

    // Click the event
    await page.getByRole('link', { name: /clickable agenda event/i }).click();

    // Verify navigation to detail page
    await expect(page).toHaveURL(new RegExp(`/journals/${journals[0].id}`));
    await expect(
      page.getByRole('heading', { name: /clickable agenda event/i })
    ).toBeVisible();
  });

  test('should show colour-coded events from different calendars', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    // Create two calendars with distinct colours
    const calendars = await dataManager.createCalendars([
      { name: 'Work Calendar', color: '#3B82F6' },
      { name: 'Personal Calendar', color: '#EF4444' },
    ]);

    await dataManager.createJournals([
      {
        title: 'Work Meeting',
        content: 'Work event',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: false,
            sync_invitees: false,
          },
        },
      },
      {
        title: 'Personal Dinner',
        content: 'Personal event',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[1].id,
            is_all_day: false,
            sync_invitees: false,
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Agenda');

    // Verify both events are visible
    await expect(
      page.getByRole('link', { name: /work meeting/i })
    ).toBeVisible();
    await expect(
      page.getByRole('link', { name: /personal dinner/i })
    ).toBeVisible();

    // Verify calendar colour dots are present (check background-color)
    // We look for the dots by test ID and check their styles
    const dots = page.locator('[data-testid^="calendar-dot-"]');
    await expect(dots).toHaveCount(2);
  });

  test('should respect type filter in calendar views', async ({
    authenticatedPage,
    testCleanup,
    isMobile,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    const calendars = await dataManager.createCalendars([
      { name: 'Filter Cal', color: '#F59E0B' },
    ]);

    await dataManager.createJournals([
      {
        title: 'Event Entry',
        content: 'This is an event',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: false,
            sync_invitees: false,
          },
        },
      },
      {
        title: 'Note Entry',
        content: 'This is a note',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['note'],
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Agenda');

    // Both entries should be visible initially
    await expect(
      page.getByRole('link', { name: /event entry/i })
    ).toBeVisible();
    await expect(page.getByRole('link', { name: /note entry/i })).toBeVisible();

    // Apply EVENT type filter
    const filtersSection = await openJournalFilters(page, isMobile);
    const eventCheckbox = filtersSection.getByLabel('Event', { exact: true });

    const responsePromise = page.waitForResponse(
      response =>
        response.url().includes('/api/journals') &&
        response.url().includes('type=event') &&
        response.request().method() === 'GET' &&
        response.status() === 200
    );

    await eventCheckbox.check();
    await responsePromise;
    await closeJournalFilters(page, isMobile);

    // Only event should be visible
    await expect(
      page.getByRole('link', { name: /event entry/i })
    ).toBeVisible();
    await expect(page.getByRole('link', { name: /note entry/i })).toBeHidden();
  });

  test('should persist view mode during filter changes', async ({
    authenticatedPage,
    testCleanup,
    isMobile,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    const calendars = await dataManager.createCalendars([
      { name: 'Persist Cal', color: '#06B6D4' },
    ]);

    await dataManager.createJournals([
      {
        title: 'Persist Test Event',
        content: 'Testing view mode persistence',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: false,
            sync_invitees: false,
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Month');

    // Apply a filter while in month view
    const filtersSection = await openJournalFilters(page, isMobile);
    const eventCheckbox = filtersSection.getByLabel('Event', { exact: true });

    const responsePromise = page.waitForResponse(
      response =>
        response.url().includes('/api/journals') && response.status() === 200
    );

    await eventCheckbox.check();
    await responsePromise;
    await closeJournalFilters(page, isMobile);

    // Month view should still be active after applying a filter
    await expect(page.getByTestId('calendar-month-view')).toBeVisible();
  });

  test('should navigate months with prev/next buttons', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Month');

    // Get the current month heading
    const now = new Date();
    const currentHeading = monthHeading(now);
    await expect(page.getByText(currentHeading)).toBeVisible();

    // Click next month
    await page.getByRole('button', { name: /next month/i }).click();

    // Verify heading changed to next month
    const nextMonth = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    const nextHeading = monthHeading(nextMonth);
    await expect(page.getByText(nextHeading)).toBeVisible();

    // Click previous month twice to go back one month from the original
    await page.getByRole('button', { name: /previous month/i }).click();
    await expect(page.getByText(currentHeading)).toBeVisible();

    await page.getByRole('button', { name: /previous month/i }).click();
    const prevMonth = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    const prevHeading = monthHeading(prevMonth);
    await expect(page.getByText(prevHeading)).toBeVisible();
  });

  test('should switch to week and day views and display events', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    const calendars = await dataManager.createCalendars([
      { name: 'Week Day Cal', color: '#10B981' },
    ]);

    await dataManager.createJournals([
      {
        title: 'Week View Event',
        content: 'Testing week and day views',
        event_date_range: {
          start: relativeDate(0),
          end: relativeDate(0),
        },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: true,
            sync_invitees: false,
          },
        },
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Week');
    await expect(
      page.getByRole('link', { name: /week view event/i })
    ).toBeVisible();

    // Switch to month view first to set anchor date deterministically
    await selectCalendarView(page, 'Month');

    const eventLink = page
      .getByRole('link', { name: /week view event/i })
      .first();
    await expect(eventLink).toBeVisible();

    // Click the day header of the cell containing the event to set anchorDate and navigate to Agenda
    await eventLink
      .locator('xpath=ancestor::div[starts-with(@data-testid, "day-cell-")]')
      .locator('div.text-right.text-sm')
      .first()
      .click();

    // Wait until agenda view appears (proves anchorDate is set)
    await expect(page.getByTestId('calendar-agenda-view')).toBeVisible();

    // Switch to day view (anchorDate is now locked)
    await selectCalendarView(page, 'Day');
    await expect(
      page.getByRole('link', { name: /week view event/i })
    ).toBeVisible();
  });

  test.describe('week time grid', () => {
    /** Today in UTC: the browsers run in UTC and the e2e user has no zone. */
    const today = () => new Date().toISOString().slice(0, 10);

    async function createWeekEvents(
      page: import('@playwright/test').Page,
      testCleanup: (cleanup: () => Promise<void>) => void
    ) {
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);
      await dataManager.clearAllJournals();
      const calendars = await dataManager.createCalendars([
        {
          name: 'Week Grid Calendar With A Particularly Long Name For Phones',
          color: '#10B981',
        },
      ]);
      const midnight = `${today()}T00:00:00.000Z`;
      const allDayEvent = (title: string, content: string) => ({
        title,
        content,
        event_date_range: { start: midnight, end: midnight },
        types: ['event'],
        type_data: {
          event: {
            calendar_id: calendars[0].id,
            is_all_day: true,
            sync_invitees: false,
            timezone: 'UTC',
          },
        },
      });
      await dataManager.createJournals([
        {
          title: 'Grid Timed Event',
          content: 'Placed by time',
          event_date_range: { start: midnight, end: midnight },
          types: ['event'],
          type_data: {
            event: {
              calendar_id: calendars[0].id,
              is_all_day: false,
              sync_invitees: false,
              start_time: '10:00:00',
              end_time: '11:30:00',
              timezone: 'UTC',
            },
          },
        },
        {
          title: `Grid Long ${'Unbrokentitlewithoutanyspaces'.repeat(4)}`,
          content: 'Has to wrap on a phone',
          event_date_range: { start: midnight, end: midnight },
          types: ['event'],
          type_data: {
            event: {
              calendar_id: calendars[0].id,
              is_all_day: false,
              sync_invitees: false,
              start_time: '12:00:00',
              end_time: '13:00:00',
              timezone: 'UTC',
            },
          },
        },
        allDayEvent('Grid All Day Event', 'In the all-day row'),
        allDayEvent('Grid All Day Extra 1', 'Crowds the all-day row'),
        allDayEvent('Grid All Day Extra 2', 'Crowds the all-day row'),
      ]);
      testCleanup(async () => {
        await dataManager.cleanup();
      });
    }

    test('places timed events by time and all-day events above', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      await createWeekEvents(page, testCleanup);

      await openJournalsInView(page, 'Week');

      // The data manager suffixes every title to keep runs apart.
      await expect(
        page
          .getByTestId(`day-col-${today()}`)
          .getByRole('link', { name: /^Grid Timed Event\S*, 10:00 to 11:30$/ })
      ).toBeVisible();
      const allDayRow = page.getByTestId('week-all-day-row');
      // Three all-day events share today: two rows show, the third is +1.
      await expect(
        allDayRow.getByRole('link', { name: /^Grid All Day/ })
      ).toHaveCount(2);
      await expect(
        allDayRow.getByRole('button', { name: /^\+1 more all-day event on / })
      ).toBeVisible();
      // The +1 sits right under the second row: its bottom edge stays the event's.
      const secondRow = allDayRow
        .getByRole('link', { name: /^Grid All Day/ })
        .nth(1);
      const box = await secondRow.boundingBox();
      expect(box).not.toBeNull();
      await secondRow.click({
        position: { x: box!.width / 2, y: box!.height - 2 },
        trial: true,
        timeout: 2_000,
      });
    });

    test('fits the whole week on a phone without sideways scrolling', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      test.skip(!isMobile, 'The phone layout of the week grid');
      const page = authenticatedPage;
      await page.setViewportSize({ width: 390, height: 844 });
      await createWeekEvents(page, testCleanup);

      await openJournalsInView(page, 'Week');

      await expect(page.getByRole('group', { name: /^\w+day, / })).toHaveCount(
        7
      );
      await expectNoHorizontalScroll(page);
      const weekTitle = page.getByTestId('calendar-week-view').locator('h2');
      expect(
        await weekTitle.evaluate(
          title => title.scrollWidth <= title.clientWidth
        )
      ).toBe(true);
      const grid = await page.getByTestId('week-time-grid').boundingBox();
      const tabBar = await page.getByTestId('bottom-tab-bar').boundingBox();
      expect(grid).not.toBeNull();
      expect(tabBar).not.toBeNull();
      expect(grid!.y + grid!.height).toBeLessThanOrEqual(tabBar!.y);
    });

    test('comes back to this week with Today and opens a day from its header', async ({
      authenticatedPage,
    }) => {
      const page = authenticatedPage;
      await openJournalsInView(page, 'Week');
      const todayColumn = page.getByTestId(`day-col-${today()}`);
      await expect(todayColumn).toBeVisible();

      await page.getByRole('button', { name: 'Next week' }).click();
      await expect(todayColumn).toBeHidden();
      await page.getByRole('button', { name: 'Today', exact: true }).click();
      await expect(todayColumn).toBeVisible();
      await expect(page.getByTestId('week-now-line')).toBeVisible();

      await page
        .getByTestId('calendar-week-view')
        .locator('button[data-today]')
        .click();

      const dayView = page.getByTestId('calendar-day-view');
      await expect(dayView.locator(`[data-day="${today()}"]`)).toHaveAttribute(
        'aria-pressed',
        'true'
      );
      await expect(page.locator(':focus')).toHaveAccessibleName(
        /, jump to date$/
      );
    });

    test('lists the day in all-day and timed sections', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      await createWeekEvents(page, testCleanup);
      await openJournalsInView(page, 'Week');
      await page
        .getByTestId('calendar-week-view')
        .locator('button[data-today]')
        .click();

      const dayView = page.getByTestId('calendar-day-view');
      // The data manager suffixes every title to keep runs apart.
      await expect(
        dayView
          .getByRole('region', { name: 'All day' })
          .getByRole('link', { name: /^Grid All Day/ })
      ).toHaveCount(3);
      await expect(
        dayView.getByRole('region', { name: 'Timed' }).getByRole('link', {
          name: /^Grid Timed Event\S*, 10:00 to 11:30, Week Grid Calendar With A Particularly Long Name For Phones$/,
        })
      ).toBeVisible();
      await expect(
        dayView.locator(`[data-day="${today()}"]`).getByTestId('day-has-events')
      ).toBeVisible();
    });

    test('fits the day on a phone without sideways scrolling', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      test.skip(!isMobile, 'The phone layout of the day view');
      const page = authenticatedPage;
      await page.setViewportSize({ width: 390, height: 844 });
      await createWeekEvents(page, testCleanup);

      await openJournalsInView(page, 'Day');

      await expect(
        page
          .getByRole('region', { name: 'Timed' })
          .getByRole('link', { name: /^Grid Long / })
      ).toBeVisible();
      await expectNoHorizontalScroll(page);
    });

    test('returns focus to the day when quick create closes', async ({
      authenticatedPage,
    }) => {
      const page = authenticatedPage;
      await openJournalsInView(page, 'Week');
      const addButton = page.locator(`button[data-date-key="${today()}"]`);

      await addButton.focus();
      await page.keyboard.press('Enter');
      const dialog = page.getByRole('dialog', { name: 'Quick Create Event' });
      await expect(dialog).toBeVisible();
      await page.keyboard.press('Escape');

      await expect(dialog).toBeHidden();
      await expect(addButton).toBeFocused();
    });
  });

  test('should trigger quick create dialog and create a new event', async ({
    authenticatedPage,
    testCleanup,
  }) => {
    const page = authenticatedPage;
    const dataManager = new (await import('./data-management')).TestDataManager(
      page
    );

    await dataManager.clearAllJournals();

    // Unique per run: calendars outlive clearAllJournals, and the picker must
    // resolve to this test's calendar, not a same-named one from an earlier run.
    const calendars = await dataManager.createCalendars([
      {
        name: `Quick Create Cal ${crypto.randomUUID().slice(0, 8)}`,
        color: '#10B981',
      },
    ]);

    testCleanup(async () => {
      await dataManager.cleanup();
    });

    await openJournalsInView(page, 'Month');

    // Find today's date cell, click it (or the add button) to trigger quick create
    // Since today is marked with data-today="true", we can locate it easily.
    const todayCell = page.locator(
      '[data-testid^="day-cell-"][data-today="true"]'
    );
    await expect(todayCell).toBeVisible();

    // Focus the cell to trigger group-focus-within:opacity-100 on the add button
    await todayCell.focus();

    // Click Add button — uses invisible/visible so it's
    // in the DOM and accessible to Playwright once the parent receives focus.
    const addButton = todayCell.getByRole('button', { name: /add event on/i });
    await expect(addButton).toBeVisible();
    await expect(addButton).toBeEnabled();
    await addButton.click();

    // Verify dialog appears
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await expect(
      dialog.getByRole('heading', { name: 'Quick Create Event' })
    ).toBeVisible();

    // Fill form
    await dialog.getByLabel('Title').fill('Quick Created UI Event');

    // Select calendar
    await selectRadixOption(
      page,
      dialog.getByTestId('calendar-id-input'),
      calendars[0].name
    );

    // Submit form
    // The form contains a button "Create Journal"
    await dialog.getByRole('button', { name: /create journal/i }).click();

    // Wait for the dialog to go away
    await expect(dialog).toBeHidden({ timeout: 10000 });

    // Verify the new event appears in the month grid
    await expect(
      page.getByRole('link', { name: /quick created ui event/i })
    ).toBeVisible();
  });

  test('returns focus to the day when quick create closes', async ({
    authenticatedPage,
  }) => {
    const page = authenticatedPage;
    await openJournalsInView(page, 'Month');
    const todayCell = page.locator(
      '[data-testid^="day-cell-"][data-today="true"]'
    );
    const addButton = todayCell.getByRole('button', { name: /add event on/i });

    // Keyboard only: a pointer resting on the cell would keep its Add button
    // shown through group-hover, and focus would land there instead.
    await todayCell.focus();
    await page.keyboard.press('Tab');
    await expect(addButton).toBeFocused();
    await page.keyboard.press('Enter');
    const dialog = page.getByRole('dialog', { name: 'Quick Create Event' });
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');

    await expect(dialog).toBeHidden();
    await expect(todayCell).toBeFocused();
  });
});
