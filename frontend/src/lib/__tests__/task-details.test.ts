import { createMockTaskJournalRef } from '@/components/journals/test-helpers';
import type { ListTaskDue } from '@/lib/list-task-due';
import {
  canLeaveList,
  detailsAfterContactWrite,
  detailsAfterPatch,
  detailsFormValues,
  dueJournalOption,
  removalLeavesLapsed,
  taskContactChanges,
  taskDetailsChanges,
  taskListRelocation,
  type TaskDetailsValues,
  type TaskPlacement,
} from '@/lib/task-details';
import { createMockListTaskRead, createMockTaskRead } from '@/test-utils/tasks';
import { TaskStatus } from '@/types/tasks';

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

const ON_PACKING: TaskPlacement = { kind: 'existing', listId: '7' };
const ON_GROCERIES: TaskPlacement = { kind: 'existing', listId: '8' };
const NO_LIST: TaskPlacement = { kind: 'none' };

function values(overrides: Partial<TaskDetailsValues> = {}): TaskDetailsValues {
  return {
    list: ON_PACKING,
    due: { kind: 'none' },
    flagged: false,
    icon: null,
    contacts: [],
    ...overrides,
  };
}

const ANA = { id: '3', name: 'Ana Ruiz' };
const BEN = { id: '4', name: 'Ben Ito' };
const CAL = { id: '5', name: 'Cal Moss' };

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

    expect(detailsFormValues(task.attributes)).toEqual(
      values({ list: NO_LIST })
    );
  });

  it('opens a list task on its list', () => {
    const task = createMockListTaskRead({ task_list_id: 8 });

    expect(detailsFormValues(task.attributes).list).toEqual(ON_GROCERIES);
  });

  it('opens on the task’s contacts, by the names they read as', () => {
    const task = createMockListTaskRead({
      contacts: [
        { id: 3, display_name: 'Ana Ruiz' },
        { id: 4, display_name: 'Ben Ito', photo_url: null },
      ],
    });

    expect(detailsFormValues(task.attributes).contacts).toEqual([ANA, BEN]);
  });
});

describe('taskDetailsChanges', () => {
  it('names nothing when nothing changed', () => {
    const opened = values({ due: ON_A_DAY, flagged: true, icon: 'tent' });

    expect(taskDetailsChanges(opened, { ...opened })).toBeNull();
  });

  it('names the flag alone', () => {
    expect(taskDetailsChanges(values(), values({ flagged: true }))).toEqual({
      flagged: true,
    });
  });

  it('names an icon set, and an icon cleared as null', () => {
    expect(taskDetailsChanges(values(), values({ icon: 'tent' }))).toEqual({
      icon: 'tent',
    });
    expect(taskDetailsChanges(values({ icon: 'tent' }), values())).toEqual({
      icon: null,
    });
  });

  it('names a day set on an undated task', () => {
    expect(taskDetailsChanges(values(), values({ due: ON_A_DAY }))).toEqual({
      due_date: '2030-02-14',
    });
  });

  it('names a day moved to another day', () => {
    expect(
      taskDetailsChanges(
        values({ due: ON_A_DAY }),
        values({ due: { kind: 'date', day: '2030-02-20' } })
      )
    ).toEqual({ due_date: '2030-02-20' });
  });

  it('clears a day with a null date', () => {
    expect(taskDetailsChanges(values({ due: ON_A_DAY }), values())).toEqual({
      due_date: null,
    });
  });

  it('clears a journal with a null journal', () => {
    expect(taskDetailsChanges(values({ due: IN_HUT_TRIP }), values())).toEqual({
      due_journal_id: null,
    });
  });

  it('names only the journal when a day becomes a journal', () => {
    expect(
      taskDetailsChanges(
        values({ due: ON_A_DAY }),
        values({ due: { kind: 'journal', journal: CLUB_NIGHT_OPTION } })
      )
    ).toEqual({ due_journal_id: 9 });
  });

  it('names only the day when a journal becomes a day', () => {
    expect(
      taskDetailsChanges(
        values({ due: IN_HUT_TRIP }),
        values({ due: ON_A_DAY })
      )
    ).toEqual({ due_date: '2030-02-14' });
  });

  it('names nothing for the journal the task is already due in', () => {
    expect(
      taskDetailsChanges(
        values({ due: IN_HUT_TRIP }),
        values({ due: { kind: 'journal', journal: { ...HUT_TRIP_OPTION } } })
      )
    ).toBeNull();
  });

  it('names every change in one set', () => {
    expect(
      taskDetailsChanges(
        values(),
        values({ due: ON_A_DAY, flagged: true, icon: 'tent' })
      )
    ).toEqual({ due_date: '2030-02-14', flagged: true, icon: 'tent' });
  });

  it('never names a due on a journal-only task', () => {
    const opened = values({ list: NO_LIST });

    expect(
      taskDetailsChanges(opened, { ...opened, due: ON_A_DAY, flagged: true })
    ).toEqual({ flagged: true });
    expect(taskDetailsChanges(opened, { ...opened, due: ON_A_DAY })).toBeNull();
  });

  it('never names a due for a journal-only task going onto a list', () => {
    expect(
      taskDetailsChanges(
        values({ list: NO_LIST }),
        values({ list: ON_PACKING, due: ON_A_DAY })
      )
    ).toBeNull();
  });

  it.each<[string, ListTaskDue, ListTaskDue]>([
    ['a day set', { kind: 'none' }, ON_A_DAY],
    ['a journal set', ON_A_DAY, IN_HUT_TRIP],
    ['a due cleared', IN_HUT_TRIP, { kind: 'none' }],
  ])('drops %s when the task leaves its list', (_case, openedDue, due) => {
    expect(
      taskDetailsChanges(
        values({ due: openedDue }),
        values({ list: NO_LIST, due, icon: 'tent' })
      )
    ).toEqual({ icon: 'tent' });
  });

  it('keeps the due when the task moves to another list', () => {
    expect(
      taskDetailsChanges(
        values(),
        values({ list: ON_GROCERIES, due: ON_A_DAY, flagged: true })
      )
    ).toEqual({ due_date: '2030-02-14', flagged: true });
  });
});

