import type { Page } from '@playwright/test';

import { TestDataManager } from './data-management';
import { expect, test } from './fixtures';
import {
  connectGoogle,
  connectImmich,
  contactsNamed,
  disconnectGoogle,
  disconnectImmich,
  externalLinks,
  FakeIntegrations,
  googleSyncSummary,
  runGoogleSync,
  startImmichSync,
  waitForInboundApplied,
} from './utils/fake-integrations';

/**
 * Contacts created and changed on either side sync through the real Google
 * and Immich workers, against the fakes in docker/fake-integrations, without
 * ever producing a second person or a second contact.
 *
 * These drive the API and the workers rather than a layout, so only the
 * firefox project runs them (playwright.config.ts).
 */

const GOOGLE = 'google_contacts';
const IMMICH = 'immich';

function uniqueName(prefix: string): string {
  return `${prefix}${Date.now()}${Math.floor(Math.random() * 1000)}`;
}

async function patchField(
  page: Page,
  contactId: string,
  field: string,
  value: string
): Promise<void> {
  const response = await page.request.patch(
    `/api/contacts/${contactId}/fields/${field}`,
    { data: { data: { type: 'contact-field', attributes: { value } } } }
  );
  expect(response.ok(), await response.text()).toBe(true);
}

async function post(page: Page, path: string, data: unknown): Promise<void> {
  const response = await page.request.post(path, { data });
  expect(response.ok(), await response.text()).toBe(true);
}

