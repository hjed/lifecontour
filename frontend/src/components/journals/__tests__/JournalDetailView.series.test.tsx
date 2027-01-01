/**
 * The journal page's series picker over the real hooks, with only the network
 * faked: what a user can retry after part of "create and add" fails.
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { mockApiResponse } from '@/test-utils';
import { JournalDetailView } from '../JournalDetailView';
import { renderWithQueryClient } from '../test-helpers';
import { JournalType, type Journal } from '@/types/journals';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn() }),
}));
jest.mock('../JournalContentInline', () => ({
  JournalContentInline: () => null,
}));
jest.mock('../InlineEditDateRange', () => ({
  InlineEditDateRange: () => null,
}));
jest.mock('../ActivityFeed', () => ({ ActivityFeed: () => null }));
jest.mock('../JournalTypeManager', () => ({ JournalTypeManager: () => null }));
jest.mock('../JournalTypeSection', () => ({ JournalTypeSection: () => null }));

const SERIES_URL = '/api/journals/series';
const ADD_URL = '/api/journals/1/relationships/series';

const JOURNAL: Journal = {
  id: '1',
  title: 'Reading night',
  content: '',
  event_date_range: {
    start: '2025-01-15T00:00:00Z',
    end: '2025-01-15T00:00:00Z',
  },
  types: [JournalType.NOTE],
  contacts: [],
  tags: [],
  series: [],
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
};

function seriesResource(id: string, name: string) {
  return {
    id,
    type: 'journal-series',
    attributes: { name, auto_created: false, is_active: true },
  };
}

it('adds to the created series on a retry, and does not create it again', async () => {
  const posts: string[] = [];
  let listReads = 0;
  globalThis.fetch = jest.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === 'POST') {
        posts.push(url);
        if (url === SERIES_URL) {
          return mockApiResponse(
            { data: seriesResource('new', 'Book club') },
            { status: 201 }
          );
        }
        const isFirstAdd = posts.filter(post => post === ADD_URL).length === 1;
        return isFirstAdd
          ? mockApiResponse(
              { errors: [{ detail: 'Try later' }] },
              { status: 503 }
            )
          : mockApiResponse(undefined, { status: 204 });
      }
      if (url === SERIES_URL) {
        listReads += 1;
        // The refresh after the create never answers.
        return listReads === 1
          ? mockApiResponse({ data: [seriesResource('old', 'Physio')] })
          : new Promise<Response>(() => {});
      }
      return mockApiResponse({ data: [] });
    }
  );
  const user = userEvent.setup();
  renderWithQueryClient(<JournalDetailView journal={JOURNAL} />);

  await user.click(screen.getByTestId('series-picker-trigger'));
  await screen.findByRole('option', { name: /Physio/ });
  await user.keyboard('Book club{Enter}');

  const created = await screen.findByRole('option', { name: /^Book club/ });
  await waitFor(() =>
    expect(created).not.toHaveAttribute('aria-disabled', 'true')
  );
  expect(
    screen.queryByRole('option', { name: /^Create/ })
  ).not.toBeInTheDocument();
  await user.click(created);

  await waitFor(() => expect(posts).toEqual([SERIES_URL, ADD_URL, ADD_URL]));
});