describe('taskContactChanges', () => {
  it.each([
    ['nothing changed', [ANA, BEN], [ANA, BEN]],
    ['the same contacts in another order', [ANA, BEN], [BEN, ANA]],
    ['no contacts either side', [], []],
  ])('names nothing for %s', (_, opened, chosen) => {
    expect(
      taskContactChanges(
        values({ contacts: opened }),
        values({ contacts: chosen })
      )
    ).toBeNull();
  });

  it('links a contact added since the panel opened', () => {
    expect(
      taskContactChanges(
        values({ contacts: [ANA] }),
        values({ contacts: [ANA, BEN] })
      )
    ).toEqual({ link: [BEN], unlink: [] });
  });

  it('unlinks a contact removed since the panel opened', () => {
    expect(
      taskContactChanges(
        values({ contacts: [ANA, BEN] }),
        values({ contacts: [BEN] })
      )
    ).toEqual({ link: [], unlink: [ANA] });
  });

  it('does both at once', () => {
    expect(
      taskContactChanges(
        values({ contacts: [ANA, BEN] }),
        values({ contacts: [BEN, CAL] })
      )
    ).toEqual({ link: [CAL], unlink: [ANA] });
  });

  it('unlinks every contact when all are removed', () => {
    expect(
      taskContactChanges(
        values({ contacts: [ANA, BEN] }),
        values({ contacts: [] })
      )
    ).toEqual({ link: [], unlink: [ANA, BEN] });
  });

  it('never puts contacts in the PATCH', () => {
    expect(
      taskDetailsChanges(values(), values({ contacts: [ANA] }))
    ).toBeNull();
  });
});

describe('detailsAfterContactWrite', () => {
  it('counts a landed link as saved, so a retry sends only what is left', () => {
    const opened = values({ contacts: [ANA] });
    const chosen = values({ contacts: [BEN, CAL] });

    const afterLink = detailsAfterContactWrite(opened, {
      kind: 'link',
      contact: BEN,
    });

    expect(afterLink.contacts).toEqual([ANA, BEN]);
    expect(taskContactChanges(afterLink, chosen)).toEqual({
      link: [CAL],
      unlink: [ANA],
    });
  });

  it('counts a landed unlink as saved', () => {
    const afterUnlink = detailsAfterContactWrite(
      values({ contacts: [ANA, BEN] }),
      { kind: 'unlink', contact: ANA }
    );

    expect(afterUnlink.contacts).toEqual([BEN]);
  });

  it('changes nothing but the contacts', () => {
    const opened = values({ due: ON_A_DAY, flagged: true, icon: 'tent' });

    expect(
      detailsAfterContactWrite(opened, { kind: 'link', contact: ANA })
    ).toEqual({ ...opened, contacts: [ANA] });
  });
});

