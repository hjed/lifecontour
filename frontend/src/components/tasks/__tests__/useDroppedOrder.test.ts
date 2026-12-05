import { act, renderHook } from '@testing-library/react';
import {
  createMockListTaskRead,
  createMockTaskListSummary,
} from '@/test-utils/tasks';
import type { TaskListSummaryResource } from '@/types/task-lists';
import { useDroppedOrder } from '../useDroppedOrder';

const HOUSE = createMockTaskListSummary({ id: '7', name: 'House' });
const GROCERIES = createMockTaskListSummary({ id: '8', name: 'Groceries' });
const ERRANDS = createMockTaskListSummary({ id: '9', name: 'Errands' });

function renderOrder(lists: readonly TaskListSummaryResource[]) {
  return renderHook(({ listing }) => useDroppedOrder(listing), {
    initialProps: { listing: lists },
  });
}

const idsOf = (lists: readonly TaskListSummaryResource[]) =>
  lists.map(list => list.id);

describe('useDroppedOrder', () => {
  it('shows the listing as it is until something is dropped', () => {
    const { result } = renderOrder([HOUSE, GROCERIES, ERRANDS]);

    expect(idsOf(result.current.shown)).toEqual(['7', '8', '9']);
  });

  it('shows the dropped order while the listing still has the old one', () => {
    const { result } = renderOrder([HOUSE, GROCERIES, ERRANDS]);

    act(() => result.current.hold(['8', '7', '9']));

    expect(idsOf(result.current.shown)).toEqual(['8', '7', '9']);
    expect(result.current.shown[0]).toBe(GROCERIES);
  });

  it('lets go once the listing shows the dropped order, then follows the listing', () => {
    const { result, rerender } = renderOrder([HOUSE, GROCERIES, ERRANDS]);
    act(() => result.current.hold(['8', '7', '9']));

    rerender({ listing: [GROCERIES, HOUSE, ERRANDS] });
    rerender({ listing: [ERRANDS, GROCERIES, HOUSE] });

    expect(idsOf(result.current.shown)).toEqual(['9', '8', '7']);
  });

  it('lets go when released, as a settled move does', () => {
    const { result } = renderOrder([HOUSE, GROCERIES, ERRANDS]);
    act(() => result.current.hold(['8', '7', '9']));

    act(() => result.current.release());

    expect(idsOf(result.current.shown)).toEqual(['7', '8', '9']);
  });

  it('shows the listing when a list has come or gone since the drop', () => {
    const { result, rerender } = renderOrder([HOUSE, GROCERIES, ERRANDS]);
    act(() => result.current.hold(['8', '7', '9']));

    rerender({ listing: [HOUSE, GROCERIES] });

    expect(idsOf(result.current.shown)).toEqual(['7', '8']);
  });

  it('holds the order of any rows with ids, such as a list’s tasks', () => {
    const tasks = ['1', '2', '3'].map(id => createMockListTaskRead({ id }));
    const { result } = renderHook(() => useDroppedOrder(tasks));

    act(() => result.current.hold(['2', '3', '1']));

    expect(result.current.shown.map(task => task.id)).toEqual(['2', '3', '1']);
    expect(result.current.shown[2]).toBe(tasks[0]);
  });

  it('keeps a newer drop when an older drop is released', () => {
    const { result } = renderOrder([HOUSE, GROCERIES, ERRANDS]);
    const older = ['8', '7', '9'];
    const newer = ['8', '9', '7'];
    act(() => result.current.hold(older));
    act(() => result.current.hold(newer));

    act(() => result.current.release(older));

    expect(idsOf(result.current.shown)).toEqual(newer);
  });
});