test.describe('Contact sync lifecycle', () => {
  let fakes: FakeIntegrations;

  test.beforeEach(async ({ authenticatedPage: page }) => {
    fakes = new FakeIntegrations(page.request);
    await fakes.reset();
    await new TestDataManager(page).clearAllContacts();
    await connectGoogle(page);
  });

  test.afterEach(async ({ authenticatedPage: page }) => {
    await disconnectGoogle(page);
    await disconnectImmich(page);
  });

  test('a contact created in the journal becomes one Google person', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Created');
    await page.goto('/contacts/new');
    await page.getByTestId('first-name-input').fill(firstName);
    await page.getByTestId('last-name-input').fill('Lovelace');
    await page.getByTestId('save-contact-button').click();
    await expect(page).toHaveURL(/\/contacts\/\d+$/);

    await runGoogleSync(page);
    await runGoogleSync(page);

    const [person] = await fakes.liveGooglePeopleNamed(firstName);
    expect(await fakes.liveGooglePeopleNamed(firstName)).toHaveLength(1);
    const [contact] = await contactsNamed(page, firstName);
    expect(await contactsNamed(page, firstName)).toHaveLength(1);
    expect(await externalLinks(page, contact.id)).toContainEqual({
      source: GOOGLE,
      externalId: person.resourceName,
    });
  });

  test('editing every synced field updates the same Google person', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Edited');
    const tagName = uniqueName('Climbing');
    const created = await new TestDataManager(page).createContact({
      firstName,
      lastName: 'Hopper',
      exactName: true,
    });
    await runGoogleSync(page);
    const [original] = await fakes.liveGooglePeopleNamed(firstName);

    const renamed = uniqueName('Renamed');
    await patchField(page, created.id, 'first_name', renamed);
    await post(page, `/api/contacts/${created.id}/methods`, {
      data: {
        type: 'contact_methods',
        attributes: {
          method_type: 'email',
          value: `${renamed.toLowerCase()}@example.com`,
          is_primary: true,
        },
      },
    });
    await post(page, `/api/contacts/${created.id}/methods`, {
      data: {
        type: 'contact_methods',
        attributes: {
          method_type: 'phone',
          value: '+61 400 000 001',
          is_primary: true,
        },
      },
    });
    await post(page, `/api/contacts/${created.id}/addresses`, {
      data: {
        type: 'contact_addresses',
        attributes: {
          street_line_1: '1 Harbour Street',
          locality: 'Sydney',
          region: 'NSW',
          postal_code: '2000',
          country_code: 'AU',
          is_primary: true,
        },
      },
    });
    await post(page, `/api/contacts/${created.id}/important-dates`, {
      data: {
        type: 'contact_important_dates',
        attributes: {
          date_type: 'birthday',
          precision: 'full',
          year: 1906,
          month: 12,
          day: 9,
        },
      },
    });
    const tag = await new TestDataManager(page).createTag({ name: tagName });
    await new TestDataManager(page).assignTagsToContact(created.id, [tag.id]);

    await runGoogleSync(page);
    await runGoogleSync(page);

    const people = await fakes.liveGooglePeopleNamed(renamed);
    expect(people).toHaveLength(1);
    const [person] = people;
    expect(person.resourceName).toBe(original.resourceName);
    expect(person.emailAddresses?.map(e => e.value)).toContain(
      `${renamed.toLowerCase()}@example.com`
    );
    expect(person.phoneNumbers?.map(p => p.value)).toContain('+61 400 000 001');
    expect(person.addresses?.map(a => a.streetAddress)).toContain(
      '1 Harbour Street'
    );
    expect(person.birthdays?.map(b => b.date)).toContainEqual({
      year: 1906,
      month: 12,
      day: 9,
    });
    const group = (await fakes.googleGroups()).find(g => g.name === tagName);
    expect(
      person.memberships?.map(
        m => m.contactGroupMembership?.contactGroupResourceName
      )
    ).toContain(group?.resourceName);
    expect(await fakes.liveGooglePeopleNamed(firstName)).toHaveLength(0);
    expect(await contactsNamed(page, renamed)).toHaveLength(1);
  });

  test('a contact whose Google create got no answer still has one person', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Unanswered');
    await fakes.loseNextGoogleCreateResponse();
    const contact = await new TestDataManager(page).createContact({
      firstName,
      lastName: 'Hopper',
      exactName: true,
    });
    await expect
      .poll(() => fakes.liveGooglePeopleNamed(firstName), { timeout: 30_000 })
      .toHaveLength(1);

    await runGoogleSync(page);
    await runGoogleSync(page);

    const people = await fakes.liveGooglePeopleNamed(firstName);
    expect(people).toHaveLength(1);
    expect(await contactsNamed(page, firstName)).toHaveLength(1);
    expect(await externalLinks(page, String(contact.id))).toEqual([
      { source: GOOGLE, externalId: people[0].resourceName },
    ]);

    const renamed = uniqueName('Answered');
    await patchField(page, String(contact.id), 'first_name', renamed);
    await runGoogleSync(page);
    const [person] = await fakes.liveGooglePeopleNamed(renamed);
    expect(person.resourceName).toBe(people[0].resourceName);
  });

  test('a contact deleted before Google answered its create does not come back', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Abandoned');
    await fakes.loseNextGoogleCreateResponse();
    const contact = await new TestDataManager(page).createContact({
      firstName,
      lastName: 'Hopper',
      exactName: true,
    });
    await expect
      .poll(() => fakes.liveGooglePeopleNamed(firstName), { timeout: 30_000 })
      .toHaveLength(1);
    const deleted = await page.request.delete(`/api/contacts/${contact.id}`);
    expect(deleted.ok(), await deleted.text()).toBe(true);

    await runGoogleSync(page);

    expect(await contactsNamed(page, firstName)).toHaveLength(0);
    expect(await fakes.liveGooglePeopleNamed(firstName)).toHaveLength(0);
  });

  test('a sync that could not send a contact says so on the integrations page', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Refused');
    const contact = await new TestDataManager(page).createContact({
      firstName,
      lastName: 'Hopper',
      exactName: true,
    });
    await runGoogleSync(page);
    const before = await googleSyncSummary(page);

    await fakes.refuseGoogleUpdates();
    await patchField(page, String(contact.id), 'last_name', 'Lovelace');
    await runGoogleSync(page, '1 contact could not be sent to Google');

    const after = await googleSyncSummary(page);
    expect(after.error_count).toBe(before.error_count + 1);
    expect(after.sync_count).toBe(before.sync_count + 1);
    expect(Date.parse(after.last_sync_time)).toBeGreaterThan(
      Date.parse(before.last_sync_time)
    );
    await page.goto('/integrations');
    const panel = page.getByTestId('integration-panel-google');
    await expect(panel).toContainText('Last synced');
    await panel.getByRole('button', { name: 'Sync History' }).click();
    await expect(page.getByTestId('sync-job-item').first()).toContainText(
      '1 contact could not be sent to Google'
    );
  });

  test('a person created in Google is imported once', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Imported');
    const person = await fakes.seedGooglePerson({
      names: [{ givenName: firstName, familyName: 'Turing' }],
    });

    await runGoogleSync(page);
    await runGoogleSync(page);

    const contacts = await contactsNamed(page, firstName);
    expect(contacts).toHaveLength(1);
    expect(contacts[0].lastName).toBe('Turing');
    expect(await externalLinks(page, contacts[0].id)).toContainEqual({
      source: GOOGLE,
      externalId: person.resourceName,
    });
    expect(await fakes.liveGooglePeopleNamed(firstName)).toHaveLength(1);
  });

  test('an edit made in Google updates the same contact', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Remote');
    const person = await fakes.seedGooglePerson({
      names: [{ givenName: firstName, familyName: 'Before' }],
    });
    await runGoogleSync(page);
    const [contact] = await contactsNamed(page, firstName);

    await fakes.editGooglePerson(person.resourceName, {
      names: [{ givenName: firstName, familyName: 'After' }],
    });
    await runGoogleSync(page);

    expect(await contactsNamed(page, firstName)).toEqual([
      { id: contact.id, firstName, lastName: 'After' },
    ]);
    expect(await fakes.liveGooglePeopleNamed(firstName)).toHaveLength(1);
  });

  test('an Immich person with the contact’s name is linked, not created', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Pictured');
    const created = await new TestDataManager(page).createContact({
      firstName,
      lastName: 'Franklin',
      exactName: true,
    });
    const immichPerson = await fakes.seedImmichPerson(`${firstName} Franklin`);
    await connectImmich(page);

    await startImmichSync(page);

    // The worker commits the link with its contact.updated outbox event, so
    // once the link shows, settling the inbound processor applies that event.
    await expect
      .poll(() => externalLinks(page, created.id), { timeout: 30_000 })
      .toContainEqual({ source: IMMICH, externalId: immichPerson.id });
    await waitForInboundApplied(page);
    expect(await contactsNamed(page, firstName)).toHaveLength(1);
  });
});
