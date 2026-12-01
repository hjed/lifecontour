import { createMockTaskJournalRef } from '@/components/journals/test-helpers';
import type { ListTaskDue } from '@/lib/list-task-due';
import {
  detailsFormValues,
  dueJournalOption,
  taskDetailsChanges,
  type TaskDetailsValues,
} from '@/lib/task-details';
import { createMockListTaskRead, createMockTaskRead } from '@/test-utils/tasks';

const HUT_TRIP = createMockTaskJournalRef({
  id: 5,
  title: 'Hut trip',
  date: '2030-03-02',
});

const HUT_TRIP_OPTION = {
  id: '5',
  title: 'Hut trip',
  date: '2030-03-02',
  startsAt: '2030-03-02',
  cancelled: false,
};

const CLUB_NIGHT_OPTION = {
  id: '9',
  title: 'Club night',
  date: '2030-04-10',
  startsAt: '2030-04-10T08:00:00Z',
  cancelled: false,
};

function values(overrides: Partial<TaskDetailsValues> = {}): TaskDetailsValues {
  return { due: { kind: 'none' }, flagged: false, icon: null, ...overrides };
}

const ON_A_DAY: ListTaskDue = { kind: 'date', day: '2030-02-14' };
const IN_HUT_TRIP: ListTaskDue = { kind: 'journal', journal: HUT_TRIP_OPTION };

describe('dueJournalOption', () => {
  it('offers a task’s journal as the picker’s option, ordered by its day', () => {
    expect(dueJournalOption(HUT_TRIP)).toEqual(HUT_TRIP_OPTION);
  });

  it('keeps a cancelled journal marked', () => {
    expect(dueJournalOption({ ...HUT_TRIP, cancelled: true }).cancelled).toBe(
      true
    );
  });
});

describe('detailsFormValues', () => {
  it('opens an undated task with no date', () => {
    expect(detailsFormValues(createMockListTaskRead().attributes)).toEqual(
      values()
    );
  });

  it('opens a dated task on its day, with its flag and icon', () => {
    const task = createMockListTaskRead({
      due_date: '2030-02-14',
      flagged: true,
      icon: 'tent',
    });

    expect(detailsFormValues(task.attributes)).toEqual(
      values({ due: ON_A_DAY, flagged: true, icon: 'tent' })
    );
  });

  it('opens a task due in a journal on that journal', () => {
    const task = createMockListTaskRead({
      due_journal_id: 5,
      due_journal: HUT_TRIP,
    });

    expect(detailsFormValues(task.attributes).due).toEqual(IN_HUT_TRIP);
  });

  it('opens a journal-only task with no date, as it has no due to edit here', () => {
    const task = createMockTaskRead({
      due_journal_id: 5,
      due_journal: HUT_TRIP,
    });

    expect(detailsFormValues(task.attributes).due).toEqual({ kind: 'none' });
  });
});

describe('taskDetailsChanges', () => {
  it('names nothing when nothing changed', () => {
    const opened = values({ due: ON_A_DAY, flagged: true, icon: 'tent' });

    expect(taskDetailsChanges(opened, { ...opened }, true)).toBeNull();
  });

  it('names the flag alone', () => {
    expect(
      taskDetailsChanges(values(), values({ flagged: true }), true)
    ).toEqual({ flagged: true });
  });

  it('names an icon set, and an icon cleared as null', () => {
    expect(
      taskDetailsChanges(values(), values({ icon: 'tent' }), true)
    ).toEqual({ icon: 'tent' });
    expect(
      taskDetailsChanges(values({ icon: 'tent' }), values(), true)
    ).toEqual({ icon: null });
  });

  it('names a day set on an undated task', () => {
    expect(
      taskDetailsChanges(values(), values({ due: ON_A_DAY }), true)
    ).toEqual({ due_date: '2030-02-14' });
  });

  it('names a day moved to another day', () => {
    expect(
      taskDetailsChanges(
        values({ due: ON_A_DAY }),
        values({ due: { kind: 'date', day: '2030-02-20' } }),
        true
      )
    ).toEqual({ due_date: '2030-02-20' });
  });

  it('clears a day with a null date', () => {
    expect(
      taskDetailsChanges(values({ due: ON_A_DAY }), values(), true)
    ).toEqual({ due_date: null });
  });

  it('clears a journal with a null journal', () => {
    expect(
      taskDetailsChanges(values({ due: IN_HUT_TRIP }), values(), true)
    ).toEqual({ due_journal_id: null });
  });

  it('names only the journal when a day becomes a journal', () => {
    expect(
      taskDetailsChanges(
        values({ due: ON_A_DAY }),
        values({ due: { kind: 'journal', journal: CLUB_NIGHT_OPTION } }),
        true
      )
    ).toEqual({ due_journal_id: 9 });
  });

  it('names only the day when a journal becomes a day', () => {
    expect(
      taskDetailsChanges(
        values({ due: IN_HUT_TRIP }),
        values({ due: ON_A_DAY }),
        true
      )
    ).toEqual({ due_date: '2030-02-14' });
  });

  it('names nothing for the journal the task is already due in', () => {
    expect(
      taskDetailsChanges(
        values({ due: IN_HUT_TRIP }),
        values({ due: { kind: 'journal', journal: { ...HUT_TRIP_OPTION } } }),
        true
      )
    ).toBeNull();
  });

  it('names every change in one set', () => {
    expect(
      taskDetailsChanges(
        values(),
        values({ due: ON_A_DAY, flagged: true, icon: 'tent' }),
        true
      )
    ).toEqual({ due_date: '2030-02-14', flagged: true, icon: 'tent' });
  });

  it('never names a due on a journal-only task', () => {
    expect(
      taskDetailsChanges(
        values(),
        values({ due: ON_A_DAY, flagged: true }),
        false
      )
    ).toEqual({ flagged: true });
    expect(
      taskDetailsChanges(values(), values({ due: ON_A_DAY }), false)
    ).toBeNull();
  });
});
