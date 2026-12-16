/**
 * @jest-environment jsdom
 */

import { act, renderHook, waitFor } from '@testing-library/react';
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  focusManager,
} from '@tanstack/react-query';
import React, { ReactNode } from 'react';
import {
  useJournals,
  useAllJournals,
  useJournal,
  useSearchJournals,
  useJournalSearch,
  JOURNAL_SEARCH_DEBOUNCE_MS,
  useJournalTags,
  useCreateJournalTag,
  useUpdateJournalTag,
  useDeleteJournalTag,
  useMergeJournalTag,
  useAddJournalTag,
  useRemoveJournalTag,
  journalTagKeys,
  useCreateJournal,
  useMergeJournal,
  useUpdateJournalField,
  useAddJournalType,
  useRemoveJournalType,
  useUpdateTypeData,
  useAddContactRelationship,
  useRemoveContactRelationship,
  useUpdateJournal,
  useDeleteJournal,
  useJournalDeletePreview,
  JournalApiError,
  blockingTasksFrom,
  useContactJournals,
  useCalendars,
  useCreateCalendar,
  useUpdateCalendar,
  useDeleteCalendar,
  useInfiniteJournals,
  useDismissReviewItem,
  useRegenerateDailySummary,
  journalKeys,
  reviewItemKeys,
} from '../journals';
import { mockApiResponse } from '@/test-utils';
import { homeDashboardKeys } from '../home-dashboard';
import { JournalType } from '@/types/journals';
import { TaskStatus } from '@/types/tasks';
import { toast } from 'sonner';

// Mock fetch
globalThis.fetch = jest.fn();

// Mock toast
jest.mock('sonner', () => ({
  toast: {
    success: jest.fn(),
    error: jest.fn(),
  },
}));

// Mock constants
jest.mock('@/lib/constants', () => ({
  API_ENDPOINTS: {
    JOURNALS: {
      BASE: '/api/journals',
      BY_ID: (id: string) => `/api/journals/${id}`,
      DELETE_PREVIEW: (id: string) => `/api/journals/${id}/delete-preview`,
      SEARCH: '/api/journals/search',
    },
  },
  ERROR_MESSAGES: {
    FETCH_FAILED: 'Failed to fetch data',
    CREATE_FAILED: 'Failed to create item',
    UPDATE_FAILED: 'Failed to update item',
    DELETE_FAILED: 'Failed to delete item',
    SEARCH_FAILED: 'Search failed',
  },
  SUCCESS_MESSAGES: {
    JOURNAL_CREATED: 'Journal created successfully',
    JOURNAL_UPDATED: 'Journal updated successfully',
    JOURNAL_DELETED: 'Journal deleted successfully',
    TAG_UPDATED: 'Tag updated successfully',
    TAG_DELETED: 'Tag deleted successfully',
  },
}));

const mockFetch = fetch as jest.MockedFunction<typeof fetch>;

// Test data factories
const createMockJournalAttributes = (overrides = {}) => ({
  title: 'Test Journal',
  content: 'Test content',
  event_date_range: {
    start: '2024-01-01',
    end: '2024-01-01',
  },
  types: [JournalType.NOTE],
  tags: [],
  contacts: [],
  created_at: '2024-01-01T00:00:00Z',
  updated_at: '2024-01-01T00:00:00Z',
  ...overrides,
});

const createMockJournal = (id: string, attributeOverrides = {}) => ({
  id,
  type: 'journals' as const,
  attributes: createMockJournalAttributes(attributeOverrides),
});

const createMockJournalListResponse = (
  journals: ReturnType<typeof createMockJournal>[],
  meta: {
    total?: number;
    page?: number;
    per_page?: number;
    total_pages?: number;
  } = {}
) => ({
  data: journals,
  meta: {
    total: journals.length,
    page: 1,
    per_page: 20,
    total_pages: 1,
    ...meta,
  },
});

const createMockJournalResponse = (
  journal: ReturnType<typeof createMockJournal>
) => ({
  data: journal,
});

const REFUSAL_DETAIL =
  'This journal cannot be deleted because 1 task is anchored to it.';

/** A real-shaped 409 from `DELETE /api/journals/{id}`. */
const anchoredTasksRefusal = () => ({
  errors: [
    {
      id: 'e1',
      status: '409',
      code: 'JOURNAL_HAS_ANCHORED_TASKS',
      title: 'Conflict',
      detail: REFUSAL_DETAIL,
      meta: {
        journal_id: 10,
        blocking_tasks: [
          {
            task_id: 7,
            text: 'print the permit',
            status: 'not_done',
            blocking_roles: ['due'],
            action_journal_id: 20,
            action_journal_title: 'Monday Planning',
          },
        ],
      },
    },
  ],
});

