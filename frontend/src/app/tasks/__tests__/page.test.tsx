/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import TasksRoute, { metadata } from '../page';

jest.mock('@/components/auth/AuthGuard', () => ({
  AuthGuard: ({ children }: { children: React.ReactNode }) => (
    <div data-testid='auth-guard'>{children}</div>
  ),
}));

jest.mock('@/components/tasks/TasksOverview', () => ({
  TasksOverview: () => <p data-testid='tasks-overview' />,
}));

describe('/tasks', () => {
  it('renders the Tasks overview behind the auth guard', () => {
    render(<TasksRoute />);

    expect(screen.getByTestId('auth-guard')).toContainElement(
      screen.getByTestId('tasks-overview')
    );
  });

  it('titles the page', () => {
    expect(metadata.title).toBe('Tasks');
  });
});
