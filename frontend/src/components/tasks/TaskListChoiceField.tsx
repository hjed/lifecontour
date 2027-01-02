'use client';

import type { ReactNode } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  FormControl,
  FormDescription,
  FormItem,
  FormLabel,
  FormMessage,
  useFormField,
} from '@/components/ui/form';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { TaskPlacement } from '@/lib/task-details';
import type { ListOption } from '@/lib/task-list-options';

/**
 * Where a task on a list goes: one of the user's lists, a new one named here,
 * or — until the user chooses — neither.
 */
export type ListChoice =
  | { readonly kind: 'existing'; readonly listId: string }
  | { readonly kind: 'new'; readonly name: string }
  | null;

/** The Select value meaning "New list…": list ids are numeric, so it cannot collide. */
const NEW_LIST = 'new';

export interface TaskListChoiceFieldProps {
  readonly inputId: string;
  /** The lists offered, in order; `undefined` while they load. */
  readonly lists: readonly ListOption[] | undefined;
  readonly value: ListChoice;
  readonly onChange: (choice: ListChoice) => void;
  readonly disabled: boolean;
  /**
   * The lists could not be loaded: says so, with a button that loads them
   * again, so a failed listing never reads as having no lists.
   */
  readonly onRetryLoad?: () => void;
}

/** The id of the new list's name input, beside the Select whose id is `inputId`. */
export const newListNameInputId = (inputId: string) => `${inputId}-new-name`;

function selectValue(choice: ListChoice): string {
  if (choice === null) return '';
  return choice.kind === 'new' ? NEW_LIST : choice.listId;
}

/**
 * A task's list: a Select of the user's lists ending in "New list…", which
 * asks for the new list's name below it. Rendered inside a `FormField` whose
 * value it is.
 */
export function TaskListChoiceField({
  inputId,
  lists,
  value,
  onChange,
  disabled,
  onRetryLoad,
}: TaskListChoiceFieldProps) {
  const nameInputId = newListNameInputId(inputId);

  return (
    <ListSelectField
      inputId={inputId}
      lists={lists}
      selected={selectValue(value)}
      onSelect={next =>
        onChange(
          next === NEW_LIST
            ? { kind: 'new', name: '' }
            : { kind: 'existing', listId: next }
        )
      }
      disabled={disabled}
      placeholder='Choose a list'
      lastItem={<SelectItem value={NEW_LIST}>New list…</SelectItem>}
      {...(onRetryLoad ? { onRetryLoad } : {})}
    >
      {value?.kind === 'new' && (
        <>
          <label htmlFor={nameInputId} className='sr-only'>
            New list name
          </label>
          <NewListNameInput
            id={nameInputId}
            name={value.name}
            onChange={name => onChange({ kind: 'new', name })}
            disabled={disabled}
          />
        </>
      )}
    </ListSelectField>
  );
}

/** The Select value meaning "No list": list ids are numeric, so it cannot collide. */
const NO_LIST = 'none';

export interface TaskPlacementFieldProps {
  readonly inputId: string;
  /** The lists offered, in order; `undefined` while they load. */
  readonly lists: readonly ListOption[] | undefined;
  readonly value: TaskPlacement;
  readonly onChange: (placement: TaskPlacement) => void;
  readonly disabled: boolean;
  /** Whether "No list" can be chosen. It is always shown while it is the value. */
  readonly canLeave: boolean;
  /** Why a task on a list cannot leave it, shown under the Select. */
  readonly leaveHint?: string;
  readonly onRetryLoad?: () => void;
}

/**
 * Where a task lives: a Select of the user's lists ending in
 * "No list (journal task)", which is offered when the task may leave its list
 * and shown, disabled, while the task is on none. Rendered inside a
 * `FormField` whose value it is.
 */
export function TaskPlacementField({
  inputId,
  lists,
  value,
  onChange,
  disabled,
  canLeave,
  leaveHint,
  onRetryLoad,
}: TaskPlacementFieldProps) {
  const showNoList =
    canLeave || leaveHint !== undefined || value.kind === 'none';

  return (
    <ListSelectField
      inputId={inputId}
      lists={lists}
      selected={value.kind === 'none' ? NO_LIST : value.listId}
      onSelect={next =>
        onChange(
          next === NO_LIST
            ? { kind: 'none' }
            : { kind: 'existing', listId: next }
        )
      }
      disabled={disabled}
      placeholder='Choose a list'
      {...(showNoList
        ? {
            lastItem: (
              <SelectItem value={NO_LIST} disabled={!canLeave}>
                No list (journal task)
              </SelectItem>
            ),
          }
        : {})}
      {...(onRetryLoad ? { onRetryLoad } : {})}
    >
      {leaveHint && <FormDescription>{leaveHint}</FormDescription>}
    </ListSelectField>
  );
}

/**
 * The labelled Select every list field shares: the lists, then an optional
 * last item after a separator, a retry for a failed listing, and whatever
 * the field shows below it.
 */
export function ListSelectField({
  inputId,
  lists,
  selected,
  onSelect,
  disabled,
  placeholder,
  lastItem,
  onRetryLoad,
  children,
}: {
  readonly inputId: string;
  readonly lists: readonly ListOption[] | undefined;
  readonly selected: string;
  readonly onSelect: (value: string) => void;
  readonly disabled: boolean;
  readonly placeholder: string;
  readonly lastItem?: ReactNode;
  readonly onRetryLoad?: () => void;
  readonly children?: ReactNode;
}) {
  const loading = lists === undefined;

  return (
    <FormItem>
      <FormLabel htmlFor={inputId}>List</FormLabel>
      <Select
        value={selected}
        onValueChange={onSelect}
        disabled={disabled || loading}
      >
        <FormControl>
          {/* A long name wraps: what tells two lists apart comes last in it. */}
          <SelectTrigger
            id={inputId}
            className='h-auto min-h-11 w-full text-left wrap-anywhere whitespace-normal *:data-[slot=select-value]:line-clamp-none md:min-h-9'
          >
            <SelectValue
              placeholder={loading ? 'Loading lists…' : placeholder}
            />
          </SelectTrigger>
        </FormControl>
        <SelectContent className='max-w-(--radix-select-content-available-width) wrap-anywhere'>
          {lists?.map(list => (
            <SelectItem key={list.id} value={list.id}>
              {list.name}
            </SelectItem>
          ))}
          {lastItem && lists && lists.length > 0 && <SelectSeparator />}
          {lastItem}
        </SelectContent>
      </Select>
      {onRetryLoad && (
        <p className='text-destructive flex flex-wrap items-center gap-2 text-sm'>
          Your lists could not be loaded.
          <Button
            type='button'
            variant='outline'
            size='sm'
            onClick={onRetryLoad}
            className='min-h-11 md:min-h-8'
          >
            Try again
          </Button>
        </p>
      )}
      {children}
      <FormMessage />
    </FormItem>
  );
}

/**
 * The new list's name. Its own component so `useFormField` reads the
 * `FormItem` it sits in, and its `aria-describedby` names that item's message.
 */
function NewListNameInput({
  id,
  name,
  onChange,
  disabled,
}: {
  readonly id: string;
  readonly name: string;
  readonly onChange: (name: string) => void;
  readonly disabled: boolean;
}) {
  const { error, formMessageId } = useFormField();
  return (
    <Input
      id={id}
      placeholder='Name the new list'
      value={name}
      onChange={event => onChange(event.target.value)}
      disabled={disabled}
      aria-invalid={Boolean(error)}
      aria-describedby={error ? formMessageId : undefined}
      className='h-11 md:h-9'
    />
  );
}