describe('Journals API', () => {
  let queryClient: QueryClient;

  const createWrapper = ({ children }: { children: ReactNode }) =>
    React.createElement(QueryClientProvider, { client: queryClient }, children);

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
        mutations: {
          retry: false,
        },
      },
    });
    jest.clearAllMocks();
    mockFetch.mockReset();
  });

  describe('useAllJournals', () => {
    it('follows the pages to the end of the listing', async () => {
      mockFetch
        .mockResolvedValueOnce({
          ok: true,
          json: async () =>
            createMockJournalListResponse([createMockJournal('1')], {
              page: 1,
              total_pages: 2,
            }),
        } as Response)
        .mockResolvedValueOnce({
          ok: true,
          json: async () =>
            createMockJournalListResponse([createMockJournal('2')], {
              page: 2,
              total_pages: 2,
            }),
        } as Response);

      const { result } = renderHook(
        () =>
          useAllJournals({ date_from: '2026-04-12', date_to: '2026-04-20' }),
        { wrapper: createWrapper }
      );

      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      expect(result.current.data?.data.map(journal => journal.id)).toEqual([
        '1',
        '2',
      ]);
      expect(mockFetch.mock.calls[0][0]).toContain('page=1');
      expect(mockFetch.mock.calls[0][0]).toContain('limit=100');
      expect(mockFetch.mock.calls[1][0]).toContain('page=2');
    });

    it('keeps its whole listing apart from a single page with the same filters', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () =>
          createMockJournalListResponse([createMockJournal('1')]),
      } as Response);
      const filters = { date_from: '2026-04-12', date_to: '2026-04-20' };

      const { result } = renderHook(() => useAllJournals(filters), {
        wrapper: createWrapper,
      });

      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      expect(
        queryClient.getQueryData(journalKeys.list(filters))
      ).toBeUndefined();
    });
  });

  describe('useJournals', () => {
    it('should fetch journals successfully', async () => {
      const mockResponse = createMockJournalListResponse([
        createMockJournal('1'),
      ]);

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(() => useJournals(), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data?.data).toHaveLength(1);
      expect(result.current.data?.data[0].attributes.title).toBe(
        'Test Journal'
      );
    });

    it('should apply filters to query', async () => {
      const filters = {
        search: 'test',
        types: [JournalType.NOTE, JournalType.EVENT],
        contact_id: 'contact-1',
        tag_ids: ['tag-1', 'tag-2'],
        date_from: '2024-01-01',
        date_to: '2024-12-31',
      };

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: [], meta: {} }),
      } as Response);

      renderHook(() => useJournals(filters), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(mockFetch).toHaveBeenCalled();
      });

      // Backend expects singular 'type' and 'start_date'/'end_date', and a
      // repeatable 'tag_ids' param (one entry per selected tag).
      const expectedUrl =
        '/api/journals?search=test&type=note&contact_id=contact-1&tag_ids=tag-1&tag_ids=tag-2&start_date=2024-01-01&end_date=2024-12-31';
      expect(mockFetch).toHaveBeenCalledWith(expectedUrl, expect.any(Object));
    });

    it('should send every selected tag as a repeated tag_ids param', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: [], meta: {} }),
      } as Response);

      renderHook(() => useJournals({ tag_ids: ['tag-a', 'tag-b', 'tag-c'] }), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(mockFetch).toHaveBeenCalled();
      });

      const url = new URL(
        mockFetch.mock.calls[0][0] as string,
        'http://localhost'
      );
      expect(url.searchParams.getAll('tag_ids')).toEqual([
        'tag-a',
        'tag-b',
        'tag-c',
      ]);
    });

    it('should send a single tag as tag_ids, not the legacy tag_id param', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: [], meta: {} }),
      } as Response);

      renderHook(() => useJournals({ tag_ids: ['tag-only'] }), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(mockFetch).toHaveBeenCalled();
      });

      const url = new URL(
        mockFetch.mock.calls[0][0] as string,
        'http://localhost'
      );
      expect(url.searchParams.getAll('tag_ids')).toEqual(['tag-only']);
      expect(url.searchParams.has('tag_id')).toBe(false);
    });

    it('should omit tag params entirely when no tags are selected', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: [], meta: {} }),
      } as Response);

      renderHook(() => useJournals({ tag_ids: [], search: 'x' }), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(mockFetch).toHaveBeenCalled();
      });

      const requestedUrl = mockFetch.mock.calls[0][0] as string;
      expect(requestedUrl).not.toContain('tag_ids');
      expect(requestedUrl).not.toContain('tag_id');
    });

    it('should handle fetch error', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({
          errors: [{ detail: 'Failed to fetch journals' }],
        }),
      } as Response);

      const { result } = renderHook(() => useJournals(), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(result.current.error).toBeTruthy();
    });

    it('should use the fetch fallback error when list detail is missing', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({ errors: [{}] }),
      } as Response);

      const { result } = renderHook(() => useJournals(), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(result.current.error).toEqual(new Error('Failed to fetch data'));
    });
  });

  describe('useJournal', () => {
    it('should fetch single journal successfully', async () => {
      const mockResponse = createMockJournalResponse(createMockJournal('1'));

      mockFetch.mockResolvedValueOnce(mockApiResponse(mockResponse));

      const { result } = renderHook(() => useJournal('1'), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data?.data.id).toBe('1');
      expect(result.current.data?.data.attributes.title).toBe('Test Journal');
    });

    it('should use the fetch fallback error when detail is missing', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({ errors: [{}] }),
      } as Response);

      const { result } = renderHook(() => useJournal('1'), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(result.current.error).toEqual(new Error('Failed to fetch data'));
    });
  });

  describe('useSearchJournals', () => {
    it('should search journals successfully', async () => {
      const mockResponse = createMockJournalListResponse([
        createMockJournal('1', {
          title: 'Matching Journal',
          content: 'Content',
        }),
      ]);

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(() => useSearchJournals('test'), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data?.data).toHaveLength(1);
    });

    it('should not search with empty query by default', async () => {
      const { result } = renderHook(() => useSearchJournals(''), {
        wrapper: createWrapper,
      });

      expect(result.current.fetchStatus).toBe('idle');
      expect(mockFetch).not.toHaveBeenCalled();
    });
  });

  describe('useJournalSearch', () => {
    afterEach(() => {
      jest.useRealTimers();
    });

    const respondWith = (ids: string[]) =>
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () =>
          createMockJournalListResponse(ids.map(id => createMockJournal(id))),
      } as Response);

    it('searches the journal list endpoint once the query settles', async () => {
      respondWith(['1', '2']);

      const { result } = renderHook(() => useJournalSearch('hike'), {
        wrapper: createWrapper,
      });

      await waitFor(() => expect(result.current.journals).toHaveLength(2));
      expect(mockFetch).toHaveBeenCalledTimes(1);
      expect(mockFetch.mock.calls[0][0]).toBe(
        '/api/journals?search=hike&limit=20'
      );
    });

    it('leaves out the excluded journal', async () => {
      respondWith(['1', '2', '3']);

      const { result } = renderHook(
        () => useJournalSearch('hike', { excludeJournalId: '2' }),
        { wrapper: createWrapper }
      );

      await waitFor(() => expect(result.current.journals).toHaveLength(2));
      expect(result.current.journals.map(journal => journal.id)).toEqual([
        '1',
        '3',
      ]);
    });

    it('sends nothing for a blank query', () => {
      const { result } = renderHook(() => useJournalSearch('   '), {
        wrapper: createWrapper,
      });

      expect(result.current.searchedFor).toBe('');
      expect(result.current.journals).toEqual([]);
      expect(mockFetch).not.toHaveBeenCalled();
    });

    it('lists recent journals for a blank query when asked to', async () => {
      respondWith(['1', '2', '3']);

      const { result } = renderHook(
        () =>
          useJournalSearch('', {
            excludeJournalId: '2',
            recentWhenBlank: true,
          }),
        { wrapper: createWrapper }
      );

      await waitFor(() => expect(result.current.journals).toHaveLength(2));
      expect(mockFetch.mock.calls[0][0]).toBe('/api/journals?limit=20');
      expect(result.current.searchedFor).toBe('');
    });

    it('keeps showing the last results while the next search loads', async () => {
      jest.useFakeTimers();
      respondWith(['1']);
      mockFetch.mockReturnValueOnce(new Promise(() => {}));

      const { result, rerender } = renderHook(
        ({ query }) => useJournalSearch(query),
        { wrapper: createWrapper, initialProps: { query: '' } }
      );
      rerender({ query: 'hike' });
      act(() => {
        jest.advanceTimersByTime(JOURNAL_SEARCH_DEBOUNCE_MS);
      });
      await waitFor(() => expect(result.current.searchedFor).toBe('hike'));

      rerender({ query: 'hiker' });
      act(() => {
        jest.advanceTimersByTime(JOURNAL_SEARCH_DEBOUNCE_MS);
      });

      await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(2));
      expect(result.current.journals).toHaveLength(1);
      expect(result.current.searchedFor).toBe('hike');
    });

    it('waits for typing to pause before searching', async () => {
      jest.useFakeTimers();
      respondWith(['1']);

      const { result, rerender } = renderHook(
        ({ query }) => useJournalSearch(query),
        { wrapper: createWrapper, initialProps: { query: '' } }
      );
      rerender({ query: 'h' });
      rerender({ query: 'hi' });
      rerender({ query: 'hike' });

      act(() => {
        jest.advanceTimersByTime(JOURNAL_SEARCH_DEBOUNCE_MS - 1);
      });
      expect(mockFetch).not.toHaveBeenCalled();

      act(() => {
        jest.advanceTimersByTime(1);
      });
      await waitFor(() => expect(result.current.journals).toHaveLength(1));
      expect(mockFetch).toHaveBeenCalledTimes(1);
      expect(mockFetch.mock.calls[0][0]).toContain('search=hike');
    });

    it('caches beneath the journal lists, so journal writes refresh it', async () => {
      respondWith(['1']);

      const { result } = renderHook(() => useJournalSearch('hike'), {
        wrapper: createWrapper,
      });

      await waitFor(() => expect(result.current.journals).toHaveLength(1));
      const [[key]] = queryClient.getQueriesData({
        queryKey: journalKeys.lists(),
      });
      expect(key).toEqual(
        journalKeys.pickerSearch({ search: 'hike', limit: 20 })
      );
    });

    it('keeps its results apart from a journal list with the same filters', async () => {
      respondWith(['1']);

      const { result } = renderHook(() => useJournalSearch('hike'), {
        wrapper: createWrapper,
      });

      await waitFor(() => expect(result.current.journals).toHaveLength(1));
      expect(
        queryClient.getQueryData(
          journalKeys.list({ search: 'hike', limit: 20 })
        )
      ).toBeUndefined();
    });
  });

  describe('useJournalTags', () => {
    it('should fetch journal tags successfully', async () => {
      const mockResponse = {
        data: [
          {
            id: '1',
            type: 'journal-tags',
            attributes: { name: 'Tag 1', color: '#FF0000', parent_id: null },
          },
          {
            id: '2',
            type: 'journal-tags',
            attributes: { name: 'Tag 2', color: '#00FF00', parent_id: '1' },
          },
        ],
      };

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(() => useJournalTags(), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data?.data).toHaveLength(2);
      expect(result.current.data?.data[0]).toEqual({
        id: '1',
        name: 'Tag 1',
        color: '#FF0000',
        description: null,
        parent_id: null,
      });
      // Hierarchy is preserved so the editor can render the parent path
      expect(result.current.data?.data[1].parent_id).toBe('1');
    });

    it('should map the tag description so the edit dialog can show it', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          data: [
            {
              id: '1',
              type: 'journal-tags',
              attributes: {
                name: 'Tag 1',
                color: '#FF0000',
                description: 'Outdoor entries',
                parent_id: null,
              },
            },
          ],
        }),
      } as Response);

      const { result } = renderHook(() => useJournalTags(), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data?.data[0].description).toBe('Outdoor entries');
    });
  });

  describe('useCreateJournalTag', () => {
    it('should POST a journal-tags resource and return the created id', async () => {
      const mockResponse = {
        data: {
          id: 'new-tag-id',
          type: 'journal-tags',
          attributes: { name: 'Holiday', color: '#DD6B20', parent_id: null },
        },
      };

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(() => useCreateJournalTag(), {
        wrapper: createWrapper,
      });

      let created: Awaited<ReturnType<typeof result.current.mutateAsync>>;
      await act(async () => {
        created = await result.current.mutateAsync({
          name: 'Holiday',
          color: '#DD6B20',
        });
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/tags',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            data: {
              type: 'journal-tags',
              attributes: { name: 'Holiday', color: '#DD6B20' },
            },
          }),
        })
      );
      expect(created!.data.id).toBe('new-tag-id');
    });

    it('should throw the JSON:API error detail on failure', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({ errors: [{ detail: 'Name already exists' }] }),
      } as Response);

      const { result } = renderHook(() => useCreateJournalTag(), {
        wrapper: createWrapper,
      });

      await expect(
        result.current.mutateAsync({ name: 'Dup', color: '#DD6B20' })
      ).rejects.toThrow('Name already exists');
    });

    it('should invalidate the journal tag list on success', async () => {
      const mockResponse = {
        data: {
          id: 'new-tag-id',
          type: 'journal-tags',
          attributes: { name: 'Holiday', color: '#DD6B20', parent_id: null },
        },
      };

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');

      const { result } = renderHook(() => useCreateJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({ name: 'Holiday', color: '#DD6B20' });
      });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalTagKeys.lists(),
      });
      // A new tag can appear in any open journal's tag editor, so the journal
      // queries are refreshed alongside the tag list.
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.all,
      });
    });
  });

  describe('useUpdateJournalTag', () => {
    const updatedTagResponse = {
      data: {
        id: 'tag-1',
        type: 'journal-tags',
        attributes: {
          name: 'Bouldering',
          color: '#38A169',
          description: 'Indoor bouldering',
          parent_id: 'parent-1',
        },
      },
    };

    it('should PATCH the journal-tags resource with the supplied attributes', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => updatedTagResponse,
      } as Response);

      const { result } = renderHook(() => useUpdateJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          id: 'tag-1',
          attributes: {
            name: 'Bouldering',
            color: '#38A169',
            description: 'Indoor bouldering',
            parent_id: 'parent-1',
          },
        });
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/tags/tag-1',
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({
            data: {
              type: 'journal-tags',
              id: 'tag-1',
              attributes: {
                name: 'Bouldering',
                color: '#38A169',
                description: 'Indoor bouldering',
                parent_id: 'parent-1',
              },
            },
          }),
        })
      );
    });

    it('should send an explicit null parent_id to move a tag to the root', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => updatedTagResponse,
      } as Response);

      const { result } = renderHook(() => useUpdateJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          id: 'tag-1',
          attributes: { name: 'Bouldering', parent_id: null },
        });
      });

      const body = JSON.parse(
        (mockFetch.mock.calls[0][1] as RequestInit).body as string
      );
      expect(body.data.attributes).toHaveProperty('parent_id', null);
    });

    it('should invalidate both the tag list and the journal queries on success', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => updatedTagResponse,
      } as Response);

      const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');

      const { result } = renderHook(() => useUpdateJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          id: 'tag-1',
          attributes: { name: 'Bouldering' },
        });
      });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalTagKeys.lists(),
      });
      // A rename or recolour changes the chips rendered on the journals list
      // and on any open journal detail page.
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.all,
      });
    });

    it('should show a success toast on success', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => updatedTagResponse,
      } as Response);

      const { result } = renderHook(() => useUpdateJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          id: 'tag-1',
          attributes: { name: 'Bouldering' },
        });
      });

      expect(toast.success).toHaveBeenCalledWith('Tag updated successfully');
    });

    it('should surface the API error to the user as a toast', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({
          errors: [{ detail: 'Tag name already exists' }],
        }),
      } as Response);

      const { result } = renderHook(() => useUpdateJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await expect(
          result.current.mutateAsync({
            id: 'tag-1',
            attributes: { name: 'Duplicate' },
          })
        ).rejects.toThrow('Tag name already exists');
      });

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith('Tag name already exists');
      });
    });
  });

  describe('useAddJournalTag', () => {
    it('should POST the tag assignment to the journal relationships endpoint', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse({ data: {} }));

      const { result } = renderHook(() => useAddJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          tagId: 'tag-1',
        });
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/journal-1/relationships/tags',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            data: { type: 'journal-tag', attributes: { tag_id: 'tag-1' } },
          }),
        })
      );
    });

    it('should invalidate the journal detail and list queries on success', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse({ data: {} }));

      const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');

      const { result } = renderHook(() => useAddJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          tagId: 'tag-1',
        });
      });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.detail('journal-1'),
      });
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.lists(),
      });
    });

    it('should show a success toast on success', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse({ data: {} }));

      const { result } = renderHook(() => useAddJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          tagId: 'tag-1',
        });
      });

      expect(toast.success).toHaveBeenCalledWith('Tag added successfully');
    });

    it('should surface the API error to the user as a toast', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 422,
        json: async () => ({ errors: [{ detail: 'Tag not found' }] }),
      } as Response);

      const { result } = renderHook(() => useAddJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await expect(
          result.current.mutateAsync({
            tagId: 'missing',
          })
        ).rejects.toThrow('Tag not found');
      });

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith('Tag not found');
      });
    });
  });

  describe('useRemoveJournalTag', () => {
    it('should DELETE the tag assignment from the journal relationships endpoint', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse({ data: {} }));

      const { result } = renderHook(() => useRemoveJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          tagId: 'tag-1',
        });
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/journal-1/relationships/tags/tag-1',
        expect.objectContaining({ method: 'DELETE' })
      );
    });

    it('should invalidate the journal detail and list queries on success', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse({ data: {} }));

      const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');

      const { result } = renderHook(() => useRemoveJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          tagId: 'tag-1',
        });
      });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.detail('journal-1'),
      });
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.lists(),
      });
    });

    it('should show a success toast on success', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse({ data: {} }));

      const { result } = renderHook(() => useRemoveJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          tagId: 'tag-1',
        });
      });

      expect(toast.success).toHaveBeenCalledWith('Tag removed successfully');
    });

    it('should surface the API error to the user as a toast', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 422,
        json: async () => ({ errors: [{ detail: 'Assignment not found' }] }),
      } as Response);

      const { result } = renderHook(() => useRemoveJournalTag('journal-1'), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await expect(
          result.current.mutateAsync({
            tagId: 'missing',
          })
        ).rejects.toThrow('Assignment not found');
      });

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith('Assignment not found');
      });
    });
  });

  describe('useDeleteJournalTag', () => {
    // The endpoint answers 204 No Content, so the fetcher must not try to read
    // a body on the success path.
    const noContentResponse = {
      ok: true,
      status: 204,
      json: async () => {
        throw new Error('204 responses carry no body');
      },
    } as unknown as Response;

    it('should DELETE the journal tag resource', async () => {
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const { result } = renderHook(() => useDeleteJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync('tag-1');
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/tags/tag-1',
        // The session cookie is what authenticates the request; without it the
        // endpoint 401s in production but every mocked test would still pass.
        expect.objectContaining({
          method: 'DELETE',
          credentials: 'include',
        })
      );
    });

    it('should invalidate both the tag list and the journal queries on success', async () => {
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');

      const { result } = renderHook(() => useDeleteJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync('tag-1');
      });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalTagKeys.lists(),
      });
      // The deleted tag disappears from the sidebar tree, from the chips on the
      // journals list and from any open journal's tag editor.
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.all,
      });
    });

    it('should cancel in-flight fetches before invalidating them', async () => {
      // A list fetch that started before the delete would otherwise settle
      // after the invalidation, writing pre-delete rows into a cache that is
      // then fresh for staleTime — leaving the deleted tag on screen.
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const calls: string[] = [];
      jest
        .spyOn(queryClient, 'cancelQueries')
        .mockImplementation(async filters => {
          calls.push(`cancel:${JSON.stringify(filters?.queryKey)}`);
        });
      jest
        .spyOn(queryClient, 'invalidateQueries')
        .mockImplementation(async filters => {
          calls.push(`invalidate:${JSON.stringify(filters?.queryKey)}`);
        });

      const { result } = renderHook(() => useDeleteJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync('tag-1');
      });

      // The refresh is fire-and-forget so the success toast is not held behind
      // a refetch, hence waiting for the order rather than asserting it inline.
      await waitFor(() => {
        expect(calls).toEqual([
          `cancel:${JSON.stringify(journalTagKeys.lists())}`,
          `cancel:${JSON.stringify(journalKeys.all)}`,
          // The dashboard joined this list in ITER18-004 Phase 4f, for the
          // reason the journal queries are already here: deleting a tag
          // un-assigns it from every journal, and the agenda renders a
          // journal's tags.
          `cancel:${JSON.stringify(homeDashboardKeys.all)}`,
          `invalidate:${JSON.stringify(journalTagKeys.lists())}`,
          `invalidate:${JSON.stringify(journalKeys.all)}`,
          `invalidate:${JSON.stringify(homeDashboardKeys.all)}`,
        ]);
      });
    });

    it('should show a success toast on success', async () => {
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const { result } = renderHook(() => useDeleteJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync('tag-1');
      });

      expect(toast.success).toHaveBeenCalledWith('Tag deleted successfully');
    });

    it('should surface the API error to the user as a toast', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({ errors: [{ detail: 'Tag not found' }] }),
      } as Response);

      const { result } = renderHook(() => useDeleteJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await expect(result.current.mutateAsync('missing')).rejects.toThrow(
          'Tag not found'
        );
      });

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith('Tag not found');
      });
    });
  });

  describe('useMergeJournalTag', () => {
    const noContentResponse = {
      ok: true,
      status: 204,
      json: async () => {
        throw new Error('204 responses carry no body');
      },
    } as unknown as Response;

    it('should POST the target tag to the source tag merge endpoint', async () => {
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const { result } = renderHook(() => useMergeJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          sourceId: 'source-1',
          targetId: 'target-1',
        });
      });

      // The controller rejects any other resource type with a 400, so the
      // envelope is part of the contract rather than decoration.
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/tags/source-1/merge',
        expect.objectContaining({
          method: 'POST',
          credentials: 'include',
          body: JSON.stringify({
            data: {
              type: 'journal-tags',
              attributes: { target_tag_id: 'target-1' },
            },
          }),
        })
      );
    });

    it('should invalidate both the tag list and the journal queries on success', async () => {
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');

      const { result } = renderHook(() => useMergeJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          sourceId: 'source-1',
          targetId: 'target-1',
        });
      });

      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalTagKeys.lists(),
      });
      // Journals tagged with the source now carry the target instead.
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: journalKeys.all,
      });
    });

    it('should show a success toast on success', async () => {
      mockFetch.mockResolvedValueOnce(noContentResponse);

      const { result } = renderHook(() => useMergeJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await result.current.mutateAsync({
          sourceId: 'source-1',
          targetId: 'target-1',
        });
      });

      expect(toast.success).toHaveBeenCalledWith('Tag successfully merged');
    });

    it('should surface the API error to the user as a toast', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({
          errors: [{ detail: 'Cannot merge a tag into its own descendant' }],
        }),
      } as Response);

      const { result } = renderHook(() => useMergeJournalTag(), {
        wrapper: createWrapper,
      });

      await act(async () => {
        await expect(
          result.current.mutateAsync({
            sourceId: 'source-1',
            targetId: 'child-1',
          })
        ).rejects.toThrow('Cannot merge a tag into its own descendant');
      });

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(
          'Cannot merge a tag into its own descendant'
        );
      });
    });
  });

  describe('useCreateJournal', () => {
    it('should create journal successfully', async () => {
      const mockResponse = createMockJournalResponse(
        createMockJournal('1', { title: 'New Journal', content: 'Content' })
      );

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(() => useCreateJournal(), {
        wrapper: createWrapper,
      });

      const formData = {
        title: 'New Journal',
        content: 'Content',
        event_date_range: {
          start: '2024-01-01',
          end: '2024-01-01',
        },
      };

      result.current.mutate(formData);

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals',
        expect.objectContaining({
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
        })
      );
    });
  });

  describe('useUpdateJournal', () => {
    it('should update journal successfully', async () => {
      const mockResponse = createMockJournalResponse(
        createMockJournal('1', {
          title: 'Updated Journal',
          content: 'Updated content',
          updated_at: '2024-01-02T00:00:00Z',
        })
      );

      mockFetch.mockResolvedValueOnce(mockApiResponse(mockResponse));

      const { result } = renderHook(() => useUpdateJournal('1'), {
        wrapper: createWrapper,
      });

      result.current.mutate({ title: 'Updated Journal' });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/1',
        expect.objectContaining({
          method: 'PATCH',
        })
      );
    });
  });

  describe('useDeleteJournal', () => {
    it('should delete journal successfully', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({}),
      } as Response);

      const { result } = renderHook(() => useDeleteJournal(), {
        wrapper: createWrapper,
      });

      result.current.mutate('1');

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/1',
        expect.objectContaining({
          method: 'DELETE',
        })
      );
    });

    it('throws a JournalApiError carrying the refusal code and its blockers', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 409,
        json: async () => anchoredTasksRefusal(),
      } as Response);

      const { result } = renderHook(() => useDeleteJournal(), {
        wrapper: createWrapper,
      });

      result.current.mutate('1');

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      const error = result.current.error as JournalApiError;
      expect(error).toBeInstanceOf(JournalApiError);
      expect(error.message).toBe(REFUSAL_DETAIL);
      expect(error.status).toBe(409);
      expect(error.code).toBe('JOURNAL_HAS_ANCHORED_TASKS');
      expect(error.meta?.journal_id).toBe(10);
    });

    it('leaves the blocked refusal for the dialog rather than toasting it', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 409,
        json: async () => anchoredTasksRefusal(),
      } as Response);

      const { result } = renderHook(() => useDeleteJournal(), {
        wrapper: createWrapper,
      });

      result.current.mutate('1');

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(toast.error).not.toHaveBeenCalled();
    });

    it('still toasts a failure that is not the anchored-tasks refusal', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 500,
        json: async () => ({
          errors: [{ status: '500', detail: 'Something broke' }],
        }),
      } as Response);

      const { result } = renderHook(() => useDeleteJournal(), {
        wrapper: createWrapper,
      });

      result.current.mutate('1');

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(toast.error).toHaveBeenCalledWith('Something broke');
    });

    it('survives a refusal that carries no JSON body at all', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        status: 502,
        json: async () => {
          throw new SyntaxError('Unexpected token < in JSON');
        },
      } as unknown as Response);

      const { result } = renderHook(() => useDeleteJournal(), {
        wrapper: createWrapper,
      });

      result.current.mutate('1');

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      const error = result.current.error as JournalApiError;
      expect(error).toBeInstanceOf(JournalApiError);
      expect(error.message).toBe('Failed to delete item');
      expect(error.code).toBeUndefined();
    });
  });

  describe('blockingTasksFrom', () => {
    it('reads the blockers off the anchored-tasks refusal', () => {
      const error = new JournalApiError(
        REFUSAL_DETAIL,
        409,
        'JOURNAL_HAS_ANCHORED_TASKS',
        anchoredTasksRefusal().errors[0].meta
      );

      expect(blockingTasksFrom(error)).toEqual([
        {
          task_id: 7,
          text: 'print the permit',
          status: TaskStatus.NOT_DONE,
          blocking_roles: ['due'],
          action_journal_id: 20,
          action_journal_title: 'Monday Planning',
        },
      ]);
    });

    it('returns null for anything that is not that refusal', () => {
      expect(blockingTasksFrom(new Error('boom'))).toBeNull();
      expect(blockingTasksFrom(undefined)).toBeNull();
      expect(
        blockingTasksFrom(new JournalApiError('nope', 404, 'JOURNAL_NOT_FOUND'))
      ).toBeNull();
    });

    it('returns null when the refusal carries no usable blockers', () => {
      // The code alone is not enough to render an explanation: a payload
      // whose blockers are missing or malformed must fall back to the prose
      // rather than render an empty list that reads as "nothing blocks this".
      expect(
        blockingTasksFrom(
          new JournalApiError(REFUSAL_DETAIL, 409, 'JOURNAL_HAS_ANCHORED_TASKS')
        )
      ).toBeNull();
      expect(
        blockingTasksFrom(
          new JournalApiError(
            REFUSAL_DETAIL,
            409,
            'JOURNAL_HAS_ANCHORED_TASKS',
            { journal_id: 10, blocking_tasks: [] }
          )
        )
      ).toBeNull();
      expect(
        blockingTasksFrom(
          new JournalApiError(
            REFUSAL_DETAIL,
            409,
            'JOURNAL_HAS_ANCHORED_TASKS',
            { journal_id: 10, blocking_tasks: [{ task_id: 7 }] }
          )
        )
      ).toBeNull();
    });
  });

  describe('useJournalDeletePreview', () => {
    /** The body `GET /api/journals/{id}/delete-preview` really sends. */
    const preview = (count: number) => ({
      data: {
        type: 'journal-delete-previews',
        id: '10',
        attributes: { list_tasks_losing_link: count },
      },
    });

    it('reads how many list tasks would lose their link', async () => {
      mockFetch.mockResolvedValueOnce(mockApiResponse(preview(3)));

      const { result } = renderHook(
        () => useJournalDeletePreview('10', { enabled: true }),
        { wrapper: createWrapper }
      );

      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      expect(result.current.data).toBe(3);
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals/10/delete-preview',
        expect.objectContaining({ credentials: 'include' })
      );
    });

    it('does not refetch on window focus while the dialog is open', async () => {
      // A refetch would blank the count and hold the confirm mid-decision;
      // the count is already read afresh on every open.
      mockFetch.mockResolvedValue(mockApiResponse(preview(3)));

      const { result } = renderHook(
        () => useJournalDeletePreview('10', { enabled: true }),
        { wrapper: createWrapper }
      );
      await waitFor(() => expect(result.current.isSuccess).toBe(true));

      await act(async () => {
        focusManager.setFocused(false);
        focusManager.setFocused(true);
        await new Promise(resolve => setTimeout(resolve, 0));
      });

      expect(mockFetch).toHaveBeenCalledTimes(1);
      focusManager.setFocused(undefined);
    });

    it('asks nothing while it is not enabled', () => {
      // The dialog enables it only while open: a closed dialog on every
      // journal page must not cost a request.
      renderHook(() => useJournalDeletePreview('10', { enabled: false }), {
        wrapper: createWrapper,
      });

      expect(mockFetch).not.toHaveBeenCalled();
    });

    it('fails on a 404 rather than answering zero', async () => {
      // Missing or somebody else's journal. Reading that as "no list tasks"
      // would tell the user nothing will be lost when nobody checked.
      mockFetch.mockResolvedValueOnce(
        mockApiResponse(
          { errors: [{ status: '404', detail: 'Journal not found' }] },
          { status: 404 }
        )
      );

      const { result } = renderHook(
        () => useJournalDeletePreview('10', { enabled: true }),
        { wrapper: createWrapper }
      );

      await waitFor(() => expect(result.current.isError).toBe(true));
      expect(result.current.data).toBeUndefined();
    });
  });

  describe('useContactJournals', () => {
    it('should fetch journals for a contact', async () => {
      const mockJournals = [
        createMockJournal('1', { title: 'Journal 1' }),
        createMockJournal('2', { title: 'Journal 2' }),
      ];
      const mockResponse = createMockJournalListResponse(mockJournals);

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(() => useContactJournals('123'), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toEqual(mockResponse);
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/contacts/123/journals?page=1&limit=20',
        expect.objectContaining({
          credentials: 'include',
        })
      );
    });

    it('should filter by relationship type', async () => {
      const mockJournals = [createMockJournal('1')];
      const mockResponse = createMockJournalListResponse(mockJournals);

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(
        () => useContactJournals('123', { relationship_type: 'PARTICIPANT' }),
        { wrapper: createWrapper }
      );

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/contacts/123/journals?page=1&limit=20&relationship_type=PARTICIPANT',
        expect.objectContaining({
          credentials: 'include',
        })
      );
    });

    it('should handle pagination', async () => {
      const mockJournals = [createMockJournal('1')];
      const mockResponse = createMockJournalListResponse(mockJournals);

      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      } as Response);

      const { result } = renderHook(
        () => useContactJournals('123', { page: 2, limit: 10 }),
        { wrapper: createWrapper }
      );

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(mockFetch).toHaveBeenCalledWith(
        '/api/contacts/123/journals?page=2&limit=10',
        expect.objectContaining({
          credentials: 'include',
        })
      );
    });

    it('should handle errors', async () => {
      const mockError = {
        errors: [{ detail: 'Contact not found' }],
      };

      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => mockError,
      } as Response);

      const { result } = renderHook(() => useContactJournals('999'), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(result.current.error).toEqual(new Error('Contact not found'));
    });

    it('should use the fetch fallback error when detail is missing', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({ errors: [{}] }),
      } as Response);

      const { result } = renderHook(() => useContactJournals('123'), {
        wrapper: createWrapper,
      });

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(result.current.error).toEqual(new Error('Failed to fetch data'));
    });
  });

  describe('Calendar Hooks', () => {
    describe('useCalendars', () => {
      it('should fetch calendars successfully', async () => {
        const mockResponse = {
          data: [{ id: '1', attributes: { name: 'Cal 1', color: '#000000' } }],
        };

        mockFetch.mockResolvedValueOnce({
          ok: true,
          json: async () => mockResponse,
        } as Response);

        const { result } = renderHook(() => useCalendars(), {
          wrapper: createWrapper,
        });
        await waitFor(() => {
          expect(result.current.isSuccess).toBe(true);
        });

        expect(result.current.data?.data).toHaveLength(1);
        expect(mockFetch).toHaveBeenCalledWith(
          '/api/calendars',
          expect.any(Object)
        );
      });
    });

    describe('useCreateCalendar', () => {
      it('should create calendar successfully', async () => {
        mockFetch.mockResolvedValueOnce({
          ok: true,
          json: async () => ({ data: { id: '1' } }),
        } as Response);

        const { result } = renderHook(() => useCreateCalendar(), {
          wrapper: createWrapper,
        });
        result.current.mutate({ name: 'New Cal', color: '#ff0000' });

        await waitFor(() => {
          expect(result.current.isSuccess).toBe(true);
        });
        expect(mockFetch).toHaveBeenCalledWith(
          '/api/calendars',
          expect.objectContaining({ method: 'POST' })
        );
      });

      it('should use the create fallback error when detail is missing', async () => {
        mockFetch.mockResolvedValueOnce({
          ok: false,
          json: async () => ({ errors: [{}] }),
        } as Response);

        const { result } = renderHook(() => useCreateCalendar(), {
          wrapper: createWrapper,
        });
        result.current.mutate({ name: 'New Cal', color: '#ff0000' });

        await waitFor(() => {
          expect(result.current.isError).toBe(true);
        });

        expect(result.current.error).toEqual(
          new Error('Failed to create item')
        );
      });
    });

    describe('useUpdateCalendar', () => {
      it('should update calendar successfully', async () => {
        mockFetch.mockResolvedValueOnce({
          ok: true,
          json: async () => ({ data: { id: '1' } }),
        } as Response);

        const { result } = renderHook(() => useUpdateCalendar(), {
          wrapper: createWrapper,
        });
        result.current.mutate({ id: '1', data: { name: 'Updated Cal' } });

        await waitFor(() => {
          expect(result.current.isSuccess).toBe(true);
        });
        expect(mockFetch).toHaveBeenCalledWith(
          '/api/calendars/1',
          expect.objectContaining({ method: 'PUT' })
        );
      });
    });

    describe('useDeleteCalendar', () => {
      it('should delete calendar successfully', async () => {
        mockFetch.mockResolvedValueOnce({
          ok: true,
          json: async () => ({}),
        } as Response);

        const { result } = renderHook(() => useDeleteCalendar(), {
          wrapper: createWrapper,
        });
        result.current.mutate('1');

        await waitFor(() => {
          expect(result.current.isSuccess).toBe(true);
        });
        expect(mockFetch).toHaveBeenCalledWith(
          '/api/calendars/1',
          expect.objectContaining({ method: 'DELETE' })
        );
      });

      it('resolves only once the calendar list has been re-read', async () => {
        mockFetch.mockResolvedValueOnce({
          ok: true,
          json: async () => ({}),
        } as Response);
        let release = () => {};
        const refetched = new Promise<void>(resolve => {
          release = resolve;
        });
        const { result } = renderHook(() => useDeleteCalendar(), {
          wrapper: createWrapper,
        });
        jest.spyOn(queryClient, 'invalidateQueries').mockReturnValue(refetched);
        let settled = false;
        const pending = result.current.mutateAsync('1').then(() => {
          settled = true;
        });

        await waitFor(() =>
          expect(queryClient.invalidateQueries).toHaveBeenCalled()
        );
        await act(async () => {
          await Promise.resolve();
        });
        expect(settled).toBe(false);

        release();
        await act(() => pending);
        expect(settled).toBe(true);
      });
    });
  });

  describe('useMergeJournal', () => {
    it('does not wait on a refetch of the journal the merge deleted', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({}),
      } as Response);
      let sourceFetches = 0;
      const { result } = renderHook(
        () => {
          useQuery({
            queryKey: journalKeys.detail('2'),
            queryFn: () => {
              sourceFetches += 1;
              return sourceFetches === 1
                ? Promise.resolve({ id: '2' })
                : new Promise<never>(() => {});
            },
          });
          return useMergeJournal();
        },
        { wrapper: createWrapper }
      );
      await waitFor(() => expect(sourceFetches).toBe(1));

      await act(async () => {
        await result.current.mutateAsync({ targetId: '1', sourceId: '2' });
      });

      expect(sourceFetches).toBe(1);
    });

    it('resolves only once the merged journals have been re-read', async () => {
      mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({}),
      } as Response);
      let release = () => {};
      const refetched = new Promise<void>(resolve => {
        release = resolve;
      });
      const { result } = renderHook(() => useMergeJournal(), {
        wrapper: createWrapper,
      });
      jest.spyOn(queryClient, 'invalidateQueries').mockReturnValue(refetched);
      let settled = false;
      const pending = result.current
        .mutateAsync({ targetId: '1', sourceId: '2' })
        .then(() => {
          settled = true;
        });

      await waitFor(() =>
        expect(queryClient.invalidateQueries).toHaveBeenCalled()
      );
      await act(async () => {
        await Promise.resolve();
      });
      expect(settled).toBe(false);

      release();
      await act(() => pending);
      expect(settled).toBe(true);
    });
  });

  describe('useInfiniteJournals', () => {
    it('should use a distinct query key from useJournals for the same filters', async () => {
      const filters = {};

      mockFetch.mockResolvedValue({
        ok: true,
        json: async () => createMockJournalListResponse([]),
      } as Response);

      const { result: standardResult } = renderHook(
        () => useJournals(filters),
        { wrapper: createWrapper }
      );
      const { result: infiniteResult } = renderHook(
        () => useInfiniteJournals(filters),
        { wrapper: createWrapper }
      );

      await waitFor(() => {
        expect(standardResult.current.isSuccess).toBe(true);
        expect(infiniteResult.current.isSuccess).toBe(true);
      });

      const standardKey = journalKeys.list(filters);
      const infiniteKey = journalKeys.infiniteList(filters, {
        chunkDays: undefined,
        anchorDate: undefined,
      });
      expect(standardKey).not.toEqual(infiniteKey);
    });

    it('should fetch the next chunk when scrolling down (FUTURE)', async () => {
      const firstPage = createMockJournalListResponse(
        [createMockJournal('1')],
        { total: 1, page: 1, total_pages: 1, per_page: 100 }
      );
      const nextPage = createMockJournalListResponse([createMockJournal('2')], {
        total: 1,
        page: 1,
        total_pages: 1,
        per_page: 100,
      });

      mockFetch.mockImplementation(async (...args) => {
        const urlObj = String(args[0]);
        if (urlObj.includes('start_date=2026-04-07'))
          return { ok: true, json: async () => firstPage } as Response;
        if (urlObj.includes('start_date=2026-04-14'))
          return { ok: true, json: async () => nextPage } as Response;
        return {
          ok: true,
          json: async () => createMockJournalListResponse([]),
        } as Response;
      });

      const { result } = renderHook(
        () =>
          useInfiniteJournals({}, { anchorDate: '2026-04-10', chunkDays: 7 }),
        {
          wrapper: createWrapper,
        }
      );

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      // Initial fetch should be: April 7 to April 13
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/journals?start_date=2026-04-07&end_date=2026-04-13&limit=100',
        expect.any(Object)
      );

      await act(async () => {
        await result.current.fetchNextPage();
      });

      // Next fetch (FUTURE) should be: April 14 to April 20
      await waitFor(() => {
        expect(mockFetch).toHaveBeenCalledWith(
          '/api/journals?start_date=2026-04-14&end_date=2026-04-20&limit=100',
          expect.any(Object)
        );
      });
    });

    it('should fetch the previous chunk when scrolling up (PAST)', async () => {
      const firstPage = createMockJournalListResponse(
        [createMockJournal('1')],
        { total: 1, page: 1, total_pages: 1, per_page: 100 }
      );
      const previousPage = createMockJournalListResponse(
        [createMockJournal('2')],
        { total: 1, page: 1, total_pages: 1, per_page: 100 }
      );

      mockFetch.mockImplementation(async (...args) => {
        const urlObj = String(args[0]);
        if (urlObj.includes('start_date=2026-04-07'))
          return { ok: true, json: async () => firstPage } as Response;
        if (urlObj.includes('start_date=2026-03-31'))
          return { ok: true, json: async () => previousPage } as Response;
        return {
          ok: true,
          json: async () => createMockJournalListResponse([]),
        } as Response;
      });

      const { result } = renderHook(
        () =>
          useInfiniteJournals({}, { anchorDate: '2026-04-10', chunkDays: 7 }),
        {
          wrapper: createWrapper,
        }
      );

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      await act(async () => {
        await result.current.fetchPreviousPage();
      });

      // Previous fetch (PAST) should be: March 31 to April 06
      await waitFor(() => {
        expect(mockFetch).toHaveBeenCalledWith(
          '/api/journals?start_date=2026-03-31&end_date=2026-04-06&limit=100',
          expect.any(Object)
        );
      });
    });
  });
});

