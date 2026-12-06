/**
 * @jest-environment jsdom
 */

import { renderHook } from '@testing-library/react';
import type { Route } from 'next';
import { usePathname, useSearchParams } from 'next/navigation';
import { useActiveLinkCheck } from '../useActiveLinkCheck';

jest.mock('next/navigation', () => ({
  usePathname: jest.fn(),
  useSearchParams: jest.fn(),
}));

const mockUsePathname = usePathname as jest.MockedFunction<typeof usePathname>;
const mockUseSearchParams = useSearchParams as jest.MockedFunction<
  typeof useSearchParams
>;

function checkOn(pathname: string, search = ''): (href: Route) => boolean {
  mockUsePathname.mockReturnValue(pathname);
  mockUseSearchParams.mockReturnValue(
    new URLSearchParams(search) as ReturnType<typeof useSearchParams>
  );
  return renderHook(() => useActiveLinkCheck()).result.current;
}

describe('useActiveLinkCheck', () => {
  it('marks a tag link active on its own list with the matching tag', () => {
    const isActive = checkOn('/journals', 'tag=abc');

    expect(isActive('/journals?tag=abc' as Route)).toBe(true);
    expect(isActive('/journals?tag=other' as Route)).toBe(false);
  });

  it('treats a trailing slash on the list path as the list', () => {
    const isActive = checkOn('/journals/', 'tag=abc');

    expect(isActive('/journals?tag=abc' as Route)).toBe(true);
  });

  it('does not mark a tag link active on another list', () => {
    const isActive = checkOn('/contacts', 'tag=abc');

    expect(isActive('/journals?tag=abc' as Route)).toBe(false);
  });

  it('does not mark a tag link active on a page inside its section', () => {
    const isActive = checkOn('/journals/abc', 'tag=abc');

    expect(isActive('/journals?tag=abc' as Route)).toBe(false);
  });

  it('marks the plain list link active only without a tag filter', () => {
    expect(checkOn('/journals')('/journals' as Route)).toBe(true);
    expect(checkOn('/journals', 'tag=abc')('/journals' as Route)).toBe(false);
  });

  it('marks other links by their section', () => {
    expect(checkOn('/favourites/1')('/favourites' as Route)).toBe(true);
    expect(checkOn('/tasks/12')('/tasks' as Route)).toBe(false);
  });

  it('marks All lists on the archived lists page, which is reached from it', () => {
    expect(checkOn('/tasks')('/tasks' as Route)).toBe(true);
    expect(checkOn('/tasks/archived')('/tasks' as Route)).toBe(true);
    expect(checkOn('/tasks/archived/')('/tasks' as Route)).toBe(true);
    expect(checkOn('/tasks/12')('/tasks' as Route)).toBe(false);
  });
});
