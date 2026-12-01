import type { Route } from 'next';

import { isInSection } from '../is-in-section';

describe('isInSection', () => {
  it.each([
    ['/', '/', true],
    ['/journals', '/', false],
    ['/tasks', '/tasks', true],
    ['/tasks/12', '/tasks', true],
    ['/tasks/12', '/tasks/12', true],
    ['/tasks/12/history', '/tasks/12', true],
    ['/tasks/12', '/tasks/1', false],
    ['/tasksx', '/tasks', false],
    ['/contacts', '/tasks', false],
  ])('%s is in %s: %s', (pathname, href, expected) => {
    expect(isInSection(pathname, href as Route)).toBe(expected);
  });
});
