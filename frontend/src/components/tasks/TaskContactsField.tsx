'use client';

import { X } from 'lucide-react';
import type { Control, FieldPathByValue, FieldValues } from 'react-hook-form';
import { z } from 'zod';

import { ContactSearchCombobox } from '@/components/contacts/ContactSearchCombobox';
import { Badge } from '@/components/ui/badge';
import {
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  useFormField,
} from '@/components/ui/form';
import { generateDisplayName } from '@/lib/utils';

/** A chosen contact: the id the request needs, and the name the badge shows. */
export const chosenContactSchema = z.object({
  id: z.string(),
  name: z.string(),
});

export type ChosenContact = z.infer<typeof chosenContactSchema>;

export interface TaskContactsFieldProps<TValues extends FieldValues> {
  readonly control: Control<TValues>;
  /** The form's contacts field: a list of `ChosenContact`. */
  readonly name: FieldPathByValue<TValues, ChosenContact[]>;
  readonly inputId: string;
  readonly disabled: boolean;
}

/**
 * The contact search, wired to the form field by hand: `ContactSearchCombobox`
 * owns its input, so it cannot sit inside `FormControl`.
 */
function ContactSearch({
  inputId,
  chosen,
  onChoose,
  disabled,
}: {
  readonly inputId: string;
  readonly chosen: readonly ChosenContact[];
  readonly onChoose: (contact: ChosenContact) => void;
  readonly disabled: boolean;
}) {
  const { error, formDescriptionId, formMessageId } = useFormField();

  // Both, and in that order: the description is true whether or not the field
  // is in error, and `FormControl` — which this control cannot be wrapped in,
  // for the reason above — is what would otherwise have assembled the pair.
  const describedBy = [formDescriptionId, error ? formMessageId : null]
    .filter(Boolean)
    .join(' ');

  return (
    <ContactSearchCombobox
      inputId={inputId}
      placeholder='Search your contacts…'
      disabled={disabled}
      excludeContactIds={chosen.map(contact => contact.id)}
      describedById={describedBy}
      invalid={Boolean(error)}
      onSelect={contact =>
        onChoose({
          id: contact.id,
          name:
            generateDisplayName(
              contact.attributes.first_name,
              contact.attributes.last_name ?? ''
            ) || `Contact ${contact.id}`,
        })
      }
    />
  );
}

/**
 * A task's optional contacts: the chosen ones as removable badges above a
 * search that adds more, as the form field `name`.
 */
export function TaskContactsField<TValues extends FieldValues>({
  control,
  name,
  inputId,
  disabled,
}: TaskContactsFieldProps<TValues>) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <ContactsItem
          inputId={inputId}
          value={field.value}
          onChange={field.onChange}
          disabled={disabled}
        />
      )}
    />
  );
}

function ContactsItem({
  inputId,
  value,
  onChange,
  disabled,
}: {
  readonly inputId: string;
  readonly value: readonly ChosenContact[];
  readonly onChange: (contacts: ChosenContact[]) => void;
  readonly disabled: boolean;
}) {
  return (
    <FormItem>
      <FormLabel htmlFor={inputId}>Contacts (optional)</FormLabel>
      {value.length > 0 && (
        // On a phone each remove button answers across 44px through its
        // `after:` inset, so the chips are spaced to keep those areas apart.
        <ul className='flex flex-wrap gap-1 max-sm:my-3 max-sm:gap-x-4 max-sm:gap-y-6'>
          {value.map(contact => (
            <li key={contact.id} className='max-w-full'>
              <Badge
                variant='secondary'
                className='max-w-full overflow-visible text-xs'
              >
                <span className='truncate'>{contact.name}</span>
                <button
                  type='button'
                  className='hover:text-destructive relative ml-1 max-sm:after:absolute max-sm:after:-inset-4'
                  aria-label={`Remove ${contact.name}`}
                  disabled={disabled}
                  onClick={() => {
                    onChange(value.filter(chosen => chosen.id !== contact.id));
                    document.getElementById(inputId)?.focus();
                  }}
                >
                  <X aria-hidden='true' className='h-3 w-3' />
                </button>
              </Badge>
            </li>
          ))}
        </ul>
      )}
      <ContactSearch
        inputId={inputId}
        chosen={value}
        disabled={disabled}
        onChoose={contact => {
          if (value.some(chosen => chosen.id === contact.id)) return;
          onChange([...value, contact]);
        }}
      />
      <FormDescription>
        Anyone this commitment involves. They are named on the task wherever it
        appears, and can be changed later.
      </FormDescription>
      <FormMessage />
    </FormItem>
  );
}
