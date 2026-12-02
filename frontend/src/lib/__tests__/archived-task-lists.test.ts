import {
  archivedListNote,
  archivedListsSummary,
  groupByArchivedMonth,
} from '../archived-task-lists';
import { createMockArchivedTaskList } from '@/test-utils/tasks';

const archivedOn = (id: string, archived_at: string) =>
  createMockArchivedTaskList({ id, archived_at });

describe('groupByArchivedMonth', () => {
  it('has no groups for no lists', () => {
    expect(groupByArchivedMonth([], 'UTC')).toEqual([]);
  });

  it('groups lists by the month they were archived, keeping their order', () => {
    const lists = [
      archivedOn('5', '2026-11-12T09:00:00Z'),
      archivedOn('4', '2026-11-03T09:00:00Z'),
      archivedOn('3', '2026-10-28T09:00:00Z'),
      archivedOn('2', '2026-08-30T09:00:00Z'),
    ];

    const groups = groupByArchivedMonth(lists, 'UTC');

    expect(
      groups.map(group => ({
        key: group.key,
        title: group.title,
        ids: group.lists.map(list => list.id),
      }))
    ).toEqual([
      { key: '2026-11', title: 'November 2026', ids: ['5', '4'] },
      { key: '2026-10', title: 'October 2026', ids: ['3'] },
      { key: '2026-08', title: 'August 2026', ids: ['2'] },
    ]);
  });

  it('keeps the same month of different years apart', () => {
    const groups = groupByArchivedMonth(
      [
        archivedOn('2', '2026-03-10T00:00:00Z'),
        archivedOn('1', '2025-03-10T00:00:00Z'),
      ],
      'UTC'
    );

    expect(groups.map(group => group.title)).toEqual([
      'March 2026',
      'March 2025',
    ]);
  });

  it('files a list under the month it was archived in the user’s timezone', () => {
    const list = archivedOn('1', '2026-10-31T14:00:00Z');

    expect(groupByArchivedMonth([list], 'UTC')[0]?.title).toBe('October 2026');
    expect(groupByArchivedMonth([list], 'Australia/Sydney')[0]?.title).toBe(
      'November 2026'
    );
  });
});

describe('archivedListNote', () => {
  const note = (open_task_count: number) =>
    archivedListNote(
      createMockArchivedTaskList({
        archived_at: '2026-10-02T03:00:00Z',
        open_task_count,
      }),
      'UTC'
    );

  it.each([
    [0, 'Archived 2 Oct · no open tasks'],
    [1, 'Archived 2 Oct · 1 task still open'],
    [2, 'Archived 2 Oct · 2 tasks still open'],
  ])('with %i open says %s', (count, expected) => {
    expect(note(count)).toBe(expected);
  });

  it('dates the archive in the user’s timezone', () => {
    const list = createMockArchivedTaskList({
      archived_at: '2026-10-31T14:00:00Z',
    });

    expect(archivedListNote(list, 'Australia/Sydney')).toBe(
      'Archived 1 Nov · no open tasks'
    );
  });
});

describe('archivedListsSummary', () => {
  it.each([
    [1, false, '1 list, newest first.'],
    [38, false, '38 lists, newest first.'],
    [1, true, '1 list matches.'],
    [3, true, '3 lists match.'],
  ])('counts %i lists (filtered: %s) as %s', (total, filtered, expected) => {
    expect(archivedListsSummary(total, filtered)).toBe(expected);
  });
});
