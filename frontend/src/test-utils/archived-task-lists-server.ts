import { mockApiResponse } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import type {
  ArchivedTaskListSummaryResource,
  ArchivedTaskListsPageResponse,
} from '@/types/task-lists';

const LISTING_URL =
  /^\/api\/task-lists\?archived=archived(?:&name=([^&]*))?&page=(\d+)&limit=(\d+)$/;
const UNARCHIVE_URL = /^\/api\/task-lists\/(\d+)\/unarchive$/;

/** One read of the archived listing, as its query string asks for it. */
export interface ArchivedListing {
  readonly name: string | null;
  readonly page: number;
  readonly limit: number;
}

type Answer = Response | Promise<Response>;

function parseListing(url: string): ArchivedListing | null {
  const match = LISTING_URL.exec(url);
  if (!match) return null;
  const [, name, page, limit] = match;
  return {
    name:
      name === undefined ? null : decodeURIComponent(name.replace(/\+/g, ' ')),
    page: Number(page),
    limit: Number(limit),
  };
}

/** The archived listing as the server answers it: filtered, then paged. */
function pageOf(
  lists: readonly ArchivedTaskListSummaryResource[],
  { name, page, limit }: ArchivedListing
): ArchivedTaskListsPageResponse {
  const matching = lists.filter(
    list =>
      name === null ||
      list.attributes.name.toLowerCase().includes(name.toLowerCase())
  );
  const start = (page - 1) * limit;
  return {
    data: matching.slice(start, start + limit),
    meta: {
      total_count: matching.length,
      page_count: Math.ceil(matching.length / limit),
      current_page: page,
      per_page: limit,
    },
  };
}

export function serverError(status = 500, detail = 'Boom'): Response {
  return mockApiResponse(
    { errors: [{ status: String(status), detail }] },
    { status }
  );
}

/**
 * A fake of the archived listing and of unarchiving, installed as `fetch`.
 * By default it pages its lists as the server does, and an unarchive takes
 * the list out of them and answers it active, as the server does.
 */
export function archivedListsServer(
  initial: readonly ArchivedTaskListSummaryResource[]
) {
  let lists = [...initial];
  const page = (listing: ArchivedListing): Response =>
    mockApiResponse(pageOf(lists, listing));
  const unarchive = (listId: string): Response => {
    lists = lists.filter(list => list.id !== listId);
    return mockApiResponse({
      data: createMockTaskList({ id: listId, archived: false }),
    });
  };
  let answerListing: (listing: ArchivedListing) => Answer = page;
  let answerUnarchive: (listId: string) => Answer = unarchive;
  const listings: ArchivedListing[] = [];
  const unarchived: string[] = [];

  globalThis.fetch = jest.fn((url: string, init?: RequestInit) => {
    const listing = parseListing(url);
    if (listing && (init?.method ?? 'GET') === 'GET') {
      listings.push(listing);
      return Promise.resolve(answerListing(listing));
    }
    const listId = UNARCHIVE_URL.exec(url)?.[1];
    if (listId !== undefined && init?.method === 'POST') {
      unarchived.push(listId);
      return Promise.resolve(answerUnarchive(listId));
    }
    return Promise.reject(new Error(`unexpected fetch ${url}`));
  }) as unknown as typeof fetch;

  return {
    /** The listing reads asked for, in order. */
    listings,
    /** The lists an unarchive was sent for, in order. */
    unarchived,
    /** The default answer to a listing read. */
    page,
    /** The default answer to an unarchive. */
    unarchive,
    /** Replaces the lists the server holds, as another tab's write would. */
    setLists(next: readonly ArchivedTaskListSummaryResource[]): void {
      lists = [...next];
    },
    answerListingsWith(answer: (listing: ArchivedListing) => Answer): void {
      answerListing = answer;
    },
    answerUnarchiveWith(answer: (listId: string) => Answer): void {
      answerUnarchive = answer;
    },
  };
}

/** A response held back until the test lets it go. */
export function heldResponse(): {
  readonly response: Promise<Response>;
  release(answer: Response): void;
} {
  let release: (answer: Response) => void = () => {};
  const response = new Promise<Response>(resolve => {
    release = resolve;
  });
  return { response, release: answer => release(answer) };
}
