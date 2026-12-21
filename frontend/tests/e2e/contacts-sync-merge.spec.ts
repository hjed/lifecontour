import type { Page } from '@playwright/test';

import { TestDataManager } from './data-management';
import { expect, test } from './fixtures';
import {
  chooseMergeSource,
  openMergeDialog,
  waitUntilSearchable,
} from './utils/contact-merge';
import {
  connectGoogle,
  connectImmich,
  contactsNamed,
  disconnectGoogle,
  disconnectImmich,
  externalLinks,
  FakeIntegrations,
  runGoogleSync,
  startImmichSync,
  waitForInboundApplied,
} from './utils/fake-integrations';

/**
 * A merge or a deletion made in the journal is final: no later sync, through
 * the real workers, brings the contact back.
 */

function uniqueName(prefix: string): string {
  return `${prefix}${Date.now()}${Math.floor(Math.random() * 1000)}`;
}

/** Merge a contact into another from its page, keeping the latter's name. */
async function mergeInUi(
  page: Page,
  keptId: string,
  away: { id: string; name: string },
  confirm: { dialog: RegExp; button: RegExp }
): Promise<void> {
  await waitUntilSearchable(page, away.name, away.id);
  await page.goto(`/contacts/${keptId}`);
  const dialog = await openMergeDialog(page);
  await chooseMergeSource(dialog, away.name);
  await dialog.getByRole('button', { name: /next/i }).click();

  const merged = page.waitForResponse(
    response =>
      response.url().includes(`/api/contacts/${keptId}/merge`) &&
      response.request().method() === 'POST'
  );
  await page
    .getByRole('dialog')
    .filter({ hasText: confirm.dialog })
    .getByRole('button', { name: confirm.button })
    .click();
  expect((await merged).status()).toBe(200);
}

test.describe('Merges and deletions survive a sync', () => {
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

  test('two merged Google contacts stay one, even if Google restores the duplicate', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Twin');
    const names = [{ givenName: firstName, familyName: 'Sousa' }];
    await fakes.seedGooglePerson({ names });
    await fakes.seedGooglePerson({ names });
    await runGoogleSync(page);
    const [kept, away] = await contactsNamed(page, firstName);
    const [keptLink] = await externalLinks(page, kept.id);
    const [awayLink] = await externalLinks(page, away.id);

    await mergeInUi(
      page,
      kept.id,
      { id: away.id, name: firstName },
      { dialog: /No conflicts detected/i, button: /^merge$/i }
    );

    // The worker deletes the duplicate, then drops its link.
    await expect
      .poll(
        async () =>
          (await fakes.liveGooglePeopleNamed(firstName)).map(
            person => person.resourceName
          ),
        { timeout: 30_000 }
      )
      .toEqual([keptLink.externalId]);
    await expect
      .poll(() => externalLinks(page, kept.id), { timeout: 30_000 })
      .toEqual([keptLink]);

    await runGoogleSync(page);
    expect((await contactsNamed(page, firstName)).map(c => c.id)).toEqual([
      kept.id,
    ]);
    expect(await contactsNamed(page, 'Unknown')).toHaveLength(0);

    await fakes.restoreGooglePerson(awayLink.externalId);
    await runGoogleSync(page);
    expect((await contactsNamed(page, firstName)).map(c => c.id)).toEqual([
      kept.id,
    ]);
  });

  test('two merged Immich people stay one contact, however they are spelled', async ({
    authenticatedPage: page,
  }) => {
    const keptName = uniqueName('Caterina');
    const awayName = uniqueName('Cat');
    const data = new TestDataManager(page);
    const kept = await data.createContact({
      firstName: keptName,
      lastName: 'Sousa',
      exactName: true,
    });
    const away = await data.createContact({
      firstName: awayName,
      lastName: 'Sousa',
      exactName: true,
    });
    const keptPerson = await fakes.seedImmichPerson(`${keptName} Sousa`);
    const awayPerson = await fakes.seedImmichPerson(`${awayName} Sousa`);
    await connectImmich(page);
    await startImmichSync(page);
    for (const [contact, person] of [
      [kept, keptPerson],
      [away, awayPerson],
    ] as const) {
      await expect
        .poll(() => externalLinks(page, contact.id), { timeout: 30_000 })
        .toContainEqual({ source: 'immich', externalId: person.id });
    }
    await waitForInboundApplied(page);

    await mergeInUi(
      page,
      kept.id,
      { id: away.id, name: awayName },
      { dialog: /Resolve Merge Conflicts/i, button: /resolve and merge/i }
    );
    const links = (await externalLinks(page, kept.id)).map(l => l.externalId);
    expect(links).toEqual(
      expect.arrayContaining([keptPerson.id, awayPerson.id])
    );

    // A person new to Immich marks when the second sync has been applied.
    const marker = uniqueName('Marker');
    await fakes.seedImmichPerson(`${marker} Person`);
    await startImmichSync(page);
    await expect
      .poll(() => contactsNamed(page, marker), { timeout: 30_000 })
      .toHaveLength(1);
    await waitForInboundApplied(page);

    expect(await contactsNamed(page, awayName)).toHaveLength(0);
    expect(await contactsNamed(page, keptName)).toHaveLength(1);
  });

  test('a photo only the merged-away contact had loads from the kept one', async ({
    authenticatedPage: page,
  }) => {
    const data = new TestDataManager(page);
    const keptName = uniqueName('Plain');
    const awayName = uniqueName('Pictured');
    const kept = await data.createContact({
      firstName: keptName,
      lastName: 'Sousa',
      exactName: true,
    });
    const away = await data.createContact({
      firstName: awayName,
      lastName: 'Sousa',
      exactName: true,
    });
    const pictured = await fakes.seedImmichPerson(`${awayName} Sousa`);
    await connectImmich(page);
    await startImmichSync(page);
    await expect
      .poll(() => externalLinks(page, away.id), { timeout: 30_000 })
      .toContainEqual({ source: 'immich', externalId: pictured.id });
    await waitForInboundApplied(page);

    await mergeInUi(
      page,
      kept.id,
      { id: away.id, name: awayName },
      { dialog: /Resolve Merge Conflicts/i, button: /resolve and merge/i }
    );

    const ownAvatar = `/api/contacts/${kept.id}/avatar`;
    const merged = await page.request.get(`/api/contacts/${kept.id}`);
    expect((await merged.json()).data.attributes.photo_url).toBe(ownAvatar);
    const image = await page.request.get(ownAvatar);
    expect(image.status()).toBe(200);
    expect(image.headers()['content-type']).toContain('image/');
  });

  test('a contact deleted in the journal does not come back from Google', async ({
    authenticatedPage: page,
  }) => {
    const firstName = uniqueName('Deleted');
    await fakes.seedGooglePerson({
      names: [{ givenName: firstName, familyName: 'Person' }],
    });
    await runGoogleSync(page);
    const [contact] = await contactsNamed(page, firstName);

    const response = await page.request.delete(`/api/contacts/${contact.id}`);
    expect(response.ok(), await response.text()).toBe(true);
    await expect
      .poll(() => fakes.liveGooglePeopleNamed(firstName), { timeout: 30_000 })
      .toHaveLength(0);

    await runGoogleSync(page);
    expect(await contactsNamed(page, firstName)).toHaveLength(0);
    // Google reports a deleted person without its name.
    expect(await contactsNamed(page, 'Unknown')).toHaveLength(0);
  });
});
