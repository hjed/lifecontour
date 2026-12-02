'use client';

import { useEffect, useId, useRef, type KeyboardEvent } from 'react';
import { Check, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useInlineEdit } from '@/hooks/useInlineEdit';
import { useTaskWriteInFlight, useUpdateTask } from '@/lib/api/tasks';
import { cn } from '@/lib/utils';
import { TaskStatus, type ListTaskReadResource } from '@/types/tasks';

interface TaskRowTextProps {
  readonly task: ListTaskReadResource;
}

const requireText = (value: string) =>
  value.trim() === '' ? 'Say what needs doing.' : null;

/**
 * A list task's text, edited in place.
 *
 * The text shown is always the cached task's, which the update patches
 * optimistically and puts back if it fails. Focus goes back to the text when
 * the editor closes, and to the editor when a failed save reopens it. While a
 * write holds the task the text stays focusable but will not open, so focus
 * can return to it while its own save is out, and an open editor will not
 * save: the other write's rollback would put the old text back over it.
 */
export function TaskRowText({ task }: TaskRowTextProps) {
  const { text } = task.attributes;
  const update = useUpdateTask();
  const writing = useTaskWriteInFlight(task.id);
  const errorId = useId();
  const view = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);

  const save = async (value: string) => {
    const trimmed = value.trim();
    if (trimmed === text) return;
    await update.mutateAsync({ taskId: task.id, text: trimmed });
  };

  const edit = useInlineEdit(text, save, requireText, {
    showErrorToast: false,
  });
  const { isEditing } = edit;

  const wasEditing = useRef(false);
  useEffect(() => {
    if (isEditing) {
      input.current?.focus();
      input.current?.select();
    } else if (wasEditing.current) {
      const active = document.activeElement;
      if (active === null || active === document.body) view.current?.focus();
    }
    wasEditing.current = isEditing;
  }, [isEditing]);

  const open = () => {
    if (writing) return;
    edit.startEdit();
    edit.setValue(text);
  };

  const commit = () => {
    if (writing) return;
    void edit.saveEdit();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter' && writing) {
      event.preventDefault();
      return;
    }
    void edit.handleKeyDown(event);
  };

  if (isEditing) {
    return (
      <div className='flex min-w-0 flex-col gap-1'>
        <div className='flex min-w-0 items-center gap-1'>
          <Input
            ref={input}
            aria-label='Task text'
            value={edit.value}
            onChange={event => edit.setValue(event.target.value)}
            onKeyDown={onKeyDown}
            aria-invalid={edit.error !== null}
            aria-describedby={edit.error === null ? undefined : errorId}
            autoComplete='off'
            className='min-w-0 flex-1 max-sm:h-11'
          />
          <Button
            type='button'
            variant='ghost'
            size='icon'
            aria-label='Save'
            aria-disabled={writing || undefined}
            onClick={commit}
            className='shrink-0 max-sm:size-11'
          >
            <Check aria-hidden='true' />
          </Button>
          <Button
            type='button'
            variant='ghost'
            size='icon'
            aria-label='Cancel'
            onClick={edit.cancelEdit}
            className='shrink-0 max-sm:size-11'
          >
            <X aria-hidden='true' />
          </Button>
        </div>
        {edit.error !== null && (
          <p id={errorId} role='alert' className='text-destructive text-sm'>
            {edit.error}
          </p>
        )}
      </div>
    );
  }

  return (
    <button
      ref={view}
      type='button'
      onClick={open}
      aria-disabled={writing || undefined}
      className='focus-visible:ring-ring/50 w-full cursor-text rounded-sm text-left wrap-anywhere outline-none focus-visible:ring-3 max-sm:min-h-11'
    >
      <span className='sr-only'>Edit: </span>
      <TaskTextSpan task={task} />
    </button>
  );
}

function TaskTextSpan({ task }: TaskRowTextProps) {
  const { text, status } = task.attributes;
  return (
    <span
      data-testid='task-row-text'
      className={cn(
        status !== TaskStatus.NOT_DONE && 'text-muted-foreground line-through'
      )}
    >
      {text}
    </span>
  );
}

/** A list task's text where it cannot be edited: on an archived list. */
export function TaskRowPlainText({ task }: TaskRowTextProps) {
  return (
    <p className='wrap-anywhere'>
      <TaskTextSpan task={task} />
    </p>
  );
}
