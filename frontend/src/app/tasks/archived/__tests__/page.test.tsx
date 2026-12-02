/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import ArchivedTaskListsRoute, { metadata } from '../page';

jest.mock('@/components/auth/AuthGuard', () => ({
  AuthGuard: ({ children }: { children: React.ReactNode }) => (
    <div data-testid='auth-guard'>{children}</div>
  ),
}));

jest.mock('@/components/tasks/ArchivedTaskLists', () => ({
  ArchivedTaskLists: () => <p data-testid='archived-task-lists' />,
}));

describe('/tasks/archived', () => {
  it('renders the archived lists behind the auth guard', () => {
    render(<ArchivedTaskListsRoute />);

    expect(screen.getByTestId('auth-guard')).toContainElement(
      screen.getByTestId('archived-task-lists')
    );
  });

  it('titles the page', () => {
    expect(metadata.title).toBe('Archived lists');
  });
});
