'use client';

import type { Control, FieldPathByValue, FieldValues } from 'react-hook-form';

import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';

export interface TaskTextFieldProps<TValues extends FieldValues> {
  readonly control: Control<TValues>;
  /** The form's text field: a string. */
  readonly name: FieldPathByValue<TValues, string>;
  readonly inputId: string;
  readonly placeholder: string;
  readonly disabled: boolean;
  readonly testId?: string;
  readonly className?: string;
}

/**
 * A task's text, "What needs doing": the first field of every create form,
 * as the form field `name`.
 */
export function TaskTextField<TValues extends FieldValues>({
  control,
  name,
  inputId,
  placeholder,
  disabled,
  testId,
  className,
}: TaskTextFieldProps<TValues>) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel htmlFor={inputId}>What needs doing</FormLabel>
          <FormControl>
            <Input
              {...field}
              id={inputId}
              autoComplete='off'
              placeholder={placeholder}
              disabled={disabled}
              className={className}
              {...(testId ? { 'data-testid': testId } : {})}
            />
          </FormControl>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}
