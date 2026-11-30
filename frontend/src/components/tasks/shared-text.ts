import { useEffect, useEffectEvent } from 'react';
import type {
  FieldPathByValue,
  FieldValues,
  PathValue,
  UseFormReturn,
} from 'react-hook-form';

/**
 * A form's text, held by a host that shows another form beside it — the New
 * dialog's two task destinations — so what was typed survives switching.
 * The form reports each edit through `onChange` and follows `value`.
 */
export interface SharedText {
  readonly value: string;
  readonly onChange: (text: string) => void;
}

/**
 * Follows `sharedText.value` into the form's text field `name`. The comparison
 * is what ends the loop between the two forms: a form's own edit comes back as
 * the value it already holds.
 */
export function useFollowSharedText<TValues extends FieldValues>(
  sharedText: SharedText | undefined,
  form: UseFormReturn<TValues>,
  name: FieldPathByValue<TValues, string>
): void {
  const value = sharedText?.value;
  const followValue = useEffectEvent((text: string) => {
    if (form.getValues(name) === text) return;
    // Re-validated only when the field already shows an error, read live
    // from the form: a stale message clears, and a fresh one never appears
    // on a form the user is not looking at.
    form.setValue(name, text as PathValue<TValues, typeof name>, {
      shouldValidate: Boolean(form.getFieldState(name).error),
    });
  });
  useEffect(() => {
    if (value !== undefined) followValue(value);
  }, [value]);
}