describe('detailsAfterPatch', () => {
  it('keeps the opened contacts: the PATCH never carries them', () => {
    expect(
      detailsAfterPatch(
        values({ contacts: [ANA] }),
        values({ contacts: [BEN], flagged: true })
      )
    ).toEqual(values({ contacts: [ANA], flagged: true }));
  });

  it('takes the saved edits but keeps the list the task is still on', () => {
    expect(
      detailsAfterPatch(
        values(),
        values({ list: ON_GROCERIES, due: ON_A_DAY, flagged: true })
      )
    ).toEqual(values({ due: ON_A_DAY, flagged: true }));
  });

  it.each<[string, TaskPlacement, TaskPlacement]>([
    ['joining a list', NO_LIST, ON_GROCERIES],
    ['leaving its list', ON_PACKING, NO_LIST],
  ])(
    'keeps the opened due for a task %s, whose PATCH never sends it',
    (_, from, to) => {
      expect(
        detailsAfterPatch(
          values({ list: from }),
          values({ list: to, due: ON_A_DAY, flagged: true })
        )
      ).toEqual(values({ list: from, flagged: true }));
    }
  );

  it('names nothing again once the saved edits are its baseline', () => {
    const saved = values({ list: ON_GROCERIES, flagged: true });
    expect(taskDetailsChanges(detailsAfterPatch(values(), saved), saved)).toBe(
      null
    );
  });
});

describe('taskListRelocation', () => {
  it.each<[string, TaskPlacement]>([
    ['on its list', ON_PACKING],
    ['on no list', NO_LIST],
  ])('asks for nothing for a task left %s', (_case, list) => {
    expect(
      taskListRelocation(values({ list }), values({ list: { ...list } }))
    ).toBeNull();
  });

  it('moves a task to another list', () => {
    expect(
      taskListRelocation(values(), values({ list: ON_GROCERIES }))
    ).toEqual({ kind: 'move', taskListId: '8' });
  });

  it('puts a journal-only task on a list', () => {
    expect(
      taskListRelocation(
        values({ list: NO_LIST }),
        values({ list: ON_PACKING })
      )
    ).toEqual({ kind: 'move', taskListId: '7' });
  });

  it('removes a task from its list', () => {
    expect(taskListRelocation(values(), values({ list: NO_LIST }))).toEqual({
      kind: 'remove',
    });
  });
});

const CREATED_IN = createMockTaskJournalRef({ id: 3, title: 'Planning' });

describe('canLeaveList', () => {
  it('lets a list task holding both journals leave', () => {
    const task = createMockListTaskRead({
      creating_journal_id: 3,
      creating_journal: CREATED_IN,
      due_journal_id: 5,
      due_journal: HUT_TRIP,
    });

    expect(canLeaveList(task.attributes)).toBe(true);
  });

  it.each([
    [
      'only a creating journal',
      createMockListTaskRead({
        creating_journal_id: 3,
        creating_journal: CREATED_IN,
      }),
    ],
    [
      'only a due journal',
      createMockListTaskRead({ due_journal_id: 5, due_journal: HUT_TRIP }),
    ],
    [
      'a date and no journals',
      createMockListTaskRead({ due_date: '2030-02-14' }),
    ],
    [
      'no list',
      createMockTaskRead({
        creating_journal_id: 3,
        creating_journal: CREATED_IN,
        due_journal_id: 5,
        due_journal: HUT_TRIP,
      }),
    ],
  ])('keeps a task with %s', (_case, task) => {
    expect(canLeaveList(task.attributes)).toBe(false);
  });
});

describe('removalLeavesLapsed', () => {
  const removable = (overrides: Parameters<typeof createMockListTaskRead>[0]) =>
    createMockListTaskRead({
      creating_journal_id: 3,
      creating_journal: CREATED_IN,
      due_journal_id: 5,
      due_journal: HUT_TRIP,
      ...overrides,
    }).attributes;

  it('warns for an open task whose due journal has ended', () => {
    expect(
      removalLeavesLapsed(removable({ overdue: true }), TaskStatus.NOT_DONE)
    ).toBe(true);
  });

  it('warns for an open task whose due journal is cancelled', () => {
    expect(
      removalLeavesLapsed(
        removable({ due_journal: { ...HUT_TRIP, cancelled: true } }),
        TaskStatus.NOT_DONE
      )
    ).toBe(true);
  });

  it('does not warn for a due journal still ahead', () => {
    expect(removalLeavesLapsed(removable({}), TaskStatus.NOT_DONE)).toBe(false);
  });

  it('does not warn for a done task', () => {
    expect(
      removalLeavesLapsed(
        removable({ status: TaskStatus.DONE, overdue: false }),
        TaskStatus.DONE
      )
    ).toBe(false);
  });

  it('does not warn for a task being cancelled as it leaves', () => {
    expect(
      removalLeavesLapsed(removable({ overdue: true }), TaskStatus.CANCELLED)
    ).toBe(false);
  });
});
