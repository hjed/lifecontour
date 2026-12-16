/**
 * E2E Tests for Journal List Page
 *
 * Tests the integration of JournalList and JournalFilters components
 * in the /journals page.
 */

import { Locator, Page } from '@playwright/test';
import { test, expect } from './fixtures';
import { waitForContactSearchIndexing } from './utils/test-helpers';
import { reachForMoreJournals } from './utils/journal-list-scroll';
import { selectCalendarView } from './utils/calendar-view';
import {
  expectNoHorizontalScroll,
  expectTouchTarget,
} from './utils/phone-layout';
import {
  clearJournalFilters,
  closeJournalFilters,
  journalSearchValue,
  openJournalFilters,
  openJournalAction,
  searchJournals,
  withJournalFilters,
} from './utils/journals-toolbar';

/**
 * Whether a `/api/journals` request asks for days before the initial window
 * (today±3), i.e. a previous page fetched when the reader pages into the past.
 */
function isPreviousJournalsPage(url: string): boolean {
  const { pathname, searchParams } = new URL(url);
  const start = searchParams.get('start_date') ?? '9999-12-31';
  return (
    pathname.endsWith('/api/journals') && start <= relativeDate(-5).slice(0, 10)
  );
}

/**
 * Hold previous-page journal requests until `release()` is called, so a test
 * can make older days land at an exact moment. Requests pass through to the
 * real backend once released; every other journals request is untouched.
 */
async function holdPreviousJournalsPage(
  page: Page
): Promise<{ heldCount: () => number; release: () => void }> {
  let held = 0;
  let release: () => void = () => undefined;
  const released = new Promise<void>(resolve => {
    release = resolve;
  });
  await page.route(
    url => isPreviousJournalsPage(url.toString()),
    async route => {
      held += 1;
      await released;
      await route.continue();
    }
  );
  return { heldCount: () => held, release };
}

/**
 * Generate an ISO datetime string offset from today by the given number of days.
 * Journals must use dates near "today" so they appear in the initial
 * date-window chunk loaded by the infinite scroll hook (~7 days around today).
 */
function relativeDate(dayOffset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + dayOffset);
  d.setUTCHours(12, 0, 0, 0); // Noon UTC to avoid boundary issues
  return d.toISOString();
}

