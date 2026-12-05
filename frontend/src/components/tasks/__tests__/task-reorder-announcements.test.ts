import type { Active, Over } from '@dnd-kit/core';
import { createMockListTaskRead } from '@/test-utils/tasks';
import { TaskStatus } from '@/types/tasks';
import { taskReorderAnnouncements } from '../task-reorder-announcements';

const ROWS = [
  createMockListTaskRead({ id: '1', text: 'Clean the gutters' }),
  createMockListTaskRead({
    id: '2',
    text: 'Book the plumber',
    status: TaskStatus.DONE,
  }),
  createMockListTaskRead({ id: '3', text: 'Buy paint' }),
  createMockListTaskRead({ id: '4', text: 'Fix the fence' }),
];

function at(id: string, index: number): Active & Over {
  return {
    id,
    data: { current: { sortable: { index } } },
    rect: { current: { initial: null, translated: null } },
    disabled: false,
  } as unknown as Active & Over;
}

let said = taskReorderAnnouncements(ROWS);
beforeEach(() => {
  said = taskReorderAnnouncements(ROWS);
});

describe('taskReorderAnnouncements', () => {
  it('names the task and its place when it is picked up, with the keys', () => {
    expect(said.onDragStart({ active: at('3', 2) })).toBe(
      'Grabbed Buy paint, position 3 of 4. Use the up and down arrow keys to move it, Space or Enter to drop it, or Escape to cancel.'
    );
  });

  it('names the place it is over while it moves', () => {
    said.onDragStart({ active: at('3', 2) });

    expect(said.onDragOver({ active: at('3', 2), over: at('1', 0) })).toBe(
      'Buy paint, position 1 of 4.'
    );
  });

  it('says nothing more while it stays over the same place', () => {
    said.onDragStart({ active: at('3', 2) });

    expect(
      said.onDragOver({ active: at('3', 2), over: at('3', 2) })
    ).toBeUndefined();
    said.onDragOver({ active: at('3', 2), over: at('1', 0) });
    expect(
      said.onDragOver({ active: at('3', 2), over: at('1', 0) })
    ).toBeUndefined();
  });

  it('says where a dropped task lands', () => {
    expect(said.onDragEnd({ active: at('3', 2), over: at('1', 0) })).toBe(
      'Dropped Buy paint at position 1 of 4.'
    );
  });

  it('says where a task dropped under a ticked row really lands', () => {
    expect(said.onDragEnd({ active: at('1', 0), over: at('2', 1) })).toBe(
      'Dropped Clean the gutters. It stays at position 1 of 4.'
    );
    expect(said.onDragEnd({ active: at('1', 0), over: at('3', 2) })).toBe(
      'Dropped Clean the gutters at position 3 of 4.'
    );
  });

  it('says a task stays put when its drop passes only ticked rows', () => {
    expect(said.onDragEnd({ active: at('3', 2), over: at('2', 1) })).toBe(
      'Dropped Buy paint. It stays at position 3 of 4.'
    );
  });

  it('says a dropped task outside the list stays where it was', () => {
    expect(said.onDragEnd({ active: at('3', 2), over: null })).toBe(
      'Dropped Buy paint. It stays at position 3 of 4.'
    );
  });

  it('says where a cancelled task is back', () => {
    expect(said.onDragCancel({ active: at('3', 2), over: at('1', 0) })).toBe(
      'Cancelled. Buy paint is back at position 3 of 4.'
    );
  });
});
