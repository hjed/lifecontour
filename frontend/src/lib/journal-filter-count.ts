import type { JournalFilters } from '@/types/journals';

/**
 * How many things narrow the journals list, for the phone Filters chip.
 *
 * Without a search: each type and tag (the URL tag included), and a contact,
 * a date range and a calendar once each. A search answers only the types
 * filter (`useSearchJournals`), so while searching the chip counts the search
 * and its types.
 */
export function countActiveJournalFilters(
  searchQuery: string,
  filters: JournalFilters
): number {
  const types = filters.types?.length ?? 0;
  if (searchQuery.length > 0) return 1 + types;
  return [
    types,
    filters.tag_ids?.length ?? 0,
    filters.contact_id ? 1 : 0,
    filters.date_from || filters.date_to ? 1 : 0,
    filters.calendar_id ? 1 : 0,
  ].reduce((total, count) => total + count, 0);
}
