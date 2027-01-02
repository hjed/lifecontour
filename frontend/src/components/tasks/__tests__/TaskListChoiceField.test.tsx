/**
 * @jest-environment jsdom
 */

import { useEffect, useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useForm } from 'react-hook-form';

import { Form, FormField } from '@/components/ui/form';

import type { TaskPlacement } from '@/lib/task-details';
import type { ListOption } from '@/lib/task-list-options';

import {
  TaskListChoiceField,
  TaskPlacementField,
  type ListChoice,
} from '../TaskListChoiceField';

const LISTS: readonly ListOption[] = [
  { id: '3', name: 'Packing' },
  { id: '7', name: 'Errands' },
];

function Harness({
  lists,
  initial = null,
  disabled = false,
  error,
  onChoice,
}: {
  readonly lists: readonly ListOption[] | undefined;
  readonly initial?: ListChoice;
  readonly disabled?: boolean;
  /** A message the form holds against the field from the start. */
  readonly error?: string;
  readonly onChoice?: (choice: ListChoice) => void;
}) {
  const form = useForm<{ list: ListChoice }>({
    defaultValues: { list: initial },
  });
  useEffect(() => {
    if (error) form.setError('list', { message: error });
  }, [error, form]);
  const [, rerender] = useState(0);
  return (
    <Form {...form}>
      <FormField
        control={form.control}
        name='list'
        render={({ field }) => (
          <TaskListChoiceField
            inputId='list'
            lists={lists}
            value={field.value}
            onChange={choice => {
              field.onChange(choice);
              onChoice?.(choice);
              rerender(count => count + 1);
            }}
            disabled={disabled}
          />
        )}
      />
    </Form>
  );
}

describe('TaskListChoiceField', () => {
  it('offers the lists in the order given, then New list…', async () => {
    const user = userEvent.setup();
    render(<Harness lists={LISTS} />);

    await user.click(screen.getByRole('combobox', { name: 'List' }));

    expect(
      screen.getAllByRole('option').map(option => option.textContent)
    ).toEqual(['Packing', 'Errands', 'New list…']);
  });

  it('asks for a list while none is chosen', () => {
    render(<Harness lists={LISTS} />);

    expect(screen.getByRole('combobox', { name: 'List' })).toHaveTextContent(
      'Choose a list'
    );
  });

  it('reports an existing list chosen', async () => {
    const user = userEvent.setup();
    const onChoice = jest.fn();
    render(<Harness lists={LISTS} onChoice={onChoice} />);

    await user.click(screen.getByRole('combobox', { name: 'List' }));
    await user.click(screen.getByRole('option', { name: 'Errands' }));

    expect(onChoice).toHaveBeenLastCalledWith({
      kind: 'existing',
      listId: '7',
    });
    expect(screen.getByRole('combobox', { name: 'List' })).toHaveTextContent(
      'Errands'
    );
  });

  it('asks for the new list’s name once New list… is chosen', async () => {
    const user = userEvent.setup();
    const onChoice = jest.fn();
    render(<Harness lists={LISTS} onChoice={onChoice} />);

    expect(
      screen.queryByRole('textbox', { name: 'New list name' })
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('combobox', { name: 'List' }));
    await user.click(screen.getByRole('option', { name: 'New list…' }));
    expect(onChoice).toHaveBeenLastCalledWith({ kind: 'new', name: '' });

    await user.type(
      screen.getByRole('textbox', { name: 'New list name' }),
      'Camping'
    );
    expect(onChoice).toHaveBeenLastCalledWith({ kind: 'new', name: 'Camping' });
  });

  it('shows the lists as loading, and offers nothing, until they arrive', () => {
    render(<Harness lists={undefined} />);

    const trigger = screen.getByRole('combobox', { name: 'List' });
    expect(trigger).toHaveTextContent('Loading lists…');
    expect(trigger).toBeDisabled();
  });

  it('offers only New list… when the user has no lists', async () => {
    const user = userEvent.setup();
    render(<Harness lists={[]} initial={{ kind: 'new', name: '' }} />);

    expect(
      screen.getByRole('textbox', { name: 'New list name' })
    ).toBeInTheDocument();
    await user.click(screen.getByRole('combobox', { name: 'List' }));
    expect(
      screen.getAllByRole('option').map(option => option.textContent)
    ).toEqual(['New list…']);
  });

  it('refuses changes while disabled', () => {
    render(
      <Harness
        lists={LISTS}
        initial={{ kind: 'new', name: 'Camping' }}
        disabled
      />
    );

    expect(screen.getByRole('combobox', { name: 'List' })).toBeDisabled();
    expect(
      screen.getByRole('textbox', { name: 'New list name' })
    ).toBeDisabled();
  });

  it('meets the 44px touch target on phones', () => {
    render(<Harness lists={LISTS} initial={{ kind: 'new', name: '' }} />);

    expect(screen.getByRole('combobox', { name: 'List' })).toHaveClass(
      'min-h-11'
    );
    expect(screen.getByRole('textbox', { name: 'New list name' })).toHaveClass(
      'h-11'
    );
  });

  it('points the new list’s name at its error message', async () => {
    render(
      <Harness
        lists={LISTS}
        initial={{ kind: 'new', name: '' }}
        error='Name is required'
      />
    );

    const message = await screen.findByText('Name is required');
    expect(screen.getByLabelText('New list name')).toHaveAttribute(
      'aria-describedby',
      message.id
    );
  });
});

