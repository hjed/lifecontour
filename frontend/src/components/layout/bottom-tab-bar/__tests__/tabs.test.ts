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

  it('links each section tab to its section root', () => {
    const hrefs = BOTTOM_TABS.flatMap(tab =>
      tab.kind === 'link' ? [[tab.id, tab.href]] : []
    );
    expect(hrefs).toEqual([
      ['home', '/'],
      ['journals', '/journals'],
      ['tasks', '/tasks'],
      ['contacts', '/contacts'],
    ]);
  });

  it('makes More the one tab that is not a link', () => {
    expect(
      BOTTOM_TABS.filter(tab => tab.kind !== 'link').map(tab => tab.id)
    ).toEqual(['more']);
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
  ])('marks %s as %s', (pathname, expected) => {
    expect(activeTabId(pathname)).toBe(expected);
  });

  it.each(['/settings', '/integrations', '/journalsx', '/taskslist'])(
    'marks no section on %s',
    pathname => {
      expect(activeTabId(pathname)).toBeNull();
    }
  );
});
