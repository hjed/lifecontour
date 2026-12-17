import {
  groupDashboardEntries,
  surfacedListOf,
  type DashboardTaskEntry,
} from '@/lib/dashboard-task-entries';
import {
  dashboardTaskFixture,
  surfacedTaskFixture,
} from '@/test-utils/home-dashboard';

const PACKING = { id: 7, name: 'Packing', icon: null, archived: false };
const PREP = { id: 8, name: 'Meeting prep', icon: null, archived: false };
const TRIP = { id: 40, title: 'Hut trip', date: '2026-08-03' };

function shape(entries: readonly DashboardTaskEntry[]) {
  return entries.map(entry =>
    entry.kind === 'task'
      ? entry.task.task_id
      : entry.tasks.map(task => task.task_id)
  );
}

describe('groupDashboardEntries', () => {
  it('passes plain tasks through in the order the server sent them', () => {
    const tasks = [
      dashboardTaskFixture({ task_id: 3 }),
      dashboardTaskFixture({ task_id: 1 }),
    ];

    expect(shape(groupDashboardEntries(tasks))).toEqual([3, 1]);
  });

  it('treats a task the server sent no surfacing marker for as its own row', () => {
    const tasks = [dashboardTaskFixture({ task_id: 1, task_list: PACKING })];

    expect(shape(groupDashboardEntries(tasks))).toEqual([1]);
  });

  it('keeps a task whose surfacing journal is null on its own row, even beside its list', () => {
    const tasks = [
      dashboardTaskFixture({
        task_id: 1,
        task_list: PACKING,
        surfacing_journal: null,
      }),
      surfacedTaskFixture({ task_id: 2, list: PACKING, journal: TRIP }),
    ];

    expect(shape(groupDashboardEntries(tasks))).toEqual([1, [2]]);
  });

  it('draws a list’s surfaced tasks as one entry, where its first task was, in their order', () => {
    const tasks = [
      dashboardTaskFixture({ task_id: 1 }),
      surfacedTaskFixture({ task_id: 9, list: PACKING, journal: TRIP }),
      surfacedTaskFixture({ task_id: 4, list: PACKING, journal: TRIP }),
      dashboardTaskFixture({ task_id: 5, days_away: 3 }),
    ];

    expect(shape(groupDashboardEntries(tasks))).toEqual([1, [9, 4], 5]);
  });

  it('gives two lists on one journal a row each', () => {
    const tasks = [
      surfacedTaskFixture({ task_id: 1, list: PACKING, journal: TRIP }),
      surfacedTaskFixture({ task_id: 2, list: PREP, journal: TRIP }),
      surfacedTaskFixture({ task_id: 3, list: PREP, journal: TRIP }),
    ];

    expect(shape(groupDashboardEntries(tasks))).toEqual([[1], [2, 3]]);
  });
});

describe('surfacedListOf', () => {
  it('reads the list, its journal and its day off the first task', () => {
    const [entry] = groupDashboardEntries([
      surfacedTaskFixture({
        task_id: 1,
        list: PACKING,
        journal: TRIP,
        days_away: 3,
      }),
      surfacedTaskFixture({
        task_id: 2,
        list: PACKING,
        journal: TRIP,
        days_away: 3,
      }),
    ]);
    if (entry?.kind !== 'surfaced-list') throw new Error('not grouped');

    expect(surfacedListOf(entry)).toEqual({
      list: PACKING,
      journal: TRIP,
      daysAway: 3,
      openCount: 2,
    });
  });
});
