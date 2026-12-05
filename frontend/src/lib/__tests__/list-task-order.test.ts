import {
  currentAnchor,
  planTaskDrop,
  reorderAnchor,
} from '@/lib/list-task-order';
import { createMockListTaskRead } from '@/test-utils/tasks';
import { TaskStatus } from '@/types/tasks';

const open = (id: string) => createMockListTaskRead({ id });
const done = (id: string) =>
  createMockListTaskRead({ id, status: TaskStatus.DONE });

describe('reorderAnchor', () => {
  it('places a task moved to the top after nothing', () => {
    expect(reorderAnchor([open('1'), open('2'), open('3')], '3', 0)).toBe(null);
  });

  it('places a task moved down after the open task now above it', () => {
    expect(reorderAnchor([open('1'), open('2'), open('3')], '1', 1)).toBe('2');
  });

  it('passes over ticked rows directly above the drop to the open task above them', () => {
    const rows = [open('1'), open('2'), done('3'), done('4'), open('5')];

    expect(reorderAnchor(rows, '5', 3)).toBe('2');
  });

  it('places a task after nothing when only ticked rows are above it', () => {
    const rows = [done('1'), open('2'), open('3')];

    expect(reorderAnchor(rows, '3', 1)).toBe(null);
  });
});

describe('currentAnchor', () => {
  it('is nothing for the first open task', () => {
    expect(currentAnchor([done('1'), open('2'), open('3')], '2')).toBe(null);
  });

  it('is the open task above, passing over ticked rows', () => {
    expect(currentAnchor([open('1'), done('2'), open('3')], '3')).toBe('1');
  });
});

describe('planTaskDrop', () => {
  it('places a task moved down after the task it now follows', () => {
    expect(planTaskDrop([open('1'), open('2'), open('3')], '1', 1)).toEqual({
      moves: true,
      afterTaskId: '2',
      order: ['2', '1', '3'],
    });
  });

  it('shows a task dropped under a ticked row after the open task above it', () => {
    const rows = [open('1'), open('2'), done('3'), open('4')];

    expect(planTaskDrop(rows, '1', 2)).toEqual({
      moves: true,
      afterTaskId: '2',
      order: ['2', '1', '3', '4'],
    });
  });

  it('leaves a task where it is when the drop passes only ticked rows', () => {
    const rows = [open('1'), done('2'), open('3')];

    expect(planTaskDrop(rows, '3', 1)).toEqual({
      moves: false,
      afterTaskId: '1',
      order: ['1', '2', '3'],
    });
  });
});
