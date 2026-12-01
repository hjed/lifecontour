/**
 * `jest.mock('@/lib/api/task-lists')` for tests that render the sidebar but
 * are not about its Tasks section: the user has no lists. See
 * SidebarTaskLists.test.tsx for the section itself.
 */
export const useTaskLists = jest.fn(() => ({
  data: { data: [] },
  isLoading: false,
  error: null,
}));
