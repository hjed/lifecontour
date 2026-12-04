import { expect, type APIRequestContext } from '@playwright/test';

/** How long a change may take to be projected into history. */
export const PROJECTION_TIMEOUT = 30000;

/** The parts of a history row a test matches on. */
export interface HistoryEntryAttributes {
  entity_type: string;
  entity_id: number;
  field_name: string;
  source: string;
  old_value: string | null;
  new_value: string | null;
}

/**
 * Poll a history endpoint until an entry matching `matches` appears.
 *
 * History is projected asynchronously, so a test that has just made a change
 * reads the API until the row is there before it looks at the page.
 */
export async function waitForHistoryEntry(
  request: APIRequestContext,
  path: string,
  matches: (attrs: HistoryEntryAttributes) => boolean
): Promise<void> {
  await expect(async () => {
    const response = await request.get(path);
    expect(response.ok()).toBeTruthy();
    const json = await response.json();
    expect(Array.isArray(json.data)).toBe(true);
    const found = json.data.some(
      (entry: { attributes: HistoryEntryAttributes }) =>
        matches(entry.attributes)
    );
    expect(found).toBe(true);
  }).toPass({ timeout: PROJECTION_TIMEOUT });
}
