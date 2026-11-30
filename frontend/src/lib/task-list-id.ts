/** The largest id the backend's integer column holds; it refuses any above. */
const MAX_TASK_LIST_ID = 2 ** 31 - 1;

/**
 * A list id from a route segment, or `null` when the segment cannot name a
 * list — so the page says "not found" without asking the server.
 */
export function parseTaskListId(raw: string): string | null {
  if (!/^[1-9]\d*$/.test(raw)) return null;
  return Number(raw) <= MAX_TASK_LIST_ID ? raw : null;
}

const TASK_LIST_PAGE = /^\/tasks\/([^/]+)$/;

/**
 * The list the current page is showing, read from its path, or `null` when it
 * shows none. The New dialog sits outside every page, so it reads the path,
 * as `journalIdFromPath` does for the journal being viewed.
 */
export function taskListIdFromPath(pathname: string | null): string | null {
  const segment = pathname?.match(TASK_LIST_PAGE)?.[1];
  return segment === undefined ? null : parseTaskListId(segment);
}
