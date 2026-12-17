import {
  createMockJournalTaskList,
  createMockListTaskRead,
} from '@/test-utils/tasks';
import { TaskStatus } from '@/types/tasks';
import { activeListTaskIds, readOnlyListNote } from '../journal-task-lists';

const open = createMockListTaskRead({ id: '1' });
const ticked = createMockListTaskRead({ id: '2', status: TaskStatus.DONE });

describe('activeListTaskIds', () => {
  it("names the active lists' tasks, a just-ticked one included, and no archived list's", () => {
    const ids = activeListTaskIds([
      createMockJournalTaskList({ open_tasks: [open, ticked] }),
      createMockJournalTaskList({
        id: '8',
        archived: true,
        open_tasks: [createMockListTaskRead({ id: '3' })],
      }),
    ]);

    expect([...ids]).toEqual(['1', '2']);
  });
});

describe('readOnlyListNote', () => {
  it.each([
    ['Read-only · no tasks', 0, 0],
    ['Read-only · its only task is closed', 0, 1],
    ['Read-only · all 5 tasks closed', 0, 5],
    ['Read-only · 1 open', 1, 0],
    ['Read-only · 1 open · 4 done', 1, 4],
  ])('reads "%s"', (note, openCount, completed_task_count) => {
    expect(
      readOnlyListNote(
        createMockJournalTaskList({
          open_tasks: openCount === 1 ? [open] : [],
          completed_task_count,
        })
      )
    ).toBe(note);
  });
});
