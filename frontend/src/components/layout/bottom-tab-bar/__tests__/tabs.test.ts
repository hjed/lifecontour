import { BOTTOM_TABS, activeTabId } from '../tabs';

describe('BOTTOM_TABS', () => {
  it('lists Home, Journals, Tasks, Contacts and More, in that order', () => {
    expect(BOTTOM_TABS.map(tab => tab.label)).toEqual([
      'Home',
      'Journals',
      'Tasks',
      'Contacts',
      'More',
    ]);
  });

  it('links each tab to its page: a section root, or the More page', () => {
    expect(BOTTOM_TABS.map(tab => [tab.id, tab.href])).toEqual([
      ['home', '/'],
      ['journals', '/journals'],
      ['tasks', '/tasks'],
      ['contacts', '/contacts'],
      ['more', '/more'],
    ]);
  });
});

describe('activeTabId', () => {
  it.each([
    ['/', 'home'],
    ['/journals', 'journals'],
    ['/journals/', 'journals'],
    ['/journals/abc', 'journals'],
    ['/journals/outdoor-logbook', 'journals'],
    ['/tasks', 'tasks'],
    ['/tasks/abc', 'tasks'],
    ['/contacts', 'contacts'],
    ['/contacts/favourites', 'contacts'],
    ['/more', 'more'],
    ['/settings', 'more'],
    ['/settings/appearance', 'more'],
    ['/integrations', 'more'],
    ['/integrations/google', 'more'],
  ])('marks %s as %s', (pathname, expected) => {
    expect(activeTabId(pathname)).toBe(expected);
  });

  it.each(['/journalsx', '/taskslist', '/moreover', '/settingsx', '/search'])(
    'marks no tab on %s',
    pathname => {
      expect(activeTabId(pathname)).toBeNull();
    }
  );
});
