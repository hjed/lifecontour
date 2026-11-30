import { Button } from '@/components/ui/button';
import { DialogFooter } from '@/components/ui/dialog';

export interface TaskFormFooterProps {
  readonly onCancel: () => void;
  /** A save is running: both buttons refuse. */
  readonly busy: boolean;
  /** Create refuses as well, as when the form cannot be sent yet. */
  readonly submitDisabled?: boolean;
  /** Test ids for the two buttons, where a suite still relies on them. */
  readonly testIds?: { readonly cancel: string; readonly submit: string };
}

/**
 * A task create form's Cancel and Create task buttons. `DialogFooter` is a
 * plain flex row needing no dialog around it. Full touch targets on phones,
 * where the New sheet shows it.
 */
export function TaskFormFooter({
  onCancel,
  busy,
  submitDisabled = false,
  testIds,
}: TaskFormFooterProps) {
  return (
    <DialogFooter>
      <Button
        type='button'
        variant='outline'
        onClick={onCancel}
        disabled={busy}
        className='min-h-11 md:min-h-9'
        data-testid={testIds?.cancel}
      >
        Cancel
      </Button>
      <Button
        type='submit'
        disabled={busy || submitDisabled}
        className='min-h-11 md:min-h-9'
        data-testid={testIds?.submit}
      >
        Create task
      </Button>
    </DialogFooter>
  );
}
