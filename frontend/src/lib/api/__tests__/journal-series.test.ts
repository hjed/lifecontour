/**
 * @jest-environment jsdom
 */

import { renderHook, waitFor } from '@testing-library/react';
import { createQueryTestHarness, mockApiResponse } from '@/test-utils';
import { useJournalSeries } from '../journals';

const mockFetch = jest.fn();
globalThis.fetch = mockFetch;

describe('useJournalSeries', () => {
  it('reads whether each series is active', async () => {
    mockFetch.mockResolvedValue(
      mockApiResponse({
        data: [
          {
            id: 's1',
            type: 'journal-series',
            attributes: {
              name: 'Physio',
              description: null,
              auto_created: false,
              is_active: true,
            },
          },
        ],
      })
    );

    const { result } = renderHook(() => useJournalSeries(), {
      wrapper: createQueryTestHarness().wrapper,
    });

    await waitFor(() =>
      expect(result.current.data).toEqual({
        data: [
          {
            id: 's1',
            name: 'Physio',
            description: null,
            auto_created: false,
            is_active: true,
          },
        ],
      })
    );
  });
});
