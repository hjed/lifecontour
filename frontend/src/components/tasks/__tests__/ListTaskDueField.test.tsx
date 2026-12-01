/**
 * @jest-environment jsdom
 */

import { useEffect, useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';

import {
  createMockTaskJournalRef,
  createTestQueryClient,
} from '@/components/journals/test-helpers';
import { Form, FormField } from '@/components/ui/form';
import { todayIn } from '@/lib/date-utils';
import { dueJournalOption } from '@/lib/task-details';
import type { TaskJournalRef } from '@/types/tasks';

import type { ListTaskDue } from '@/lib/list-task-due';

import { ListTaskDueField } from '../ListTaskDueField';

const ZONE = 'Pacific/Kiritimati';

jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'Pacific/Kiritimati',
}));

function Harness({
  initial = { kind: 'none' },
  disabled = false,
  error,
  onDue,
  opened,
  currentDueJournal,
}: {
  readonly initial?: ListTaskDue;
  readonly opened?: ListTaskDue;
  readonly currentDueJournal?: TaskJournalRef;
  readonly disabled?: boolean;
  /** A message the form holds against the field from the start. */
  readonly error?: string;
  readonly onDue?: (due: ListTaskDue) => void;
}) {
  const form = useForm<{ due: ListTaskDue }>({
    defaultValues: { due: initial },
  });
  useEffect(() => {
    if (error) form.setError('due', { message: error });
  }, [error, form]);
  const [, rerender] = useState(0);
  return (
    <QueryClientProvider client={createTestQueryClient()}>
      <Form {...form}>
        <FormField
          control={form.control}
          name='due'
          render={({ field }) => (
            <ListTaskDueField
              inputId='due'
              value={field.value}
              onChange={due => {
                field.onChange(due);
                onDue?.(due);
                rerender(count => count + 1);
              }}
              disabled={disabled}
              {...(opened ? { opened } : {})}
              {...(currentDueJournal ? { currentDueJournal } : {})}
            />
          )}
        />
      </Form>
    </QueryClientProvider>
  );
}

const kindButton = (name: string) => screen.getByRole('button', { name });

describe('ListTaskDueField', () => {
  it('starts with no date, asking for no input', () => {
    render(<Harness />);

    expect(
      screen.getByRole('group', { name: 'Due (optional)' })
    ).toBeInTheDocument();
    expect(kindButton('No date')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByLabelText('Due date')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Due journal')).not.toBeInTheDocument();
  });

  it('asks for a day, no earlier than today in the user’s zone', async () => {
    const user = userEvent.setup();
    const onDue = jest.fn();
    render(<Harness onDue={onDue} />);

    await user.click(kindButton('On a date'));
    expect(onDue).toHaveBeenLastCalledWith({ kind: 'date', day: '' });

    const date = screen.getByLabelText('Due date');
    expect(date).toHaveAttribute('type', 'date');
    expect(date).toHaveAttribute('min', todayIn(ZONE));

    fireEvent.change(date, { target: { value: '2030-02-14' } });
    expect(onDue).toHaveBeenLastCalledWith({ kind: 'date', day: '2030-02-14' });
  });

  it('asks for a future journal', async () => {
    const user = userEvent.setup();
    const onDue = jest.fn();
    render(<Harness onDue={onDue} />);

    await user.click(kindButton('In a journal'));

    expect(onDue).toHaveBeenLastCalledWith({ kind: 'journal', journal: null });
    expect(screen.getByLabelText('Due journal')).toBeInTheDocument();
    expect(screen.queryByLabelText('Due date')).not.toBeInTheDocument();
  });

  it('clears the due when No date is chosen again', async () => {
    const user = userEvent.setup();
    const onDue = jest.fn();
    render(
      <Harness initial={{ kind: 'date', day: '2030-02-14' }} onDue={onDue} />
    );

    await user.click(kindButton('No date'));

    expect(onDue).toHaveBeenLastCalledWith({ kind: 'none' });
    expect(screen.queryByLabelText('Due date')).not.toBeInTheDocument();
  });

  it('holds its kind and refuses the date while disabled', () => {
    render(<Harness initial={{ kind: 'date', day: '2030-02-14' }} disabled />);

    expect(kindButton('No date')).toBeDisabled();
    expect(kindButton('In a journal')).toBeDisabled();
    expect(screen.getByLabelText('Due date')).toBeDisabled();
  });

  it('points the date at its error message', async () => {
    render(
      <Harness initial={{ kind: 'date', day: '' }} error='Choose the day.' />
    );

    const message = await screen.findByText('Choose the day.');
    expect(screen.getByLabelText('Due date')).toHaveAttribute(
      'aria-describedby',
      message.id
    );
  });

  describe('editing a task’s due', () => {
    const HUT_TRIP = createMockTaskJournalRef({
      id: 5,
      title: 'Hut trip',
      date: '2026-03-02',
    });
    const IN_HUT_TRIP: ListTaskDue = {
      kind: 'journal',
      journal: dueJournalOption(HUT_TRIP),
    };
    const ON_A_DAY: ListTaskDue = { kind: 'date', day: '2030-02-14' };

    it('restores the day the task opened with when its kind is chosen again', async () => {
      const user = userEvent.setup();
      const onDue = jest.fn();
      render(<Harness initial={ON_A_DAY} opened={ON_A_DAY} onDue={onDue} />);

      await user.click(kindButton('No date'));
      await user.click(kindButton('On a date'));

      expect(onDue).toHaveBeenLastCalledWith(ON_A_DAY);
      expect(screen.getByLabelText('Due date')).toHaveValue('2030-02-14');
    });

    it('restores the journal the task opened with when its kind is chosen again', async () => {
      const user = userEvent.setup();
      const onDue = jest.fn();
      render(
        <Harness
          initial={IN_HUT_TRIP}
          opened={IN_HUT_TRIP}
          currentDueJournal={HUT_TRIP}
          onDue={onDue}
        />
      );

      await user.click(kindButton('On a date'));
      await user.click(kindButton('In a journal'));

      expect(onDue).toHaveBeenLastCalledWith(IN_HUT_TRIP);
    });

    it('says which journal the task is due in, even one the picker no longer offers', () => {
      render(
        <Harness
          initial={IN_HUT_TRIP}
          opened={IN_HUT_TRIP}
          currentDueJournal={HUT_TRIP}
        />
      );

      expect(
        screen.getByText(/Currently due in/).closest('p')
      ).toHaveTextContent('Currently due in Hut trip · Mon 2 Mar');
    });

    it('says a cancelled due journal is cancelled', () => {
      const cancelled = { ...HUT_TRIP, cancelled: true };
      const due: ListTaskDue = {
        kind: 'journal',
        journal: dueJournalOption(cancelled),
      };
      render(
        <Harness initial={due} opened={due} currentDueJournal={cancelled} />
      );

      expect(
        screen.getByText(/Currently due in/).closest('p')
      ).toHaveTextContent('Currently due in Hut trip · journal cancelled');
    });

    it('stops saying so once another journal is chosen', () => {
      const clubNight: ListTaskDue = {
        kind: 'journal',
        journal: dueJournalOption(
          createMockTaskJournalRef({ id: 9, title: 'Club night' })
        ),
      };
      render(
        <Harness
          initial={clubNight}
          opened={IN_HUT_TRIP}
          currentDueJournal={HUT_TRIP}
        />
      );

      expect(screen.queryByText(/Currently due in/)).not.toBeInTheDocument();
    });
  });
});
