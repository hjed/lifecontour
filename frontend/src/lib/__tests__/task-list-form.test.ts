import {
  MAX_TASK_LIST_NAME_LENGTH,
  listChanges,
  taskListFormSchema,
  type TaskListFormValues,
} from '@/lib/task-list-form';

function nameErrors(name: string): string[] {
  const result = taskListFormSchema.safeParse({ name, icon: null });
  return result.success ? [] : result.error.issues.map(issue => issue.message);
}

describe('taskListFormSchema', () => {
  it('trims the name', () => {
    expect(
      taskListFormSchema.parse({ name: '  Groceries  ', icon: 'tent' })
    ).toEqual({ name: 'Groceries', icon: 'tent' });
  });

  it.each(['', '   ', '\t\n'])('refuses the blank name %j', name => {
    expect(nameErrors(name)).toEqual(['Name is required']);
  });

  it('counts the limit in characters, as the backend does, not UTF-16 units', () => {
    const atLimit = '🏕'.repeat(MAX_TASK_LIST_NAME_LENGTH);
    expect(atLimit).toHaveLength(MAX_TASK_LIST_NAME_LENGTH * 2);

    expect(nameErrors(atLimit)).toEqual([]);
    expect(nameErrors(`${atLimit}a`)).toEqual([
      `Must be no more than ${MAX_TASK_LIST_NAME_LENGTH} characters`,
    ]);
  });

  it('measures the name after trimming', () => {
    expect(nameErrors(` ${'a'.repeat(MAX_TASK_LIST_NAME_LENGTH)} `)).toEqual(
      []
    );
  });

  it('refuses an icon outside the fixed set', () => {
    expect(
      taskListFormSchema.safeParse({ name: 'Groceries', icon: 'flag' }).success
    ).toBe(false);
  });
});

describe('listChanges', () => {
  const before = { name: 'Groceries', icon: 'list' } as const;
  const submit = (values: Partial<TaskListFormValues>) =>
    listChanges('7', before, { ...before, ...values });

  it('is null when nothing moved', () => {
    expect(submit({})).toBeNull();
  });

  it('treats a stored name that differs only in spaces as unchanged', () => {
    expect(
      listChanges(
        '7',
        { name: ' Groceries ', icon: null },
        {
          name: 'Groceries',
          icon: null,
        }
      )
    ).toBeNull();
  });

  it.each<[string, Partial<TaskListFormValues>, object]>([
    ['a rename', { name: 'Shopping' }, { listId: '7', name: 'Shopping' }],
    ['a new icon', { icon: 'tent' }, { listId: '7', icon: 'tent' }],
    ['a cleared icon', { icon: null }, { listId: '7', icon: null }],
    [
      'both at once',
      { name: 'Camping', icon: 'tent' },
      { listId: '7', name: 'Camping', icon: 'tent' },
    ],
  ])('sends only what moved for %s', (_case, values, expected) => {
    expect(submit(values)).toEqual(expected);
  });

  it('sets an icon on a list that had none', () => {
    expect(
      listChanges(
        '7',
        { name: 'Groceries', icon: null },
        { name: 'Groceries', icon: 'star' }
      )
    ).toEqual({ listId: '7', icon: 'star' });
  });
});