describe('journal list loading while a tag mutation resolves (#1203)', () => {
  let queryClient: QueryClient;

  const createWrapper = ({ children }: { children: ReactNode }) =>
    React.createElement(QueryClientProvider, { client: queryClient }, children);

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        // The app-wide stale time: without it a stale response that lands after
        // the invalidation would simply be refetched by the next render.
        queries: { retry: false, staleTime: 5 * 60 * 1000 },
        mutations: { retry: false },
      },
    });
    jest.clearAllMocks();
    mockFetch.mockReset();
  });

  it('shows the post-mutation list even when the pre-mutation fetch settles last', async () => {
    const beforeUpdate = createMockJournalListResponse([
      createMockJournal('journal-with-old-tag'),
    ]);
    const afterUpdate = createMockJournalListResponse([
      createMockJournal('journal-with-new-tag'),
    ]);

    let resolveFirstList: (value: Response) => void = () => {};
    let listRequests = 0;

    mockFetch.mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);

      if (url === '/api/journals') {
        listRequests += 1;
        // The first list request is the one already in flight when the
        // mutation resolves; it answers with pre-mutation rows, late.
        if (listRequests === 1) {
          return new Promise<Response>(resolve => {
            resolveFirstList = resolve;
          });
        }
        return Promise.resolve({
          ok: true,
          json: async () => afterUpdate,
        } as Response);
      }

      return Promise.resolve({
        ok: true,
        json: async () => ({
          data: {
            id: 'tag-1',
            type: 'journal-tags',
            attributes: { name: 'Bouldering' },
          },
        }),
      } as Response);
    });

    const { result } = renderHook(
      () => ({
        list: useJournals(),
        updateTag: useUpdateJournalTag(),
      }),
      { wrapper: createWrapper }
    );

    // The list is loading for the first time — it has no data yet, which is
    // precisely the case React Query's own cancelRefetch does not cover.
    await waitFor(() => expect(listRequests).toBe(1));
    expect(result.current.list.data).toBeUndefined();

    await act(async () => {
      await result.current.updateTag.mutateAsync({
        id: 'tag-1',
        attributes: { name: 'Bouldering' },
      });
    });

    // Only now does the pre-mutation request come back.
    resolveFirstList({
      ok: true,
      json: async () => beforeUpdate,
    } as Response);

    await waitFor(() => {
      expect(result.current.list.data?.data.map(j => j.id)).toEqual([
        'journal-with-new-tag',
      ]);
    });
  });
});