test.describe('Journal List Page', () => {
  test.describe('Basic Display', () => {
    test('should display journals when data exists', async ({
      journalsWithData,
    }) => {
      const { page, journals } = journalsWithData;

      // Navigate to journals page
      await page.goto('/journals');

      // Wait for page to load
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Verify page title
      await expect(page.locator('h1')).toContainText('Journals');

      // Verify journals are displayed
      for (const journal of journals) {
        // Check if journal title is visible
        await expect(
          page.getByRole('heading', { name: journal.title })
        ).toBeVisible();
      }
    });

    // Note: the 'No journals found' empty state is unit-tested in
    // app/journals/__tests__/page.test.tsx; asserting it here required the
    // emptyJournalsPage fixture to delete every journal one-by-one.
  });

  test.describe('Filtering', () => {
    test('should toggle filters visibility', async ({
      journalsWithData,
      isMobile,
    }) => {
      test.skip(isMobile, 'Phones open the filters in a sheet instead');
      const { page } = journalsWithData;

      await page.goto('/journals');
      // The AuthGuard loading card is itself a <main>, so waiting on `main`
      // resolves before the journals page has even mounted — and the list then
      // scrolls itself to today once its data lands, swallowing any click made
      // in that window. Every other test in this file waits on the list's own
      // readiness signal; this one was the outlier.
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      const filterToggle = page.getByRole('button', { name: /filter/i });
      const filtersSection = page.locator('[data-testid="journal-filters"]');

      // Toggle filters off
      await expect(filterToggle).toBeVisible();
      await filterToggle.click();
      await expect(filtersSection).toBeHidden();

      // Toggle filters back on
      await filterToggle.click();
      await expect(filtersSection).toBeVisible();
      await expect(
        filtersSection.getByText(/date range/i).first()
      ).toBeVisible();
    });

    test('should filter journals by search text', async ({
      journalsWithData,
      isMobile,
    }) => {
      const { page, journals } = journalsWithData;

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Wait for journals to be indexed in MeiliSearch
      // The outbox processor runs every 10 seconds, so we retry this check
      // with Playwright's toPass polling until journals are indexed or timeout expires
      await expect(async () => {
        const response = await page.evaluate(async () => {
          try {
            const res = await fetch(
              '/api/journals/search?q=Weekend&limit=20&page=1'
            );
            if (!res.ok) return { ok: false, count: 0 };
            const data = await res.json();
            return { ok: true, count: data.data?.length || 0 };
          } catch {
            return { ok: false, count: 0 };
          }
        });
        expect(response.ok).toBe(true);
        expect(response.count).toBeGreaterThan(0);
      }).toPass({ timeout: 15000 });

      // Verify all journals are initially visible
      for (const journal of journals) {
        await expect(
          page.getByRole('heading', {
            name: new RegExp(journal.title, 'i'),
          })
        ).toBeVisible();
      }

      // Search for a specific journal by title
      // Use just "Weekend" to search for the first journal (Weekend Hike_xxx)
      await searchJournals(page, isMobile, 'Weekend');

      // Wait for the search to complete by checking that the matching journal is visible
      // This implicitly waits for the debounce and API call to complete
      const weekendHeading = page.getByRole('heading', {
        name: /Weekend Hike/i,
      });

      await expect(weekendHeading).toBeVisible({ timeout: 30000 });

      // Verify non-matching journal is not visible (Team Meeting)
      await expect(
        page.getByRole('heading', {
          name: /Team Meeting/i,
        })
      ).toBeHidden();

      // Clear search
      await clearJournalFilters(page, isMobile);
      expect(await journalSearchValue(page, isMobile)).toBe('');

      // Verify all journals are visible again
      for (const journal of journals) {
        await expect(
          page.getByRole('heading', {
            name: new RegExp(journal.title, 'i'),
          })
        ).toBeVisible();
      }
    });

    test('should filter journals by type', async ({
      journalsWithData,
      isMobile,
    }) => {
      const { page, journals } = journalsWithData;

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Verify all journals are initially visible
      for (const journal of journals) {
        await expect(
          page.getByRole('heading', {
            name: new RegExp(journal.title, 'i'),
          })
        ).toBeVisible();
      }

      // Find the type filter checkbox within the filters section
      const filtersSection = await openJournalFilters(page, isMobile);
      const noteCheckbox = filtersSection.getByLabel('Note');

      // Check the NOTE type checkbox and wait for API response
      await expect(async () => {
        const responsePromise = page.waitForResponse(
          response =>
            response.url().includes('/api/journals') &&
            response.url().includes('type=note') &&
            response.status() === 200,
          { timeout: 3000 }
        );
        if ((await noteCheckbox.getAttribute('aria-checked')) !== 'true') {
          await noteCheckbox.click();
        }
        await responsePromise;
      }).toPass({ timeout: 10000 });
      await closeJournalFilters(page, isMobile);

      // Verify only note type journals are shown
      const noteJournal = journals.find(j => j.types?.includes('note'));
      if (noteJournal) {
        await expect(
          page.getByRole('heading', {
            name: new RegExp(noteJournal.title, 'i'),
          })
        ).toBeVisible();
      }

      // Verify non-note journals are not shown
      const nonNoteJournal = journals.find(j => !j.types?.includes('note'));
      if (nonNoteJournal) {
        await expect(
          page.getByRole('heading', {
            name: new RegExp(nonNoteJournal.title, 'i'),
          })
        ).toBeHidden();
      }
    });

    test('should combine search with type filter', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing data
      await dataManager.clearAllJournals();

      // Create a calendar for EVENT journals
      const calendars = await dataManager.createCalendars([
        { name: 'Test Calendar', color: '#FF0000' },
      ]);

      // Create journals with different types
      await dataManager.createJournals([
        {
          title: 'Meeting Notes',
          content: 'Discussion about project timeline',
          event_date_range: {
            start: relativeDate(-2),
            end: relativeDate(-2),
          },
          // NOTE type (default)
        },
        {
          title: 'Team Meeting',
          content: 'Weekly sync with the team',
          event_date_range: {
            start: relativeDate(-1),
            end: relativeDate(-1),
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
          title: 'Random Note',
          content: 'Some random thoughts',
          event_date_range: {
            start: relativeDate(0),
            end: relativeDate(0),
          },
          // NOTE type (default)
        },
      ]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Wait for journals to be indexed in MeiliSearch
      // Increased timeout to 30 seconds to handle indexing delays when running as part of full test suite
      await expect(async () => {
        const response = await page.evaluate(async () => {
          try {
            const res = await fetch(
              '/api/journals/search?q=Meeting&limit=20&page=1'
            );
            if (!res.ok) return { ok: false, count: 0, titles: [] };
            const data = await res.json();
            const titles = (data.data ?? []).map(
              (j: { attributes?: { title?: string } }) =>
                j.attributes?.title ?? ''
            );
            return { ok: true, count: titles.length, titles };
          } catch {
            return { ok: false, count: 0, titles: [] };
          }
        });

        expect(response.ok).toBe(true);
        expect(response.count).toBeGreaterThanOrEqual(2);

        const titles: string[] = response.titles ?? [];
        const hasMeetingNotes = titles.some(t =>
          t.toLowerCase().includes('meeting notes')
        );
        const hasTeamMeeting = titles.some(t =>
          t.toLowerCase().includes('team meeting')
        );

        expect(hasMeetingNotes).toBe(true);
        expect(hasTeamMeeting).toBe(true);
      }).toPass({ timeout: 30000 });

      // Search for "Meeting" - should match both "Meeting Notes" and "Team Meeting"
      await searchJournals(page, isMobile, 'Meeting');

      // Wait for search results
      const meetingNotesHeading = page.getByRole('heading', {
        name: /Meeting Notes/i,
      });
      await expect(meetingNotesHeading).toBeVisible({ timeout: 30000 });

      const teamMeetingHeading = page.getByRole('heading', {
        name: /Team Meeting/i,
      });
      await expect(teamMeetingHeading).toBeVisible({ timeout: 30000 });

      // Now filter by EVENT type - should only show "Team Meeting"
      const filtersSection = await openJournalFilters(page, isMobile);
      const eventCheckbox = filtersSection.getByLabel('Event', { exact: true });

      await expect(async () => {
        const responsePromise = page.waitForResponse(
          response =>
            response.url().includes('/api/journals/search') &&
            response.url().includes('types=event') &&
            response.status() === 200,
          { timeout: 3000 }
        );
        if ((await eventCheckbox.getAttribute('aria-checked')) !== 'true') {
          await eventCheckbox.click();
        }
        await responsePromise;
      }).toPass({ timeout: 10000 });
      await closeJournalFilters(page, isMobile);

      // Should only show "Team Meeting" (EVENT type with "Meeting" in title)
      await expect(
        page.getByRole('heading', { name: /Team Meeting/i })
      ).toBeVisible();

      // "Meeting Notes" should not be visible (NOTE type, not EVENT)
      await expect(
        page.getByRole('heading', { name: /Meeting Notes/i })
      ).toBeHidden();

      // "Random Note" should not be visible (doesn't match search)
      await expect(
        page.getByRole('heading', { name: /Random Note/i })
      ).toBeHidden();
    });

    test('should filter journals by date range', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing journals
      await dataManager.clearAllJournals();

      // Use dates relative to today so they appear in the initial chunk window.
      // We place all three journals within a few days of today so the infinite
      // scroll loads them, then apply a date range that includes only one.
      const today = new Date();
      const day1 = new Date(today);
      day1.setUTCDate(today.getUTCDate() - 2);
      const day2 = new Date(today);
      // day2 = today (no offset needed)
      const day3 = new Date(today);
      day3.setUTCDate(today.getUTCDate() + 2);

      const journals = await dataManager.createJournals([
        {
          title: 'Earlier Journal',
          content: 'This happened 2 days ago',
          event_date_range: {
            start: day1.toISOString(),
            end: day1.toISOString(),
          },
          types: ['note'],
        },
        {
          title: 'Middle Journal',
          content: 'This happened today',
          event_date_range: {
            start: day2.toISOString(),
            end: day2.toISOString(),
          },
          types: ['note'],
        },
        {
          title: 'Later Journal',
          content: 'This will happen in 2 days',
          event_date_range: {
            start: day3.toISOString(),
            end: day3.toISOString(),
          },
          types: ['note'],
        },
      ]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Wait for at least one journal to appear to ensure data finishes loading instead of using networkidle
      await expect(
        page.getByRole('heading', { name: new RegExp(journals[0].title, 'i') })
      ).toBeVisible({ timeout: 15000 });

      // Verify all journals are initially visible (scrolling into view for mobile viewports)
      for (const journal of journals) {
        const heading = page.getByRole('heading', {
          name: new RegExp(journal.title, 'i'),
        });

        await expect(heading).toBeVisible({ timeout: 30000 });
      }

      // Open date range filter popover. Addressed by test id rather than by its
      // accessible name, because that name *is* the selected range: it changes
      // from "Pick a date range" to the dates as soon as one is chosen, and the
      // assertions below are about exactly that text.
      const filtersSection = await openJournalFilters(page, isMobile);
      const dateRangeButton = filtersSection.getByTestId(
        'journal-date-range-trigger'
      );
      await dateRangeButton.click();

      // Wait for calendar to be visible
      await page.waitForSelector('[role="grid"]', { state: 'visible' });

      // Format the target dates for the calendar picker accessibility labels
      // The calendar buttons use labels like "9 April 2026"
      const monthNames = [
        'January',
        'February',
        'March',
        'April',
        'May',
        'June',
        'July',
        'August',
        'September',
        'October',
        'November',
        'December',
      ];

      // How the trigger button renders a chosen date: `dd MMM yyyy` in en-AU,
      // so the day is zero-padded and the month is the three-letter form. The
      // calendar *cells* use the long form ("29 August 2026"), which is why the
      // two are built separately rather than one being derived from the other.
      const displayDate = (date: Date) =>
        `${String(date.getUTCDate()).padStart(2, '0')} ` +
        `${monthNames[date.getUTCMonth()].slice(0, 3)} ` +
        `${date.getUTCFullYear()}`;

      // Build the accessible name for the start/end date buttons
      // We want a range that only includes day2 (yesterday) but not day1 or day3
      const rangeStart = new Date(day2);
      rangeStart.setUTCDate(rangeStart.getUTCDate() - 1);
      const rangeEnd = new Date(day2);
      rangeEnd.setUTCDate(rangeEnd.getUTCDate() + 1);

      // Ensure the grid for the range start month is visible
      const startMonthName = `${monthNames[rangeStart.getUTCMonth()]} ${rangeStart.getUTCFullYear()}`;
      const startGrid = page.getByRole('grid', { name: startMonthName });
      // Navigate to the correct month if needed
      while (!(await startGrid.isVisible())) {
        const currentGrids = await page.getByRole('grid').allTextContents();
        await page
          .getByRole('button', { name: 'Go to the Previous Month' })
          .click();

        await expect(page.getByRole('grid')).not.toHaveText(currentGrids, {
          timeout: 5000,
        });
      }

      const startLabel = `${rangeStart.getUTCDate()} ${monthNames[rangeStart.getUTCMonth()]} ${rangeStart.getUTCFullYear()}`;
      await startGrid
        .getByRole('button', { name: new RegExp(`\\b${startLabel}\\b`) })
        .click();

      // Wait for that first click to be committed before touching the calendar
      // again. In range mode the first click selects a *single-day* range —
      // `{ from, to }` both set — which re-renders every cell in both months to
      // paint the selection. Clicking the end date into that re-render is how
      // this test used to fail on Firefox: Playwright reported the click as
      // successful, React had already replaced the node, and no handler ever
      // ran, so the range stayed at one day and the filtered list came back
      // empty. Gating on the trigger's own text is the narrowest signal that the
      // state actually moved.
      await expect(dateRangeButton).toHaveText(
        new RegExp(
          `${displayDate(rangeStart)}\\s*-\\s*${displayDate(rangeStart)}`
        )
      );

      // Ensure the grid for the range end month is visible
      const endMonthName = `${monthNames[rangeEnd.getUTCMonth()]} ${rangeEnd.getUTCFullYear()}`;
      const endGrid = page.getByRole('grid', { name: endMonthName });
      while (!(await endGrid.isVisible())) {
        const currentGrids = await page.getByRole('grid').allTextContents();
        await page
          .getByRole('button', { name: 'Go to the Next Month' })
          .click();

        await expect(page.getByRole('grid')).not.toHaveText(currentGrids, {
          timeout: 5000,
        });
      }

      const endLabel = `${rangeEnd.getUTCDate()} ${monthNames[rangeEnd.getUTCMonth()]} ${rangeEnd.getUTCFullYear()}`;
      const fullRangeText = new RegExp(
        `${displayDate(rangeStart)}\\s*-\\s*${displayDate(rangeEnd)}`
      );

      // The end click can be swallowed the same way the start click could:
      // painting the single-day selection re-renders the cells, and a click
      // into that re-render reports success without any handler running (it
      // failed exactly so in CI even with the commit-gate above). Retry it
      // level-triggered on the trigger's own text — click only while the range
      // still reads single-day, so a landed click is never repeated (a third
      // click in range mode would restart the selection). The completed-range
      // assertion doubles as the wait; a `waitForResponse` on `end_date` could
      // never gate this, since the first click already sends one.
      await expect(async () => {
        if (!fullRangeText.test((await dateRangeButton.textContent()) ?? '')) {
          await endGrid
            .getByRole('button', { name: new RegExp(`\\b${endLabel}\\b`) })
            .click({ timeout: 2000 });
        }
        await expect(dateRangeButton).toHaveText(fullRangeText, {
          timeout: 2000,
        });
      }).toPass({ timeout: 15000 });

      // The range popover stays open after the second date.
      await page.keyboard.press('Escape');
      await expect(dateRangeButton).toHaveAttribute('aria-expanded', 'false');
      await closeJournalFilters(page, isMobile);

      // Verify only the Middle journal is visible (day2 is within the range)
      await expect(
        page.getByRole('heading', { name: /Middle Journal/i })
      ).toBeVisible();

      // Verify the other journals are not visible (outside the selected range)
      await expect(
        page.getByRole('heading', { name: /Earlier Journal/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Later Journal/i })
      ).toBeHidden();
    });

    test('should filter journals by contact', async ({
      authenticatedPage,
      isMobile,
      testCleanup,
    }) => {
      if (isMobile) test.skip();
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing data
      await dataManager.clearAllJournals();
      await dataManager.clearAllContacts();

      // Create test contacts
      const contacts = await dataManager.createContacts([
        { firstName: 'Alice', lastName: 'Smith' },
        { firstName: 'Bob', lastName: 'Jones' },
      ]);

      // Create journals with different contacts
      const journals = await dataManager.createJournals([
        {
          title: 'Meeting with Alice',
          content: 'Discussed project plans',
          event_date_range: {
            start: relativeDate(-2),
            end: relativeDate(-2),
          },
          types: ['note'],
          contacts: [
            { contact_id: contacts[0].id, relationship_type: 'PARTICIPANT' },
          ],
        },
        {
          title: 'Meeting with Bob',
          content: 'Reviewed quarterly goals',
          event_date_range: {
            start: relativeDate(-1),
            end: relativeDate(-1),
          },
          types: ['note'],
          contacts: [
            { contact_id: contacts[1].id, relationship_type: 'PARTICIPANT' },
          ],
        },
        {
          title: 'Solo Work',
          content: 'Working alone',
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

      // Wait for MeiliSearch to index the contacts before searching
      await waitForContactSearchIndexing(
        page,
        contacts[0].firstName,
        `${contacts[0].firstName} ${contacts[0].lastName}`
      );

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Verify all journals are initially visible
      for (const journal of journals) {
        await expect(
          page.getByRole('heading', { name: new RegExp(journal.title, 'i') })
        ).toBeVisible();
      }

      // Use contact filter combobox - find by role and placeholder
      // Use the unique firstName (e.g. Alice_60417bb1) to avoid matching
      // stale MeiliSearch entries from previous test runs/retries
      const contactCombobox = page.getByRole('combobox', {
        name: /search for a contact/i,
      });
      await contactCombobox.click();
      await contactCombobox.fill(contacts[0].firstName);

      // Wait for search results to appear by waiting for the option to be visible
      const aliceOption = page.getByRole('option', {
        name: new RegExp(
          `${contacts[0].firstName}.*${contacts[0].lastName}`,
          'i'
        ),
      });
      await expect(aliceOption).toBeVisible();

      // Start waiting for API response before clicking the contact
      const responsePromise = page.waitForResponse(
        response =>
          response.url().includes('/api/journals') &&
          response.url().includes('contact_id') &&
          response.status() === 200 &&
          response.request().method() === 'GET'
      );

      // Select Alice - this triggers the API call
      await aliceOption.click();

      // Wait for the API response to complete
      await responsePromise;

      // Verify only Alice's journal is shown
      const aliceHeading = page.getByRole('heading', {
        name: /Meeting with Alice/i,
      });
      await expect(aliceHeading).toBeVisible({ timeout: 30000 });

      // Verify contact name is visible on the journal card
      await expect(
        page
          .getByRole('link', {
            name: new RegExp(
              `View ${contacts[0].firstName}.*${contacts[0].lastName}`,
              'i'
            ),
          })
          .first()
      ).toBeVisible();

      // Verify other journals are not visible
      await expect(
        page.getByRole('heading', { name: /Meeting with Bob/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Solo Work/i })
      ).toBeHidden();
    });

    test('should filter journals by tag', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing data
      await dataManager.clearAllJournals();

      // Create journal tags
      const tags = await dataManager.createJournalTags([
        { name: 'Work', color: '#FF0000' },
        { name: 'Personal', color: '#00FF00' },
      ]);

      // Create journals
      const journals = await dataManager.createJournals([
        {
          title: 'Work Meeting',
          content: 'Quarterly review',
          event_date_range: {
            start: relativeDate(-2),
            end: relativeDate(-2),
          },
        },
        {
          title: 'Personal Note',
          content: 'Weekend plans',
          event_date_range: {
            start: relativeDate(-1),
            end: relativeDate(-1),
          },
        },
        {
          title: 'Mixed Journal',
          content: 'Both work and personal',
          event_date_range: {
            start: relativeDate(0),
            end: relativeDate(0),
          },
        },
      ]);

      // Assign tags to journals
      await dataManager.assignTagsToJournal(journals[0].id, [tags[0].id]); // Work tag
      await dataManager.assignTagsToJournal(journals[1].id, [tags[1].id]); // Personal tag
      await dataManager.assignTagsToJournal(journals[2].id, [
        tags[0].id,
        tags[1].id,
      ]); // Both tags

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Verify all journals are initially visible
      await expect(
        page.getByRole('heading', { name: /Work Meeting/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Personal Note/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Mixed Journal/i })
      ).toBeVisible();

      const workHeading = page.getByRole('heading', { name: /Work Meeting/i });
      const personalHeading = page.getByRole('heading', {
        name: /Personal Note/i,
      });
      const mixedHeading = page.getByRole('heading', {
        name: /Mixed Journal/i,
      });

      // Each toggle below is a single click asserted through the UI rather than
      // through `waitForResponse`. Clearing a filter restores the unfiltered
      // React Query key that was already fetched on page load, so the list can
      // come straight from cache and no request is guaranteed to be sent — a
      // network wait there can only time out. Retrying the click is unsound for
      // the same reason: once the checkbox has flipped, the retry skips the
      // click and waits on a response that will never arrive.
      //
      // The negative assertion comes first after a filter is applied. The list
      // still shows the previous, unfiltered results until the refetch lands,
      // so asserting the expected-visible journals first would pass against
      // stale content and prove nothing; the hidden assertion is the one that
      // actually waits for the filtered result.

      // Filter by Work tag (use the exact tag name returned from creation)
      await withJournalFilters(page, isMobile, async panel => {
        const workCheckbox = panel.getByLabel(tags[0].name);
        await expect(workCheckbox).toHaveAttribute('aria-checked', 'false');
        await workCheckbox.click();
        await expect(workCheckbox).toHaveAttribute('aria-checked', 'true');
      });

      // Verify only journals with Work tag are visible
      await expect(personalHeading).toBeHidden({ timeout: 30000 });
      await expect(workHeading).toBeVisible({ timeout: 30000 });
      await expect(mixedHeading).toBeVisible({ timeout: 30000 });

      // Uncheck Work tag
      await withJournalFilters(page, isMobile, async panel => {
        const workCheckbox = panel.getByLabel(tags[0].name);
        await workCheckbox.click();
        await expect(workCheckbox).toHaveAttribute('aria-checked', 'false');
      });

      // Wait for all journals to be visible again. Every list assertion in this
      // test waits on the same thing — a filter change refetching — so they all
      // carry the same budget rather than some falling back to the 15s default.
      await expect(personalHeading).toBeVisible({ timeout: 30000 });
      await expect(workHeading).toBeVisible({ timeout: 30000 });
      await expect(mixedHeading).toBeVisible({ timeout: 30000 });

      // Filter by Personal tag (use the exact tag name returned from creation)
      await withJournalFilters(page, isMobile, async panel => {
        const personalCheckbox = panel.getByLabel(tags[1].name);
        await expect(personalCheckbox).toHaveAttribute('aria-checked', 'false');
        await personalCheckbox.click();
        await expect(personalCheckbox).toHaveAttribute('aria-checked', 'true');
      });

      // Verify only journals with Personal tag are visible
      await expect(workHeading).toBeHidden({ timeout: 30000 });
      await expect(personalHeading).toBeVisible({ timeout: 30000 });
      await expect(mixedHeading).toBeVisible({ timeout: 30000 });
    });

    test('should include child-tagged journals when filtering by a parent tag', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      const [parentTag] = await dataManager.createJournalTags([
        { name: 'Outdoors', color: '#FF0000' },
      ]);
      const childTag = await dataManager.createJournalTag({
        name: 'Climbing',
        color: '#00FF00',
        parent_id: parentTag.id,
      });

      const journals = await dataManager.createJournals([
        {
          title: 'Crag Day',
          content: 'Tagged with the child tag only',
          event_date_range: { start: relativeDate(-1), end: relativeDate(-1) },
        },
        {
          title: 'Untagged Errand',
          content: 'No tags at all',
          event_date_range: { start: relativeDate(0), end: relativeDate(0) },
        },
      ]);

      await dataManager.assignTagsToJournal(journals[0].id, [childTag.id]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      const filtersSection = await openJournalFilters(page, isMobile);
      await expect(filtersSection.getByText(parentTag.name)).toBeVisible();

      const parentCheckbox = filtersSection.getByLabel(parentTag.name);
      await expect(parentCheckbox).toHaveAttribute('aria-checked', 'false');

      // The click can be swallowed while the tag list settles: Playwright
      // reports it done, no handler runs, and a `waitForResponse` armed
      // beforehand then times out although the page is fine (it failed exactly
      // so on Firefox in CI). Retry level-triggered on the checkbox's own
      // state — click only while it still reads unchecked, so a landed click
      // is never repeated (a second one would clear the filter).
      await expect(async () => {
        if ((await parentCheckbox.getAttribute('aria-checked')) !== 'true') {
          await parentCheckbox.click({ timeout: 2000 });
        }
        await expect(parentCheckbox).toHaveAttribute('aria-checked', 'true', {
          timeout: 2000,
        });
      }).toPass({ timeout: 15000 });
      await closeJournalFilters(page, isMobile);

      // The list assertions double as the wait for the filtered fetch. The
      // negative one goes first: the list still shows the unfiltered results
      // until the refetch lands, and Crag Day is in those too, so asserting it
      // visible first would pass against stale content and prove nothing.
      await expect(
        page.getByRole('heading', { name: /Untagged Errand/i })
      ).toBeHidden({ timeout: 30000 });
      // The journal carries only the child tag, but the parent filter expands
      // to descendants server-side (ITER17-002 Phase 1).
      await expect(
        page.getByRole('heading', { name: /Crag Day/i })
      ).toBeVisible();
    });

    test('should return the union of journals when multiple tags are selected', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      const tags = await dataManager.createJournalTags([
        { name: 'Alpha', color: '#FF0000' },
        { name: 'Beta', color: '#00FF00' },
      ]);

      const journals = await dataManager.createJournals([
        {
          title: 'Alpha Entry',
          content: 'Tagged Alpha',
          event_date_range: { start: relativeDate(-2), end: relativeDate(-2) },
        },
        {
          title: 'Beta Entry',
          content: 'Tagged Beta',
          event_date_range: { start: relativeDate(-1), end: relativeDate(-1) },
        },
        {
          title: 'Control Entry',
          content: 'Untagged',
          event_date_range: { start: relativeDate(0), end: relativeDate(0) },
        },
      ]);

      await dataManager.assignTagsToJournal(journals[0].id, [tags[0].id]);
      await dataManager.assignTagsToJournal(journals[1].id, [tags[1].id]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      const filtersSection = await openJournalFilters(page, isMobile);
      await expect(filtersSection.getByText(tags[0].name)).toBeVisible();

      const alphaCheckbox = filtersSection.getByLabel(tags[0].name);
      const betaCheckbox = filtersSection.getByLabel(tags[1].name);

      await expect(alphaCheckbox).toHaveAttribute('aria-checked', 'false');
      await expect(betaCheckbox).toHaveAttribute('aria-checked', 'false');

      // Arm each wait before its click so no response can be missed.
      const alphaFilterResponse = page.waitForResponse(
        response =>
          response.url().includes('/api/journals') &&
          response.url().includes('tag_ids=') &&
          response.status() === 200
      );
      await alphaCheckbox.click();
      await alphaFilterResponse;

      // Selecting the second tag must send BOTH ids, not just the first.
      const unionResponse = page.waitForResponse(response => {
        const url = new URL(response.url());
        return (
          url.pathname.endsWith('/api/journals') &&
          url.searchParams.getAll('tag_ids').length === 2 &&
          response.status() === 200
        );
      });
      await betaCheckbox.click();
      const unionRequestUrl = (await unionResponse).url();

      expect(unionRequestUrl).toContain(`tag_ids=${tags[0].id}`);
      expect(unionRequestUrl).toContain(`tag_ids=${tags[1].id}`);
      await closeJournalFilters(page, isMobile);

      await expect(
        page.getByRole('heading', { name: /Alpha Entry/i })
      ).toBeVisible({ timeout: 30000 });
      await expect(
        page.getByRole('heading', { name: /Beta Entry/i })
      ).toBeVisible({ timeout: 30000 });
      await expect(
        page.getByRole('heading', { name: /Control Entry/i })
      ).toBeHidden();
    });

    test('should filter the list from a /journals?tag= deep link and clear it', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      const [deepLinkTag] = await dataManager.createJournalTags([
        { name: 'Reading', color: '#FF0000' },
      ]);

      const journals = await dataManager.createJournals([
        {
          title: 'Book Notes',
          content: 'Tagged for the deep link',
          event_date_range: { start: relativeDate(-1), end: relativeDate(-1) },
        },
        {
          title: 'Unrelated Entry',
          content: 'Not tagged',
          event_date_range: { start: relativeDate(0), end: relativeDate(0) },
        },
      ]);

      await dataManager.assignTagsToJournal(journals[0].id, [deepLinkTag.id]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      await page.goto(`/journals?tag=${deepLinkTag.id}`);
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Heading names the active tag, and the list is filtered to it.
      await expect(
        page.getByRole('heading', {
          name: `${deepLinkTag.name} Journals`,
          level: 1,
        })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Book Notes/i })
      ).toBeVisible({ timeout: 30000 });
      await expect(
        page.getByRole('heading', { name: /Unrelated Entry/i })
      ).toBeHidden();

      // The dismissible badge sits above the list, outside the filters.
      await expect(page.getByTestId('active-tag-filter')).toBeVisible();
      await expect(
        page.getByRole('button', {
          name: `Remove ${deepLinkTag.name} filter`,
        })
      ).toBeVisible();

      // The filter panel reflects the URL state, and unchecking the tag drops
      // the URL param and restores the full list.
      await withJournalFilters(page, isMobile, async panel => {
        const tagCheckbox = panel.getByLabel(deepLinkTag.name);
        await expect(tagCheckbox).toHaveAttribute('aria-checked', 'true');
        await tagCheckbox.click();
        await expect(tagCheckbox).toHaveAttribute('aria-checked', 'false');
      });

      await expect(page).toHaveURL(
        url => url.pathname === '/journals' && !url.searchParams.has('tag')
      );
      await expect(
        page.getByRole('heading', { name: /Unrelated Entry/i })
      ).toBeVisible({ timeout: 30000 });
    });

    test('should fit the phone toolbar in one row of 44px controls', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      test.skip(!isMobile, 'The one-row toolbar is the phone layout');
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);
      await dataManager.clearAllJournals();
      // The agenda view shows only once it has an event.
      await dataManager.createJournals([
        {
          title: 'Ridge Walk',
          content: 'On the agenda',
          event_date_range: { start: relativeDate(0), end: relativeDate(0) },
        },
      ]);
      testCleanup(async () => await dataManager.cleanup());
      // The design's phone; the Mobile Chrome project is a wider Pixel 7.
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // The widest row: the longest view name and a count on Filters.
      await selectCalendarView(page, 'Agenda');
      await searchJournals(page, isMobile, 'ridge');
      await expect(
        page.getByTestId('journal-filters-trigger')
      ).toHaveAccessibleName('Filters, 1 active');
      await expectNoHorizontalScroll(page);

      const controls = [
        page.getByTestId('journal-view-menu'),
        page.getByTestId('journal-tags-trigger'),
        page.getByTestId('journal-filters-trigger'),
        page.getByTestId('journal-more-actions'),
      ];
      for (const control of controls) await expectTouchTarget(control);

      const heading = await page
        .getByRole('heading', { level: 1, name: 'Journals' })
        .boundingBox();
      const viewMenu = await controls[0].boundingBox();
      // The toolbar's 8px bottom padding sits below its controls.
      expect(
        viewMenu!.y + viewMenu!.height + 8 - heading!.y
      ).toBeLessThanOrEqual(100);

      // Jump to date opens from More and gives focus back to it.
      await openJournalAction(page, 'Jump to date');
      const sheet = page.getByTestId('jump-date-sheet');
      await expect(sheet).toBeVisible();
      await expectTouchTarget(sheet.getByRole('button', { name: 'Close' }), {
        retry: true,
      });
      await page.keyboard.press('Escape');
      await expect(sheet).toBeHidden();
      await expect(page.getByTestId('journal-more-actions')).toBeFocused();
    });

    test('should list journals as compact rows under a counted day on phones', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      test.skip(!isMobile, 'The compact rows are the phone layout');
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);
      await dataManager.clearAllJournals();
      const [first] = await dataManager.createJournals([
        {
          title: 'Canyon briefing notes',
          content: 'Rope lengths, anchors and the exit track. '.repeat(8),
          event_date_range: { start: relativeDate(-2), end: relativeDate(-2) },
        },
        {
          title: 'Gear check',
          content: 'Harnesses and helmets.',
          event_date_range: { start: relativeDate(-2), end: relativeDate(-2) },
        },
      ]);
      testCleanup(async () => await dataManager.cleanup());
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      const row = page.getByTestId(`journal-${first.id}`);
      await expect(row).toBeVisible();
      await expect(row.getByText(/Rope lengths/)).toBeHidden();
      const box = await row.boundingBox();
      expect(box!.height).toBeLessThanOrEqual(96);
      const day = page
        .locator('[data-testid^="journal-day-group-"]')
        .filter({ has: row });
      await expect(day.getByText('2 entries')).toBeVisible();
      await expectNoHorizontalScroll(page);
    });

    test('should search and filter from the phone Filters sheet', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      test.skip(!isMobile, 'The Filters sheet is the phone layout');
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      const stamp = Date.now();
      const [tag] = await dataManager.createJournalTags([
        { name: `Trail ${stamp}`, color: '#FF0000' },
      ]);
      const journals = await dataManager.createJournals([
        {
          title: 'Ridge Walk',
          content: 'Tagged',
          event_date_range: { start: relativeDate(-1), end: relativeDate(-1) },
        },
        {
          title: `Ridge Errand ${stamp}`,
          content: 'Not tagged',
          event_date_range: { start: relativeDate(0), end: relativeDate(0) },
        },
      ]);
      await dataManager.assignTagsToJournal(journals[0].id, [tag.id]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // A deep-linked tag counts on the chip, and its badge drops it without
      // opening the sheet.
      await page.goto(`/journals?tag=${tag.id}`);
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();
      const trigger = page.getByTestId('journal-filters-trigger');
      await expect(trigger).toHaveAccessibleName('Filters, 1 active');
      await expect(page.getByTestId('journal-filters')).toBeHidden();
      await page
        .getByRole('button', { name: `Remove ${tag.name} filter` })
        .click();
      await expect(page.getByTestId('active-tag-filter')).toBeHidden();
      await expect(trigger).toHaveAccessibleName('Filters');
      await expect(
        page.getByRole('heading', { name: /Ridge Errand/i })
      ).toBeVisible({ timeout: 30000 });

      // The list pages through a date window, so it has no total to show.
      const panel = await openJournalFilters(page, isMobile);
      const tagCheckbox = panel.getByLabel(tag.name);
      await tagCheckbox.click();
      await expect(tagCheckbox).toHaveAttribute('aria-checked', 'true');
      await expect(page.getByTestId('journal-filters-show')).toHaveText(
        'Show results'
      );
      await closeJournalFilters(page, isMobile);

      await expect(trigger).toBeFocused();
      await expect(trigger).toHaveAccessibleName('Filters, 1 active');
      await expect(
        page.getByRole('heading', { name: /Ridge Errand/i })
      ).toBeHidden({ timeout: 30000 });
      await expect(
        page.getByRole('heading', { name: /Ridge Walk/i })
      ).toBeVisible();

      // Clear all, then a search, which does report how many it found. A
      // search answered before the index catches up is cached, so wait for
      // the index first.
      const query = `Errand ${stamp}`;
      await expect(async () => {
        const found = await page.evaluate(async q => {
          const res = await fetch(
            `/api/journals/search?q=${encodeURIComponent(q)}&limit=20&page=1`
          );
          return res.ok ? ((await res.json()).data?.length ?? 0) : 0;
        }, query);
        expect(found).toBe(1);
      }).toPass({ intervals: [1000], timeout: 30000 });
      await clearJournalFilters(page, isMobile);
      await expect(trigger).toHaveAccessibleName('Filters');
      await openJournalFilters(page, isMobile);
      await page.getByTestId('search-input-sheet').fill(query);
      await expect(page.getByTestId('journal-filters-show')).toHaveText(
        'Show 1 journal'
      );
      await closeJournalFilters(page, isMobile);
      await expect(trigger).toHaveAccessibleName('Filters, 1 active');
      await expect(
        page.getByRole('heading', { name: /Ridge Walk/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Ridge Errand/i })
      ).toBeVisible();
    });

    test('should filter journals with combined filters (date + type + contact)', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing data
      await dataManager.clearAllJournals();
      await dataManager.clearAllContacts();

      // Create test contact
      const contacts = await dataManager.createContacts([
        { firstName: 'Charlie', lastName: 'Brown' },
      ]);

      // Create a test calendar for EVENT journals
      const calendars = await dataManager.createCalendars([
        { name: 'Test Calendar', color: '#FF0000' },
      ]);

      // Use dates near today so journals appear in the initial chunk window.
      // today-1: Note with Charlie (matches all filters)
      // today:   Event with Charlie (wrong type)
      // today-3: Note with Charlie (wrong date — outside date-range filter)
      // today-2: Note without contact (wrong contact)
      const today = new Date();
      const day1 = new Date(today);
      day1.setUTCDate(today.getUTCDate() - 1);
      const day2 = new Date(today);
      const day3 = new Date(today);
      day3.setUTCDate(today.getUTCDate() - 3);
      const day4 = new Date(today);
      day4.setUTCDate(today.getUTCDate() - 2);

      await dataManager.createJournals([
        {
          title: 'Recent Note with Charlie',
          content: 'This matches all filters',
          event_date_range: {
            start: day1.toISOString(),
            end: day1.toISOString(),
          },
          // Don't specify types for NOTE - it's the default (no type-specific data)
          contacts: [
            { contact_id: contacts[0].id, relationship_type: 'PARTICIPANT' },
          ],
        },
        {
          title: 'Recent Event with Charlie',
          content: 'Wrong type',
          event_date_range: {
            start: day2.toISOString(),
            end: day2.toISOString(),
          },
          types: ['event'],
          type_data: {
            event: {
              calendar_id: calendars[0].id,
              is_all_day: false,
              sync_invitees: false,
            },
          },
          contacts: [
            { contact_id: contacts[0].id, relationship_type: 'PARTICIPANT' },
          ],
        },
        {
          title: 'Old Note with Charlie',
          content: 'Wrong date',
          event_date_range: {
            start: day3.toISOString(),
            end: day3.toISOString(),
          },
          // Don't specify types for NOTE - it's the default (no type-specific data)
          contacts: [
            { contact_id: contacts[0].id, relationship_type: 'PARTICIPANT' },
          ],
        },
        {
          title: 'Recent Note Solo',
          content: 'Wrong contact',
          event_date_range: {
            start: day4.toISOString(),
            end: day4.toISOString(),
          },
          // Don't specify types for NOTE - it's the default (no type-specific data)
        },
      ]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Wait for MeiliSearch to index the contact before searching
      await waitForContactSearchIndexing(
        page,
        contacts[0].firstName,
        `${contacts[0].firstName} ${contacts[0].lastName}`
      );

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Apply date filter — select a range that includes day1 and day2 but excludes day3
      const filtersSection = await openJournalFilters(page, isMobile);
      const dateRangeButton = filtersSection.getByRole('button', {
        name: /pick a date range/i,
      });
      await dateRangeButton.click();

      // Wait for calendar to be visible
      await page.waitForSelector('[role="grid"]', { state: 'visible' });

      const monthNames = [
        'January',
        'February',
        'March',
        'April',
        'May',
        'June',
        'July',
        'August',
        'September',
        'October',
        'November',
        'December',
      ];

      // Build the date range: from day4 (today-2) to today
      // This excludes day3 (today-3) but includes day1 (today-1), day2 (today), day4 (today-2)
      const rangeStartMonthName = `${monthNames[day4.getUTCMonth()]} ${day4.getUTCFullYear()}`;
      const rangeStartGrid = page.getByRole('grid', {
        name: rangeStartMonthName,
      });
      while (!(await rangeStartGrid.isVisible())) {
        const currentGrids = await page.getByRole('grid').allTextContents();
        await page
          .getByRole('button', { name: 'Go to the Previous Month' })
          .click();

        await expect(page.getByRole('grid')).not.toHaveText(currentGrids, {
          timeout: 5000,
        });
      }

      const startLabel = `${day4.getUTCDate()} ${monthNames[day4.getUTCMonth()]} ${day4.getUTCFullYear()}`;
      await rangeStartGrid
        .getByRole('button', { name: new RegExp(`\\b${startLabel}\\b`) })
        .click();

      // Start waiting for API response before clicking the second date
      const dateResponsePromise = page.waitForResponse(
        response =>
          response.url().includes('/api/journals') &&
          response.url().includes('end_date') &&
          response.status() === 200
      );

      const rangeEndMonthName = `${monthNames[today.getUTCMonth()]} ${today.getUTCFullYear()}`;
      const rangeEndGrid = page.getByRole('grid', {
        name: rangeEndMonthName,
      });
      while (!(await rangeEndGrid.isVisible())) {
        const currentGrids = await page.getByRole('grid').allTextContents();
        await page
          .getByRole('button', { name: 'Go to the Next Month' })
          .click();

        await expect(page.getByRole('grid')).not.toHaveText(currentGrids, {
          timeout: 5000,
        });
      }

      const endLabel = `${today.getUTCDate()} ${monthNames[today.getUTCMonth()]} ${today.getUTCFullYear()}`;
      await rangeEndGrid
        .getByRole('button', { name: new RegExp(`\\b${endLabel}\\b`) })
        .click();
      await dateResponsePromise;

      // The range popover stays open after the second date. Close it before
      // touching the filters: on a phone the first outside tap only dismisses
      // it, and the focus it returns to the trigger can shift the layout under
      // the next tap.
      await page.keyboard.press('Escape');
      await expect(
        filtersSection.getByTestId('journal-date-range-trigger')
      ).toHaveAttribute('aria-expanded', 'false');

      // Apply type filter (Note)
      const noteCheckbox = filtersSection.getByLabel('Note', { exact: true });

      await expect(async () => {
        const responsePromise = page.waitForResponse(
          response =>
            response.url().includes('/api/journals') &&
            response.url().includes('type=note') &&
            response.status() === 200,
          { timeout: 3000 }
        );
        if ((await noteCheckbox.getAttribute('aria-checked')) !== 'true') {
          await noteCheckbox.click();
        }
        await responsePromise;
      }).toPass({ timeout: 10000 });
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Apply contact filter (Charlie) using unique firstName to avoid
      // matching stale MeiliSearch entries from previous test runs/retries
      const contactCombobox = filtersSection.getByRole('combobox', {
        name: /search for a contact/i,
      });
      await contactCombobox.click();
      await contactCombobox.fill(contacts[0].firstName);

      // Wait for search results to appear by waiting for the option to be visible
      const charlieOption = page.getByRole('option', {
        name: new RegExp(
          `${contacts[0].firstName}.*${contacts[0].lastName}`,
          'i'
        ),
      });
      await expect(charlieOption).toBeVisible();

      // Start waiting for API response before clicking the contact
      const contactResponsePromise = page.waitForResponse(
        response =>
          response.url().includes('/api/journals') &&
          response.url().includes('start_date') &&
          response.url().includes('type=note') &&
          response.url().includes('contact_id') &&
          response.status() === 200
      );

      await charlieOption.click();

      // Wait for the API response to complete
      await contactResponsePromise;
      await closeJournalFilters(page, isMobile);

      // Verify only the matching journal is visible
      await expect(
        page.getByRole('heading', { name: /Recent Note with Charlie/i })
      ).toBeVisible();

      // Verify non-matching journals are not visible
      await expect(
        page.getByRole('heading', { name: /Recent Event with Charlie/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Old Note with Charlie/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Recent Note Solo/i })
      ).toBeHidden();
    });

    test('should filter journals by calendar', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing data
      await dataManager.clearAllJournals();

      // Create test calendars
      const timestamp = Date.now();
      const workCalendarName = `Work Calendar ${timestamp}`;
      const personalCalendarName = `Personal Calendar ${timestamp}`;
      const calendars = await dataManager.createCalendars([
        { name: workCalendarName, color: '#FF0000' },
        { name: personalCalendarName, color: '#00FF00' },
      ]);

      // Create journals with different calendars
      await dataManager.createJournals([
        {
          title: 'Work Event',
          content: 'Team meeting',
          event_date_range: {
            start: relativeDate(-2),
            end: relativeDate(-2),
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
          title: 'Personal Event',
          content: 'Dentist appointment',
          event_date_range: {
            start: relativeDate(-1),
            end: relativeDate(-1),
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
        {
          title: 'Note without Calendar',
          content: 'Random note',
          event_date_range: {
            start: relativeDate(0),
            end: relativeDate(0),
          },
        },
      ]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Verify all journals are initially visible
      await expect(
        page.getByRole('heading', { name: /Work Event/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Personal Event/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Note without Calendar/i })
      ).toBeVisible();

      // Filter by Work Calendar
      const calendarSelect = (panel: Locator) =>
        panel.getByRole('combobox', { name: /calendar/i });
      let filtersSection = await openJournalFilters(page, isMobile);

      // Start waiting for API response before selecting calendar
      const responsePromise = page.waitForResponse(
        response =>
          response.request().method() === 'GET' &&
          response.url().includes('/api/journals') &&
          response.url().includes('calendar_id') &&
          response.status() === 200
      );

      await calendarSelect(filtersSection).click();
      const calendarListbox1 = page.getByRole('listbox');
      await expect(calendarListbox1).toBeVisible();
      await calendarListbox1
        .getByRole('option', { name: new RegExp(workCalendarName, 'i') })
        .first()
        .click();
      await responsePromise;

      // Wait for the listbox to close (Firefox can leave it open briefly)
      await expect(page.getByRole('listbox')).toBeHidden({ timeout: 5000 });

      // Ensure the loading state has finished and the list is rendered again
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();
      await closeJournalFilters(page, isMobile);

      // Verify only Work Event is visible
      await expect(
        page.getByRole('heading', { name: /Work Event/i })
      ).toBeVisible();

      // Verify other journals are not visible
      await expect(
        page.getByRole('heading', { name: /Personal Event/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Note without Calendar/i })
      ).toBeHidden();

      // Change to Personal Calendar
      filtersSection = await openJournalFilters(page, isMobile);
      const personalResponsePromise = page.waitForResponse(
        response =>
          response.request().method() === 'GET' &&
          response.url().includes('/api/journals') &&
          response.url().includes('calendar_id') &&
          response.status() === 200
      );

      await calendarSelect(filtersSection).click();
      const calendarListbox2 = page.getByRole('listbox');
      await expect(calendarListbox2).toBeVisible();
      await calendarListbox2
        .getByRole('option', { name: new RegExp(personalCalendarName, 'i') })
        .first()
        .click();
      await personalResponsePromise;

      // Wait for the listbox to close (Firefox can leave it open briefly)
      await expect(page.getByRole('listbox')).toBeHidden({ timeout: 5000 });

      // Ensure the loading state has finished and the list is rendered again
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();
      await closeJournalFilters(page, isMobile);

      // Verify only Personal Event is visible
      await expect(
        page.getByRole('heading', { name: /Personal Event/i })
      ).toBeVisible();

      // Verify other journals are not visible
      await expect(
        page.getByRole('heading', { name: /Work Event/i })
      ).toBeHidden();
      await expect(
        page.getByRole('heading', { name: /Note without Calendar/i })
      ).toBeHidden();

      // Select "All calendars" to clear filter
      filtersSection = await openJournalFilters(page, isMobile);
      await calendarSelect(filtersSection).click();
      const calendarListbox3 = page.getByRole('listbox');
      await expect(calendarListbox3).toBeVisible();
      await calendarListbox3
        .getByRole('option', { name: /All calendars/i })
        .click();

      // Wait for the listbox to close (Firefox can leave it open briefly)
      await expect(page.getByRole('listbox')).toBeHidden({ timeout: 5000 });

      // Ensure the loading state has finished and the list is rendered again
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();
      await closeJournalFilters(page, isMobile);

      // Wait for the filter to be cleared and all journals to be visible
      await expect(
        page.getByRole('heading', { name: /Work Event/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Personal Event/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Note without Calendar/i })
      ).toBeVisible();
    });

    test('should keep the calendar filter in view when older days finish loading', async ({
      authenticatedPage,
      testCleanup,
      isMobile,
    }) => {
      // Older days that arrive while the reader is using the filters are
      // inserted into the list, so nothing in the filters should move — an
      // open Select's popup included.
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      const timestamp = Date.now();
      const workCalendarName = `Work Calendar ${timestamp}`;
      const [workCalendar] = await dataManager.createCalendars([
        { name: workCalendarName, color: '#FF0000' },
      ]);

      await dataManager.createJournals([
        {
          title: 'Work Event',
          content: 'Team meeting',
          event_date_range: { start: relativeDate(-1), end: relativeDate(-1) },
          types: ['event'],
          type_data: {
            event: {
              calendar_id: workCalendar.id,
              is_all_day: false,
              sync_invitees: false,
            },
          },
        },
        {
          // Outside the initial today±3 window, so it arrives with the
          // previous page and gives that page real height.
          title: 'Older Note',
          content: 'From last week',
          event_date_range: { start: relativeDate(-9), end: relativeDate(-9) },
        },
      ]);

      testCleanup(async () => {
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        await dataManager.cleanup();
      });

      // Hold the previous page open until the calendar Select is open, so it
      // lands mid-interaction every run instead of only on a slow CI runner.
      const previousPage = await holdPreviousJournalsPage(page);

      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Work Event/i })
      ).toBeVisible();

      await expect(async () => {
        await reachForMoreJournals(page, 'past');
        await expect
          .poll(previousPage.heldCount, { timeout: 3000 })
          .toBeGreaterThan(0);
      }).toPass({ timeout: 30000 });

      const filtersSection = await openJournalFilters(page, isMobile);
      const calendarSelect = filtersSection.getByRole('combobox', {
        name: /calendar/i,
      });
      await calendarSelect.click();
      const listbox = page.getByRole('listbox');
      await expect(listbox).toBeVisible();

      const previousPageResponse = page.waitForResponse(response =>
        isPreviousJournalsPage(response.url())
      );
      previousPage.release();
      await previousPageResponse;
      // The open Select aria-hides the rest of the page.
      await expect(
        page.getByRole('heading', { name: /Older Note/i, includeHidden: true })
      ).toBeAttached();

      // The open Select aria-hides its own trigger.
      await expect(
        filtersSection.getByRole('combobox', {
          name: /calendar/i,
          includeHidden: true,
        })
      ).toBeInViewport();

      const filteredResponse = page.waitForResponse(
        response =>
          response.request().method() === 'GET' &&
          response.url().includes('/api/journals') &&
          response.url().includes('calendar_id') &&
          response.status() === 200
      );
      await listbox
        .getByRole('option', { name: new RegExp(workCalendarName, 'i') })
        .click();
      await filteredResponse;
      await expect(listbox).toBeHidden();
      await closeJournalFilters(page, isMobile);

      await expect(page.getByTestId('journals-list-ready')).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Work Event/i })
      ).toBeVisible();
      await expect(
        page.getByRole('heading', { name: /Older Note/i })
      ).toBeHidden();
    });

    test('should filter journals by parent (API level)', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      // Clear existing data
      await dataManager.clearAllJournals();

      // Create a parent journal
      const parentJournals = await dataManager.createJournals([
        {
          title: 'Parent Journal',
          content: 'This is a parent journal',
          event_date_range: {
            start: relativeDate(-3),
            end: relativeDate(-3),
          },
        },
      ]);

      const parentId = Number.parseInt(parentJournals[0].id, 10);

      // Create child journals
      await dataManager.createJournals([
        {
          title: 'Child Journal 1',
          content: 'First child',
          event_date_range: {
            start: relativeDate(-2),
            end: relativeDate(-2),
          },
          parent_id: parentId,
        },
        {
          title: 'Child Journal 2',
          content: 'Second child',
          event_date_range: {
            start: relativeDate(-1),
            end: relativeDate(-1),
          },
          parent_id: parentId,
        },
      ]);

      // Create another root journal (no parent)
      await dataManager.createJournals([
        {
          title: 'Another Root Journal',
          content: 'This is another root journal',
          event_date_range: {
            start: relativeDate(0),
            end: relativeDate(0),
          },
        },
      ]);

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Test 1: Filter by parent_id to get only children of the parent journal
      const childrenResponse = await page.request.get(
        `/api/journals?parent_id=${parentId}`
      );
      expect(childrenResponse.ok()).toBeTruthy();

      const childrenData = await childrenResponse.json();
      expect(childrenData.data).toHaveLength(2);

      const childTitles = childrenData.data.map(
        (j: { attributes: { title: string } }) => j.attributes.title
      );
      // Titles have random suffixes, so we need to check if they start with the expected text
      expect(
        childTitles.some((t: string) => t.startsWith('Child Journal 1'))
      ).toBe(true);
      expect(
        childTitles.some((t: string) => t.startsWith('Child Journal 2'))
      ).toBe(true);
      expect(
        childTitles.some((t: string) => t.startsWith('Parent Journal'))
      ).toBe(false);
      expect(
        childTitles.some((t: string) => t.startsWith('Another Root Journal'))
      ).toBe(false);

      // Test 2: Get all journals (no parent filter) - should return all 4 journals
      const allJournalsResponse = await page.request.get('/api/journals');
      expect(allJournalsResponse.ok()).toBeTruthy();

      const allJournalsData = await allJournalsResponse.json();
      expect(allJournalsData.data.length).toBeGreaterThanOrEqual(4);

      const allTitles = allJournalsData.data.map(
        (j: { attributes: { title: string } }) => j.attributes.title
      );
      // Use partial matching since journals have unique suffixes
      expect(
        allTitles.some((t: string) => t.startsWith('Parent Journal'))
      ).toBe(true);
      expect(
        allTitles.some((t: string) => t.startsWith('Child Journal 1'))
      ).toBe(true);
      expect(
        allTitles.some((t: string) => t.startsWith('Child Journal 2'))
      ).toBe(true);
      expect(
        allTitles.some((t: string) => t.startsWith('Another Root Journal'))
      ).toBe(true);
    });
  });

  test.describe('Navigation', () => {
    test('should navigate to journal detail when clicking a journal', async ({
      journalsWithData,
    }) => {
      const { page, journals } = journalsWithData;

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Click on the first journal link and wait for the detail page. Async
      // content (daily summaries) popping in can shift the link between
      // Playwright's hit-test and the click dispatch, silently dropping the
      // click — so retry the click while the URL hasn't changed, with short
      // inner timeouts so a dropped click retries promptly.
      const firstJournal = journals[0];
      const detailUrl = new RegExp(`/journals/${firstJournal.id}$`);
      await expect(async () => {
        if (!detailUrl.test(page.url())) {
          await page
            .getByRole('link', { name: firstJournal.title })
            .click({ timeout: 2000 });
        }
        await expect(page).toHaveURL(detailUrl, { timeout: 3000 });
      }).toPass({ timeout: 60000 });
    });
  });

  test.describe('Date Window API', () => {
    /**
     * Format a Date as YYYY-MM-DD in the user's local timezone.
     * Using local timezone avoids ±1 day drift when running near midnight UTC.
     */
    const toLocalDateString = (d: Date): string => {
      const year = d.getFullYear();
      const month = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return `${year}-${month}-${day}`;
    };

    test('should return journals anchored to the current day within the default window', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      // Get today's date and create journals at different offsets
      const today = new Date();
      const todayIso = today.toISOString();
      const thirtyDaysAgo = new Date(today);
      thirtyDaysAgo.setDate(thirtyDaysAgo.getDate() - 30);
      const thirtyDaysAgoIso = thirtyDaysAgo.toISOString();

      const journals = await dataManager.createJournals([
        {
          title: 'Today Journal',
          content: 'A journal created for today.',
          event_date_range: {
            start: todayIso,
            end: todayIso,
          },
        },
        {
          title: 'Old Journal',
          content: 'A journal from 30 days ago.',
          event_date_range: {
            start: thirtyDaysAgoIso,
            end: thirtyDaysAgoIso,
          },
        },
      ]);

      // Use the returned titles (which include unique suffixes from createJournals)
      const todayJournalTitle = journals[0].title;
      const oldJournalTitle = journals[1].title;

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Query the REST API with a date window anchored to today (default 2 days back, 4 days forward)
      // Use local timezone dates to match the backend's date interpretation
      const windowStart = new Date(today);
      windowStart.setDate(windowStart.getDate() - 2);
      const windowEnd = new Date(today);
      windowEnd.setDate(windowEnd.getDate() + 4);

      const startDate = toLocalDateString(windowStart);
      const endDate = toLocalDateString(windowEnd);

      const response = await page.request.get(
        `/api/journals?start_date=${startDate}&end_date=${endDate}&limit=20`
      );
      expect(response.ok()).toBe(true);

      const body = await response.json();
      const titles = body.data.map(
        (j: { attributes: { title: string } }) => j.attributes.title
      );

      // Today's journal should be in the window
      expect(titles).toContain(todayJournalTitle);
      // The old journal (30 days ago) should NOT be in the window
      expect(titles).not.toContain(oldJournalTitle);
    });

    test('should return correct pagination metadata', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      const today = new Date().toISOString();

      // Create 3 journals all on today's date
      await dataManager.createJournals(
        Array.from({ length: 3 }, (_, i) => ({
          title: `Pagination Journal ${i + 1}`,
          content: `Content for pagination test ${i + 1}`,
          event_date_range: { start: today, end: today },
        }))
      );

      testCleanup(async () => {
        await dataManager.cleanup();
      });

      // Use local timezone dates to match the backend's date interpretation
      const windowStart = new Date();
      windowStart.setDate(windowStart.getDate() - 2);
      const windowEnd = new Date();
      windowEnd.setDate(windowEnd.getDate() + 4);

      const startDate = toLocalDateString(windowStart);
      const endDate = toLocalDateString(windowEnd);

      // Request with limit=2 to force pagination
      const response = await page.request.get(
        `/api/journals?start_date=${startDate}&end_date=${endDate}&limit=2&page=1`
      );
      expect(response.ok()).toBe(true);

      const body = await response.json();

      // Verify pagination meta (JSON API field names)
      expect(body.data).toHaveLength(2);
      expect(body.meta.total_count).toBe(3);
      expect(body.meta.current_page).toBe(1);
      expect(body.meta.page_count).toBeGreaterThanOrEqual(2);
    });
  });

  test.describe('List View Refinements', () => {
    test('should jump to a specific date', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      // Noon UTC on the 15th of the month after the one the calendar opens on.
      // The 15th is never an 'outside day' of an adjacent month in the grid.
      // "Next month" is read from the browser's clock, not the runner's: the
      // browser runs in UTC, so near a month boundary the runner's local month
      // can already be the next one. Date.UTC rolls month 12 into January.
      const targetDate = new Date(
        await page.evaluate(() => {
          const now = new Date();
          return Date.UTC(now.getFullYear(), now.getMonth() + 1, 15, 12);
        })
      );
      const targetIso = targetDate.toISOString();

      const journals = await dataManager.createJournals([
        {
          title: 'Future Journal',
          content: 'A journal next month',
          event_date_range: { start: targetIso, end: targetIso },
        },
      ]);
      const targetJournalTitle = journals[0].title;

      testCleanup(async () => await dataManager.cleanup());

      // Navigate to journals page
      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // Wait for empty state to indicate initial (present) load is complete before jumping
      const emptyStateText = page.getByText('No journals found');
      await expect(emptyStateText).toBeVisible();
      await expect(
        page.getByRole('heading', { name: targetJournalTitle })
      ).toBeHidden();

      // Open jump to date: a popover from md up, a sheet from More on phones.
      // Assert it opened, so a lost click fails here rather than later on a
      // calendar control that never appeared.
      await openJournalAction(page, 'Jump to date');
      await expect(page.locator('[data-slot="calendar"]')).toBeVisible();

      // The target month's grid, named "<Month> <Year>" by react-day-picker
      const monthNames = [
        'January',
        'February',
        'March',
        'April',
        'May',
        'June',
        'July',
        'August',
        'September',
        'October',
        'November',
        'December',
      ];
      const targetMonthName = `${monthNames[targetDate.getUTCMonth()]} ${targetDate.getUTCFullYear()}`;
      const targetGrid = page.getByRole('grid', { name: targetMonthName });

      // The calendar opens on the current month; the target is the next one.
      await page.getByRole('button', { name: /next month/i }).click();
      await expect(targetGrid).toBeVisible();

      // 15 is always unique within a calendar grid because outside days can only be up to 6 days
      // from the start or end of the month (e.g., 25-31 or 1-6).
      const dayLocator = targetGrid.getByText(String(targetDate.getUTCDate()), {
        exact: true,
      });

      // Set up the response listener BEFORE clicking to avoid missing the response.
      // Tightened predicate to capture the actual fetch. Note: backend accepts start_date/end_date.
      const jumpResponsePromise = page.waitForResponse(
        response =>
          response.request().method() === 'GET' &&
          response.url().includes('/api/journals') &&
          response.url().includes('start_date=') &&
          response.status() === 200
      );

      await dayLocator.click();

      // Wait for the popover to close (confirms the date selection registered)
      await expect(page.locator('[data-slot="calendar"]')).toBeHidden();

      // Wait for the API to respond with journals for the new anchor date
      await jumpResponsePromise;

      // Now the future journal should be in view!
      await expect(
        page.getByRole('heading', { name: targetJournalTitle })
      ).toBeVisible({ timeout: 15000 });
    });

    test('should collapse and expand empty week groups', async ({
      authenticatedPage,
      testCleanup,
    }) => {
      const page = authenticatedPage;
      const dataManager = new (
        await import('./data-management')
      ).TestDataManager(page);

      await dataManager.clearAllJournals();

      await dataManager.createJournals([
        {
          title: 'Today Journal',
          content: 'Journal for today',
          event_date_range: { start: relativeDate(0), end: relativeDate(0) },
        },
        {
          title: 'Past Journal',
          content: 'Journal from 8 days ago',
          event_date_range: { start: relativeDate(-8), end: relativeDate(-8) },
        },
      ]);

      testCleanup(async () => await dataManager.cleanup());

      await page.goto('/journals');
      await expect(page.getByTestId('journals-list-ready')).toBeVisible();

      // The seven empty days between the two journals — today-7 to today-1 —
      // are the run that should collapse. Address that group by its own date so
      // the assertion cannot be satisfied by an unrelated empty run further
      // down the list.
      const gapGroup = page.getByTestId(
        `journal-collapsed-group-${relativeDate(-7).slice(0, 10)}`
      );

      // The 8-day-old journal sits outside the initial today±3 window, and the
      // list only expands into the past once the reader reaches for it — so
      // ask for older entries before the empty week can exist. The two-journal
      // fixture leaves the list short enough that the top sentinel is already
      // on screen with the page at the top of its scroll range, so the reach
      // has to be a gesture rather than a scroll that would never happen.
      await expect(async () => {
        await reachForMoreJournals(page, 'past');
        await expect(gapGroup).toBeVisible({ timeout: 3000 });
      }).toPass({ timeout: 30000 });

      await expect(gapGroup).toContainText(/empty days/i);

      // Click to expand
      const toggleBtn = gapGroup.getByRole('button', { name: /expand/i });
      await expect(toggleBtn).toBeVisible();
      await toggleBtn.click();

      // Expect to see "No journals for..." (the daily empty states)
      const emptyRow = page.getByText(/No journals for/i).first();
      await expect(emptyRow).toBeVisible();
    });
  });
});
