import { parseTaskListId, taskListIdFromPath } from '@/lib/task-list-id';

describe('parseTaskListId', () => {
  it('accepts a positive whole number', () => {
    expect(parseTaskListId('12')).toBe('12');
  });

  it('accepts the largest id the backend can hold', () => {
    expect(parseTaskListId('2147483647')).toBe('2147483647');
  });

  it.each(['abc', '0', '-1', '1.5', '012', '2147483648'])('refuses %s', raw => {
    expect(parseTaskListId(raw)).toBeNull();
  });
});

describe('taskListIdFromPath', () => {
  it('reads the list from its page', () => {
    expect(taskListIdFromPath('/tasks/12')).toBe('12');
  });

  it.each([
    '/tasks',
    '/tasks/archived',
    '/tasks/12/history',
    '/tasks/0',
    '/journals/12',
    null,
  ])('finds no list at %s', pathname => {
    expect(taskListIdFromPath(pathname)).toBeNull();
  });
});
