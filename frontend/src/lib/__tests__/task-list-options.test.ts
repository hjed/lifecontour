import { createMockTaskJournalRef } from '@/components/journals/test-helpers';
import { createMockTaskList } from '@/test-utils/tasks';

import { taskListOptions } from '../task-list-options';

const onJournal = (id: string, name: string, title: string, date: string) =>
  createMockTaskList({
    id,
    name,
    associated_journal: createMockTaskJournalRef({ title, date }),
  });

const SATURDAY = onJournal('1', 'Weekly prep', 'Team sync', '2027-01-09');

describe('taskListOptions', () => {
  it('names a list alone when no other shares its name', () => {
    expect(
      taskListOptions([
        SATURDAY,
        createMockTaskList({ id: '2', name: 'Errands' }),
      ])
    ).toEqual([
      { id: '1', name: 'Weekly prep' },
      { id: '2', name: 'Errands' },
    ]);
  });

  it('adds the journal to each list that shares a name', () => {
    expect(
      taskListOptions([
        SATURDAY,
        onJournal('2', 'Weekly prep', 'Team sync', '2027-01-16'),
      ]).map(option => option.name)
    ).toEqual([
      'Weekly prep — Team sync · Sat 9 Jan',
      'Weekly prep — Team sync · Sat 16 Jan',
    ]);
  });

  it('leaves a list that shares a name but has no journal as it is', () => {
    expect(
      taskListOptions([
        createMockTaskList({ id: '2', name: 'Weekly prep' }),
        SATURDAY,
      ]).map(option => option.name)
    ).toEqual(['Weekly prep', 'Weekly prep — Team sync · Sat 9 Jan']);
  });

  describe("with the task's own list", () => {
    const own = { id: 5, name: 'Weekly prep', icon: null, archived: false };

    it('adds it last when it is not listed, marked when it shares a name', () => {
      expect(taskListOptions([SATURDAY], own)).toEqual([
        { id: '1', name: 'Weekly prep — Team sync · Sat 9 Jan' },
        { id: '5', name: 'Weekly prep — current list' },
      ]);
    });

    it('adds it by name alone when it shares none', () => {
      expect(taskListOptions([], own)).toEqual([
        { id: '5', name: 'Weekly prep' },
      ]);
    });

    it('does not add it twice', () => {
      expect(taskListOptions([SATURDAY], { ...own, id: 1 })).toEqual([
        { id: '1', name: 'Weekly prep' },
      ]);
    });
  });
});