describe('useDismissReviewItem optimistic updates', () => {
  let queryClient: QueryClient;

  const createWrapper = ({ children }: { children: ReactNode }) =>
    React.createElement(QueryClientProvider, { client: queryClient }, children);

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });
    jest.clearAllMocks();
  });

  const listKey = reviewItemKeys.list('pending', 1, 20);
  const seedList = () =>
    queryClient.setQueryData(listKey, {
      data: [
        { id: 'r1', type: 'review-items', attributes: {} },
        { id: 'r2', type: 'review-items', attributes: {} },
      ],
    });

  it('removes the dismissed item from cached lists before the request resolves', async () => {
    seedList();

    let resolveFetch: (value: Response) => void = () => {};
    mockFetch.mockReturnValueOnce(
      new Promise<Response>(resolve => {
        resolveFetch = resolve;
      })
    );

    const { result } = renderHook(() => useDismissReviewItem(), {
      wrapper: createWrapper,
    });

    result.current.mutate('r1');

    await waitFor(() => {
      const cached = queryClient.getQueryData(listKey) as {
        data: { id: string }[];
      };
      expect(cached.data.map(i => i.id)).toEqual(['r2']);
    });

    resolveFetch({ ok: true, json: async () => ({}) } as Response);
  });

  it('rolls back the cached list when the dismiss request fails', async () => {
    seedList();

    mockFetch.mockResolvedValueOnce({
      ok: false,
      json: async () => ({ errors: [{ detail: 'Boom' }] }),
    } as Response);

    const { result } = renderHook(() => useDismissReviewItem(), {
      wrapper: createWrapper,
    });

    await expect(result.current.mutateAsync('r1')).rejects.toThrow('Boom');

    const cached = queryClient.getQueryData(listKey) as {
      data: { id: string }[];
    };
    expect(cached.data.map(i => i.id)).toEqual(['r1', 'r2']);
  });
});

