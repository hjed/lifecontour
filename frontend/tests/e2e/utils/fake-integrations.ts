import { expect, type APIRequestContext, type Page } from '@playwright/test';

import {
  INBOUND_PROCESSOR_GROUP,
  waitForDomainEventsSettled,
} from './domain-events';
import { FAKE_INTEGRATIONS_TEST_URL } from './frontend-test-config';

/**
 * Drives the fake Google People API and Immich server the e2e stack runs the
 * real integration workers against (docker/fake-integrations). The backend
 * reaches the fake by its compose service name; the spec reaches its
 * /__control routes on the published port.
 */

export const FAKE_GOOGLE_ACCOUNT = 'e2e-google@example.com';
const FAKE_IMMICH_SERVER_URL = 'http://fake-integrations:8000';

export interface FakeGooglePerson {
  resourceName: string;
  etag: string;
  metadata: { deleted?: boolean };
  names?: Array<{ givenName?: string; familyName?: string }>;
  emailAddresses?: Array<{ value: string }>;
  phoneNumbers?: Array<{ value: string }>;
  addresses?: Array<{ streetAddress?: string; city?: string }>;
  birthdays?: Array<{ date?: { year?: number; month?: number; day?: number } }>;
  memberships?: Array<{
    contactGroupMembership?: { contactGroupResourceName: string };
  }>;
}

export interface FakeContactGroup {
  resourceName: string;
  name: string;
  groupType: string;
}

export interface FakeImmichPerson {
  id: string;
  name: string;
}

export interface ExternalLink {
  source: string;
  externalId: string;
}

export interface JournalContact {
  id: string;
  firstName: string;
  lastName: string;
}

function controlUrl(path: string): string {
  return `${FAKE_INTEGRATIONS_TEST_URL}/__control${path}`;
}

async function ok<T>(
  response: Awaited<ReturnType<APIRequestContext['get']>>
): Promise<T> {
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}

export class FakeIntegrations {
  constructor(private readonly request: APIRequestContext) {}

  async reset(): Promise<void> {
    await ok(await this.request.post(controlUrl('/reset')));
  }

  async googlePeople(): Promise<FakeGooglePerson[]> {
    return ok(await this.request.get(controlUrl('/google/people')));
  }

  async liveGooglePeopleNamed(givenName: string): Promise<FakeGooglePerson[]> {
    return (await this.googlePeople()).filter(
      person =>
        !person.metadata.deleted &&
        person.names?.some(name => name.givenName === givenName)
    );
  }

  async seedGooglePerson(
    fields: Omit<FakeGooglePerson, 'resourceName' | 'etag' | 'metadata'>
  ): Promise<FakeGooglePerson> {
    return ok(
      await this.request.post(controlUrl('/google/people'), { data: fields })
    );
  }

