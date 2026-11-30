'use client';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  FormControl,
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

/** A list the task can go on. */
export interface ListOption {
  readonly id: string;
  readonly name: string;
}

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
  const loading = lists === undefined;

  return (
    <FormItem>
      <FormLabel htmlFor={inputId}>List</FormLabel>
      <Select
        value={selectValue(value)}
        onValueChange={next =>
          onChange(
            next === NEW_LIST
              ? { kind: 'new', name: '' }
              : { kind: 'existing', listId: next }
          )
        }
        disabled={disabled || loading}
      >
        <FormControl>
          <SelectTrigger id={inputId} className='h-11 w-full md:h-9'>
            <SelectValue
              placeholder={loading ? 'Loading lists…' : 'Choose a list'}
            />
          </SelectTrigger>
        </FormControl>
        <SelectContent>
          {lists?.map(list => (
            <SelectItem key={list.id} value={list.id}>
              {list.name}
            </SelectItem>
          ))}
          {lists && lists.length > 0 && <SelectSeparator />}
          <SelectItem value={NEW_LIST}>New list…</SelectItem>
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
