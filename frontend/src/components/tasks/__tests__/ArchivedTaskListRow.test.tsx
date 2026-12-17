import { render, screen } from '@testing-library/react';
import { createQueryTestHarness } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import { ArchivedTaskListRow } from '../ArchivedTaskListRow';

function renderRow(marked?: boolean) {
  const { wrapper } = createQueryTestHarness();
  render(
    <ul>
      <ArchivedTaskListRow
        list={createMockTaskList({ name: 'Gear check' })}
        note='Read-only'
        readFailedAt={0}
        {...(marked === undefined ? {} : { marked })}
      />
    </ul>,
    { wrapper }
  );
}

describe('ArchivedTaskListRow', () => {
  it('names the list, links to it and shows its note', () => {
    renderRow();

    expect(screen.getByRole('link', { name: 'Gear check' })).toHaveAttribute(
      'href',
      '/tasks/7'
    );
    expect(screen.getByText('Read-only')).toBeInTheDocument();
    expect(screen.queryByText('Archived')).not.toBeInTheDocument();
  });

  it('says the list is archived when asked to', () => {
    renderRow(true);

    expect(screen.getByText('Archived')).toBeInTheDocument();
  });
});