  async editGooglePerson(
    resourceName: string,
    fields: Partial<FakeGooglePerson>
  ): Promise<FakeGooglePerson> {
    const id = resourceName.replace(/^people\//, '');
    return ok(
      await this.request.patch(controlUrl(`/google/people/${id}`), {
        data: fields,
      })
    );
  }

  /** Bring a deleted person back, as undoing the deletion in Google does. */
  async restoreGooglePerson(resourceName: string): Promise<void> {
    const id = resourceName.replace(/^people\//, '');
    await ok(
      await this.request.post(controlUrl(`/google/people/${id}/restore`))
    );
  }

  /** Store the next created person, but answer with a server error. */
  async loseNextGoogleCreateResponse(): Promise<void> {
    await ok(
      await this.request.post(controlUrl('/faults'), {
        data: { operation: 'people.createContact', mode: 'fail_after_store' },
      })
    );
  }

  /** Refuse every change to a person until the next {@link reset}. */
  async refuseGoogleUpdates(): Promise<void> {
    await ok(
      await this.request.post(controlUrl('/faults'), {
        data: {
          operation: 'people.updateContact',
          mode: 'fail_before_store',
          count: 1000,
        },
      })
    );
  }

  async googleGroups(): Promise<FakeContactGroup[]> {
    return ok(await this.request.get(controlUrl('/google/groups')));
  }

  async seedImmichPerson(name: string): Promise<FakeImmichPerson> {
    return ok(
      await this.request.post(controlUrl('/immich/people'), { data: { name } })
    );
  }
}

export async function connectGoogle(page: Page): Promise<void> {
  const response = await page.request.post(
    '/api/integrations/google/contacts/test-connect',
    { data: { google_account_email: FAKE_GOOGLE_ACCOUNT } }
  );
  expect(response.status(), await response.text()).toBe(201);
}

export async function disconnectGoogle(page: Page): Promise<void> {
  await page.request.delete(
    '/api/integrations/google/contacts/oauth/disconnect'
  );
}

export async function connectImmich(page: Page): Promise<void> {
  const response = await page.request.post('/api/integrations/immich/connect', {
    data: { server_url: FAKE_IMMICH_SERVER_URL, api_key: 'e2e-immich-key' },
  });
  expect(response.ok(), await response.text()).toBe(true);
}

export async function disconnectImmich(page: Page): Promise<void> {
  await page.request.post('/api/integrations/immich/disconnect');
}

/**
 * Wait for a sync job to complete with ``expectedError`` as its message, then
 * for the backend to apply what it pulled: inbound contacts land after the job
 * reports done.
 */
async function awaitSyncApplied(
  page: Page,
  jobId: string,
  expectedError: string | null
): Promise<void> {
  let errorMessage: string | null = null;
  await expect
    .poll(
      async () => {
        const job = await ok<{
          data: {
            attributes: { status: string; errorMessage: string | null };
          };
        }>(
          await page.request.get(
            `/api/integrations/google/contacts/sync/${jobId}`
          )
        );
        errorMessage = job.data.attributes.errorMessage;
        return job.data.attributes.status;
      },
      { timeout: 30_000 }
    )
    .toBe('completed');
  expect(errorMessage).toBe(expectedError);
  await waitForInboundApplied(page);
}

async function startSync(
  page: Page,
  path: string,
  syncType: string
): Promise<string> {
  const started = await ok<{ data: { id: string } }>(
    await page.request.post(path, { data: { sync_type: syncType } })
  );
  return started.data.id;
}

/**
 * Run a Google contacts sync to completion, and wait until the backend has
 * applied every contact change it pulled. Fails on a sync error, or on any but
 * ``expectedError`` when the sync should leave something behind.
 */
export async function runGoogleSync(
  page: Page,
  expectedError: string | null = null
): Promise<void> {
  await awaitSyncApplied(
    page,
    await startSync(page, '/api/integrations/google/contacts/sync', 'smart'),
    expectedError
  );
}

export interface SyncSummary {
  last_sync_time: string;
  sync_count: number;
  error_count: number;
}

/** What the integrations page shows about the user's Google syncs. */
export async function googleSyncSummary(page: Page): Promise<SyncSummary> {
  const { data } = await ok<{
    data: Array<{ id: string; attributes: { sync_summary: SyncSummary } }>;
  }>(await page.request.get('/api/integrations'));
  const google = data.find(integration => integration.id === 'google');
  if (!google) {
    throw new Error('Google is not listed among the integrations');
  }
  return google.attributes.sync_summary;
}

/**
 * Start an Immich people sync. Its job is only marked completed by the
 * worker's five-minute reconciliation cron, so callers wait for the outcome
 * they expect and then for {@link waitForInboundApplied}.
 */
export async function startImmichSync(page: Page): Promise<void> {
  await startSync(page, '/api/integrations/immich/contacts/sync', 'full');
}

/**
 * Wait until every outbox event already written has been relayed and applied
 * by the backend's inbound processor.
 */
export async function waitForInboundApplied(page: Page): Promise<void> {
  await waitForDomainEventsSettled(page, INBOUND_PROCESSOR_GROUP);
}

export async function contactsNamed(
  page: Page,
  firstName: string
): Promise<JournalContact[]> {
  const found: JournalContact[] = [];
  for (let pageNumber = 1; ; pageNumber++) {
    const body = await ok<{
      data: Array<{
        id: string;
        attributes: { first_name: string; last_name: string };
      }>;
    }>(await page.request.get(`/api/contacts?page=${pageNumber}&limit=100`));
    for (const contact of body.data) {
      if (contact.attributes.first_name === firstName) {
        found.push({
          id: contact.id,
          firstName: contact.attributes.first_name,
          lastName: contact.attributes.last_name,
        });
      }
    }
    if (body.data.length < 100) {
      return found;
    }
  }
}

export async function externalLinks(
  page: Page,
  contactId: string
): Promise<ExternalLink[]> {
  const body = await ok<{
    data: Array<{ attributes: { source: string; external_id: string } }>;
  }>(await page.request.get(`/api/contacts/${contactId}/external-links`));
  return body.data.map(link => ({
    source: link.attributes.source,
    externalId: link.attributes.external_id,
  }));
}
