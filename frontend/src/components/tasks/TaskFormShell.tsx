'use client';

import type { ReactNode } from 'react';
import type {
  FieldValues,
  SubmitErrorHandler,
  SubmitHandler,
  UseFormReturn,
} from 'react-hook-form';

import { Form } from '@/components/ui/form';

export interface TaskFormShellProps<TValues extends FieldValues> {
  readonly form: UseFormReturn<TValues>;
  readonly onSubmit: SubmitHandler<TValues>;
  /** The schema refused the values; nothing was sent. */
  readonly onInvalid?: SubmitErrorHandler<TValues>;
  /** A save is running: announced on the form as `aria-busy`. */
  readonly busy: boolean;
  readonly children: ReactNode;
}

/**
 * The `<form>` around a task create form's fields: the form context, its
 * validated submit, and the browser's own validation turned off so the
 * schema's messages are the only ones shown.
 */
export function TaskFormShell<TValues extends FieldValues>({
  form,
  onSubmit,
  onInvalid,
  busy,
  children,
}: TaskFormShellProps<TValues>) {
  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit(onSubmit, onInvalid)}
        className='space-y-4'
        aria-busy={busy}
        noValidate
      >
        {children}
      </form>
    </Form>
  );
}