/**
 * Regenerating a daily summary stales the **home dashboard**, whose headline is
 * that same summary entity (ITER18-004 Phase 4).
 *
 * The invalidation belongs to the mutation rather than to the card that calls
 * it, because the journals view regenerates the same row and leaves the
 * dashboard just as stale. This is the first invalidator of
 * `homeDashboardKeys.all`; the sections that follow inherit the convention.
 */
describe('useRegenerateDailySummary and the home dashboard', () => {
  let queryClient: QueryClient;

  const createWrapper = ({ children }: { children: ReactNode }) =>
    React.createElement(QueryClientProvider, { client: queryClient }, children);

  const SUMMARY_DATE = '2026-07-29';

  const regeneratedSummary = () => ({
    data: {
      type: 'journal-daily-summaries',
      id: SUMMARY_DATE,
      attributes: {
        summary_date: SUMMARY_DATE,
        summary_text: 'A busier Wednesday after all.',
        journal_count: 3,
        event_count: 2,
        contact_count: 4,
        mood_average: 7.5,
        status: 'generated',
      },
    },
  });

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });
    jest.clearAllMocks();
    mockFetch.mockReset();
  });

  it('invalidates the dashboard so its headline is re-read', async () => {
    const invalidateQueries = jest.spyOn(queryClient, 'invalidateQueries');
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => regeneratedSummary(),
    } as Response);

    const { result } = renderHook(() => useRegenerateDailySummary(), {
      wrapper: createWrapper,
    });

    await act(async () => {
      await result.current.mutateAsync(SUMMARY_DATE);
    });

    expect(invalidateQueries).toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: homeDashboardKeys.all })
    );
  });

  it('still writes the regenerated summary into the journals cache', async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => regeneratedSummary(),
    } as Response);

    const { result } = renderHook(() => useRegenerateDailySummary(), {
      wrapper: createWrapper,
    });

    await act(async () => {
      await result.current.mutateAsync(SUMMARY_DATE);
    });

    expect(
      queryClient.getQueryData([
        ...journalKeys.all,
        'daily-summary',
        SUMMARY_DATE,
      ])
    ).toEqual(regeneratedSummary());
  });

  it('leaves the dashboard alone when the regeneration fails', async () => {
    const invalidateQueries = jest.spyOn(queryClient, 'invalidateQueries');
    mockFetch.mockResolvedValueOnce({
      ok: false,
      json: async () => ({ errors: [{ detail: 'AI provider unavailable' }] }),
    } as Response);

    const { result } = renderHook(() => useRegenerateDailySummary(), {
      wrapper: createWrapper,
    });

    await expect(result.current.mutateAsync(SUMMARY_DATE)).rejects.toThrow(
      'AI provider unavailable'
    );

    expect(invalidateQueries).not.toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: homeDashboardKeys.all })
    );
  });
});

