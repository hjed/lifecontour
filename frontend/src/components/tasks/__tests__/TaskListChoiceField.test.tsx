/**
 * @jest-environment jsdom
 */

import { useEffect, useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useForm } from 'react-hook-form';

import { Form, FormField } from '@/components/ui/form';

import {
  TaskListChoiceField,
  type ListChoice,
  type ListOption,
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

    expect(screen.getByRole('combobox', { name: 'List' })).toHaveClass('h-11');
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
