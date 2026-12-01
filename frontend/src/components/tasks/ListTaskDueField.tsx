'use client';

import { useId } from 'react';

import { DueJournalFormField } from '@/components/journals/FutureJournalPicker';
import { FormItem, FormMessage, useFormField } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { SegmentedSwitch } from '@/components/ui/segmented-switch';
import { useUserTimezone } from '@/lib/api/settings';
import { formatIsoShortWeekdayDate, todayIn } from '@/lib/date-utils';
import type { ListTaskDue } from '@/lib/list-task-due';
import type { TaskJournalRef } from '@/types/tasks';

type DueKind = ListTaskDue['kind'];

const KINDS = [
  { value: 'none', label: 'No date' },
  { value: 'date', label: 'On a date' },
  { value: 'journal', label: 'In a journal' },
] as const satisfies readonly { value: DueKind; label: string }[];

function dueOfKind(
  kind: DueKind,
  opened: ListTaskDue | undefined
): ListTaskDue {
  if (opened?.kind === kind) return opened;
  switch (kind) {
    case 'none':
      return { kind };
    case 'date':
      return { kind, day: '' };
    case 'journal':
      return { kind, journal: null };
  }
}

export interface ListTaskDueFieldProps {
  readonly inputId: string;
  readonly value: ListTaskDue;
  readonly onChange: (due: ListTaskDue) => void;
  readonly disabled: boolean;
  /**
   * The due an existing task opened with, restored when its kind is chosen
   * again. Absent when creating.
   */
  readonly opened?: ListTaskDue;
  /**
   * The journal an existing task is due in, named under the picker while it
   * is the value: the picker lists only future journals, so it may not show
   * it at all. It stays choosable, so the user can go back to it.
   */
  readonly currentDueJournal?: TaskJournalRef;
}

/**
 * A list task's optional due: a switch between no date, a day and a future
 * journal, then the one input that kind needs. The day can be no earlier than
 * today in the user's zone. Rendered inside a `FormField` whose value it is.
 */
export function ListTaskDueField({
  inputId,
  value,
  onChange,
  disabled,
  opened,
  currentDueJournal,
}: ListTaskDueFieldProps) {
  const labelId = useId();
  const today = todayIn(useUserTimezone());
  const currentDueJournalId = currentDueJournal && String(currentDueJournal.id);

  return (
    <FormItem>
      <span id={labelId} className='text-sm font-medium'>
        Due (optional)
      </span>
      <SegmentedSwitch<DueKind>
        labelledBy={labelId}
        options={KINDS}
        value={value.kind}
        onChange={kind => {
          if (kind !== value.kind) onChange(dueOfKind(kind, opened));
        }}
        locked={disabled}
      />
      {value.kind === 'date' && (
        <>
          <label htmlFor={inputId} className='sr-only'>
            Due date
          </label>
          <DueDateInput
            id={inputId}
            min={today}
            day={value.day}
            onChange={day => onChange({ kind: 'date', day })}
            disabled={disabled}
          />
        </>
      )}
      {value.kind === 'journal' && (
        <>
          <label htmlFor={inputId} className='sr-only'>
            Due journal
          </label>
          <DueJournalFormField
            inputId={inputId}
            value={value.journal}
            onSelect={journal => onChange({ kind: 'journal', journal })}
            disabled={disabled}
          />
          {currentDueJournal && value.journal?.id === currentDueJournalId && (
            <CurrentDueJournal journal={currentDueJournal} />
          )}
        </>
      )}
      <FormMessage />
    </FormItem>
  );
}

/**
 * The due day. Its own component so `useFormField` reads the `FormItem` it
 * sits in, and its `aria-describedby` names that item's message.
 */
function DueDateInput({
  id,
  min,
  day,
  onChange,
  disabled,
}: {
  readonly id: string;
  readonly min: string;
  readonly day: string;
  readonly onChange: (day: string) => void;
  readonly disabled: boolean;
}) {
  const { error, formMessageId } = useFormField();
  return (
    <Input
      id={id}
      type='date'
      min={min}
      value={day}
      onChange={event => onChange(event.target.value)}
      disabled={disabled}
      aria-invalid={Boolean(error)}
      aria-describedby={error ? formMessageId : undefined}
      className='h-11 md:h-9'
    />
  );
}

function CurrentDueJournal({ journal }: { readonly journal: TaskJournalRef }) {
  return (
    <p className='text-muted-foreground text-sm wrap-anywhere'>
      Currently due in {journal.title} ·{' '}
      {journal.cancelled ? (
        'journal cancelled'
      ) : (
        <time dateTime={journal.date}>
          {formatIsoShortWeekdayDate(journal.date)}
        </time>
      )}
    </p>
  );
}