/**
 * **Every** journal write stales the home dashboard (ITER18-004 Phase 4f).
 *
 * The dashboard reads across journals — today's daily summary and its counters,
 * and the agenda's event journals with their tags and participants — so rather
 * than deciding per mutation which of those fields it happens to touch, every
 * journal writer invalidates it. The table below is the contract, and it is
 * enumerated rather than sampled because the first version of this fix covered
 * four writers and review found a fifth; a sampled test would have missed the
 * sixth just as easily.
 */
describe('journal writes and the home dashboard', () => {
  let queryClient: QueryClient;

  const createWrapper = ({ children }: { children: ReactNode }) =>
    React.createElement(QueryClientProvider, { client: queryClient }, children);

  const journalPayload = () =>
    createMockJournalResponse(createMockJournal('1', { title: 'Edited' }));

  beforeEach(() => {
    jest.useFakeTimers();
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });
    jest.clearAllMocks();
    mockFetch.mockReset();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  /**
   * Some writers defer their invalidation behind a 150 ms timer (it waits for
   * the write to be visible to a re-read), so the assertion runs the timers
   * rather than awaiting the mutation alone. Writers without the timer are
   * unaffected by advancing it.
   */
  async function runAndFlush(mutate: () => void): Promise<void> {
    mutate();
    await waitFor(() => expect(mockFetch).toHaveBeenCalled());
    await act(async () => {
      jest.advanceTimersByTime(200);
    });
  }

  function respondOnce(body: unknown) {
    mockFetch.mockResolvedValueOnce(mockApiResponse(body));
  }

  /** Every mutation that can change what the dashboard would answer. */
  const WRITERS: ReadonlyArray<
    readonly [
      string,
      () => { mutate: (...args: never[]) => void },
      unknown,
      unknown,
    ]
  > = [
    [
      'useCreateJournal',
      useCreateJournal,
      journalPayload(),
      {
        title: 'New Journal',
        content: 'Content',
        event_date_range: { start: '2024-01-01', end: '2024-01-01' },
      },
    ],
    [
      'useUpdateJournal',
      () => useUpdateJournal('1'),
      journalPayload(),
      { title: 'Edited' },
    ],
    ['useDeleteJournal', useDeleteJournal, {}, '1'],
    [
      'useMergeJournal',
      useMergeJournal,
      journalPayload(),
      {
        targetId: '1',
        sourceId: '2',
      },
    ],
    [
      'useUpdateJournalField',
      () => useUpdateJournalField('1'),
      journalPayload(),
      {
        fieldName: 'title',
        value: 'Edited',
      },
    ],
    [
      'useAddJournalType',
      () => useAddJournalType('1'),
      journalPayload(),
      {
        journalType: JournalType.EVENT,
      },
    ],
    [
      'useRemoveJournalType',
      () => useRemoveJournalType('1'),
      journalPayload(),
      {
        journalType: JournalType.EVENT,
      },
    ],
    [
      'useUpdateTypeData',
      () => useUpdateTypeData('1'),
      journalPayload(),
      {
        journalType: JournalType.FITNESS,
        typeData: { mood_value: 7 },
      },
    ],
    [
      'useAddContactRelationship',
      () => useAddContactRelationship('1'),
      journalPayload(),
      {
        contactId: '2',
        relationshipType: 'participant',
      },
    ],
    [
      'useRemoveContactRelationship',
      () => useRemoveContactRelationship('1'),
      {},
      { contactId: '2' },
    ],
    [
      'useAddJournalTag',
      () => useAddJournalTag('1'),
      journalPayload(),
      {
        tagId: '3',
      },
    ],
    ['useRemoveJournalTag', () => useRemoveJournalTag('1'), {}, { tagId: '3' }],
  ];

  it.each(WRITERS)(
    're-reads the dashboard after %s',
    async (_name, useWriter, response, variables) => {
      const invalidateQueries = jest.spyOn(queryClient, 'invalidateQueries');
      respondOnce(response);

      const { result } = renderHook(() => useWriter(), {
        wrapper: createWrapper,
      });

      await runAndFlush(() =>
        (result.current.mutate as (input: unknown) => void)(variables)
      );

      expect(invalidateQueries).toHaveBeenCalledWith(
        expect.objectContaining({ queryKey: homeDashboardKeys.all })
      );
    }
  );

  it('leaves the dashboard alone when the write fails', async () => {
    const invalidateQueries = jest.spyOn(queryClient, 'invalidateQueries');
    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 422,
      json: async () => ({ errors: [{ detail: 'Nope' }] }),
    } as Response);

    const { result } = renderHook(() => useUpdateJournal('1'), {
      wrapper: createWrapper,
    });

    await runAndFlush(() => result.current.mutate({ title: 'Edited' }));

    expect(invalidateQueries).not.toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: homeDashboardKeys.all })
    );
  });

  it('still writes the regenerated summary into the journals cache', async () => {
    // Pins that widening the filter list did not disturb the mutation that
    // started it: 4d's regeneration still updates the journals-side cache.
    respondOnce({
      data: {
        type: 'journal-daily-summaries',
        id: '2026-07-29',
        attributes: { summary_date: '2026-07-29', status: 'generated' },
      },
    });

    const { result } = renderHook(() => useRegenerateDailySummary(), {
      wrapper: createWrapper,
    });

    await act(async () => {
      await result.current.mutateAsync('2026-07-29');
    });

    expect(
      queryClient.getQueryData([
        ...journalKeys.all,
        'daily-summary',
        '2026-07-29',
      ])
    ).toBeDefined();
  });
});
