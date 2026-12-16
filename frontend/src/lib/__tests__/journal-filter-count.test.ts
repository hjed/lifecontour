import { countActiveJournalFilters } from '../journal-filter-count';
import { JournalType } from '@/types/journals';

describe('countActiveJournalFilters', () => {
  it('counts nothing when nothing narrows the list', () => {
    expect(countActiveJournalFilters('', {})).toBe(0);
  });

  it('counts each chosen type and tag, including a tag from the URL', () => {
    expect(
      countActiveJournalFilters('', {
        types: [JournalType.NOTE, JournalType.EVENT],
        tag_ids: ['url-tag', 'panel-tag'],
      })
    ).toBe(4);
  });

  it('counts a contact, a date range and a calendar once each', () => {
    expect(
      countActiveJournalFilters('', {
        contact_id: 'c1',
        date_from: '2026-12-01',
        date_to: '2026-12-31',
        calendar_id: 'cal',
      })
    ).toBe(3);
  });

  it('counts any search the page would run, spaces included', () => {
    expect(countActiveJournalFilters(' ', {})).toBe(1);
  });

  it('counts only the search and its types while searching', () => {
    expect(
      countActiveJournalFilters('hike', {
        types: [JournalType.NOTE],
        tag_ids: ['t1'],
        contact_id: 'c1',
        calendar_id: 'cal',
      })
    ).toBe(2);
  });
});
