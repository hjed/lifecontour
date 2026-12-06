import { render, screen, within } from '@testing-library/react';

import { TaskListLabel } from '@/components/tasks/TaskListLabel';
import type { TaskListRef } from '@/types/task-lists';

const PACKING: TaskListRef = {
  id: 4,
  name: 'Packing',
  icon: null,
  archived: false,
};

describe('TaskListLabel', () => {
  it('links the list by its name to its page', () => {
    render(<TaskListLabel list={PACKING} testId='some-row-list' />);

    const label = screen.getByTestId('some-row-list');
    expect(label).toHaveTextContent(/^On Packing$/);
    expect(
      within(label).getByRole('link', { name: 'Packing' })
    ).toHaveAttribute('href', '/tasks/4');
  });

  it('says nothing of archiving while the list is open', () => {
    render(<TaskListLabel list={PACKING} testId='some-row-list' />);

    expect(screen.queryByText('Archived')).not.toBeInTheDocument();
  });

  it('marks an archived list archived, still linking to it', () => {
    render(
      <TaskListLabel
        list={{ ...PACKING, archived: true }}
        testId='some-row-list'
      />
    );

    const label = screen.getByTestId('some-row-list');
    expect(label).toHaveTextContent(/^On Packing\s*Archived$/);
    expect(within(label).getByText('Archived')).toBeVisible();
    expect(
      within(label).getByRole('link', { name: 'Packing' })
    ).toHaveAttribute('href', '/tasks/4');
  });
});
