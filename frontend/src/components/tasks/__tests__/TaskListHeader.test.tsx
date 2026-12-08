/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import { createMockListTaskRead } from '@/test-utils/tasks';
import { TaskListHeader } from '../TaskListHeader';

describe('TaskListHeader', () => {
  it("shows the list's name as the page heading", () => {
    render(
      <TaskListHeader name='House' icon={null} tasks={[]} journal={null} />
    );

    expect(
      screen.getByRole('heading', { level: 1, name: 'House' })
    ).toBeInTheDocument();
  });

  it('shows how many tasks are open and overdue', () => {
    const tasks = [
      createMockListTaskRead({ id: '1', overdue: true }),
      createMockListTaskRead({ id: '2' }),
    ];

    render(
      <TaskListHeader name='House' icon={null} tasks={tasks} journal={null} />
    );

    expect(screen.getByTestId('task-list-summary')).toHaveTextContent(
      '2 open · 1 overdue'
    );
  });

  it("draws the list's icon in a tile", () => {
    render(
      <TaskListHeader name='House' icon='house' tasks={[]} journal={null} />
    );

    const tile = screen.getByTestId('task-list-icon');
    expect(tile.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });

  it('draws no tile for a list without an icon', () => {
    render(
      <TaskListHeader name='House' icon={null} tasks={[]} journal={null} />
    );

    expect(screen.queryByTestId('task-list-icon')).not.toBeInTheDocument();
  });

  it('places the actions it is given beside the name', () => {
    render(
      <TaskListHeader
        name='House'
        icon={null}
        tasks={[]}
        journal={null}
        actions={<button type='button'>List actions</button>}
      />
    );

    expect(
      screen.getByRole('button', { name: 'List actions' })
    ).toBeInTheDocument();
  });

  it('links the associated journal under the name', () => {
    render(
      <TaskListHeader
        name='Meeting prep'
        icon={null}
        tasks={[]}
        journal={{
          id: 12,
          title: 'Club meeting',
          date: '2026-11-18',
          cancelled: false,
        }}
      />
    );

    expect(
      screen.getByRole('link', { name: 'Club meeting · Wed 18 Nov' })
    ).toHaveAttribute('href', '/journals/12');
    expect(
      screen.queryByText('Not linked to a journal')
    ).not.toBeInTheDocument();
  });

  it('says an unlinked list is not linked, from the small breakpoint up', () => {
    render(
      <TaskListHeader name='House' icon={null} tasks={[]} journal={null} />
    );

    expect(screen.getByText('Not linked to a journal')).toHaveClass(
      'max-sm:hidden'
    );
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });
});