function PlacementHarness({
  initial,
  canLeave,
  leaveHint,
  onPlacement,
}: {
  readonly initial: TaskPlacement;
  readonly canLeave: boolean;
  readonly leaveHint?: string;
  readonly onPlacement?: (placement: TaskPlacement) => void;
}) {
  const form = useForm<{ list: TaskPlacement }>({
    defaultValues: { list: initial },
  });
  return (
    <Form {...form}>
      <FormField
        control={form.control}
        name='list'
        render={({ field }) => (
          <TaskPlacementField
            inputId='list'
            lists={LISTS}
            value={field.value}
            onChange={placement => {
              field.onChange(placement);
              onPlacement?.(placement);
            }}
            disabled={false}
            canLeave={canLeave}
            {...(leaveHint ? { leaveHint } : {})}
          />
        )}
      />
    </Form>
  );
}

describe('TaskPlacementField', () => {
  const ON_PACKING: TaskPlacement = { kind: 'existing', listId: '3' };

  it('offers the lists, then No list, and no New list…', async () => {
    const user = userEvent.setup();
    const onPlacement = jest.fn();
    render(
      <PlacementHarness
        initial={ON_PACKING}
        canLeave
        onPlacement={onPlacement}
      />
    );

    await user.click(screen.getByRole('combobox', { name: 'List' }));
    expect(
      screen.getAllByRole('option').map(option => option.textContent)
    ).toEqual(['Packing', 'Errands', 'No list (journal task)']);

    await user.click(
      screen.getByRole('option', { name: 'No list (journal task)' })
    );
    expect(onPlacement).toHaveBeenLastCalledWith({ kind: 'none' });
  });

  it('reports another list chosen', async () => {
    const user = userEvent.setup();
    const onPlacement = jest.fn();
    render(
      <PlacementHarness
        initial={ON_PACKING}
        canLeave
        onPlacement={onPlacement}
      />
    );

    await user.click(screen.getByRole('combobox', { name: 'List' }));
    await user.click(screen.getByRole('option', { name: 'Errands' }));

    expect(onPlacement).toHaveBeenLastCalledWith({
      kind: 'existing',
      listId: '7',
    });
  });

  it('shows No list, disabled, with why, for a task that cannot leave', async () => {
    const user = userEvent.setup();
    render(
      <PlacementHarness
        initial={ON_PACKING}
        canLeave={false}
        leaveHint='Needs both a creating and a due journal'
      />
    );

    const trigger = screen.getByRole('combobox', { name: 'List' });
    const hint = screen.getByText('Needs both a creating and a due journal');
    expect(trigger.getAttribute('aria-describedby')).toContain(hint.id);

    await user.click(trigger);
    expect(
      screen.getByRole('option', { name: 'No list (journal task)' })
    ).toHaveAttribute('aria-disabled', 'true');
  });

  it('leaves No list out for a task on a list it has no way to leave', async () => {
    const user = userEvent.setup();
    render(<PlacementHarness initial={ON_PACKING} canLeave={false} />);

    await user.click(screen.getByRole('combobox', { name: 'List' }));
    expect(
      screen.getAllByRole('option').map(option => option.textContent)
    ).toEqual(['Packing', 'Errands']);
  });

  it('names No list as a journal-only task’s list', () => {
    render(<PlacementHarness initial={{ kind: 'none' }} canLeave={false} />);

    expect(screen.getByRole('combobox', { name: 'List' })).toHaveTextContent(
      'No list (journal task)'
    );
  });
});
