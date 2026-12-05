'use client';

/**
 * A section's tag tree on a phone: a trigger (the section page's Tags button,
 * or a More page row) that opens the tree in a bottom sheet, with a New tag
 * button beneath it.
 *
 * Generic over the tag namespace, so each section (journals, contacts) binds
 * its own tags, links, labels and create dialog. Choosing a tag closes the
 * sheet; the create dialog opens over it and leaves it open when it closes.
 */

import {
  useState,
  type ComponentProps,
  type ReactElement,
  type ReactNode,
} from 'react';
import { Plus, Tag, XIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import type { TagTreeNode } from '@/lib/tags/buildTagTree';
import { useActiveLinkCheck } from '../useActiveLinkCheck';
import { TagTree, type TagTreeOptions } from './TagTree';

/** Where the namespace's tags are: still loading, failed, or ready to show. */
export type TagTreeState<T> =
  | { readonly status: 'loading' }
  | { readonly status: 'error'; readonly retry: () => void }
  | { readonly status: 'ready'; readonly tree: TagTreeNode<T>[] };

/** Props the sheet passes to the namespace's create-tag dialog. */
export interface TagTreeSheetCreateDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
}

export interface TagTreeSheetProps<T> {
  /** Opens the sheet; it receives the trigger's props, so it must spread them. */
  readonly trigger: ReactElement;
  readonly title: string;
  readonly description: string;
  readonly emptyLabel: string;
  readonly errorLabel: string;
  readonly createLabel: string;
  readonly state: TagTreeState<T>;
  readonly options: TagTreeOptions<T>;
  readonly renderCreateDialog: (
    props: TagTreeSheetCreateDialogProps
  ) => ReactNode;
}

export function TagTreeSheet<T>({
  trigger,
  title,
  description,
  emptyLabel,
  errorLabel,
  createLabel,
  state,
  options,
  renderCreateDialog,
}: TagTreeSheetProps<T>) {
  const [open, setOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>{trigger}</SheetTrigger>
      <SheetContent
        side='bottom'
        showCloseButton={false}
        className='max-h-[85dvh] gap-3 rounded-t-2xl pt-2 pr-[max(1rem,env(safe-area-inset-right))] pb-[max(1rem,env(safe-area-inset-bottom))] pl-[max(1rem,env(safe-area-inset-left))]'
      >
        <div className='flex items-start gap-2'>
          <div className='min-w-0 flex-1 pt-2'>
            <SheetTitle className='text-lg font-semibold'>{title}</SheetTitle>
            <SheetDescription>{description}</SheetDescription>
          </div>
          <SheetClose asChild>
            <Button variant='ghost' size='icon' className='size-11 shrink-0'>
              <XIcon aria-hidden='true' />
              <span className='sr-only'>Close</span>
            </Button>
          </SheetClose>
        </div>

        <div className='min-h-0 overflow-y-auto'>
          <TagTreeSheetBody
            state={state}
            options={options}
            emptyLabel={emptyLabel}
            errorLabel={errorLabel}
            onNavigate={() => setOpen(false)}
          />
        </div>

        <Button
          variant='outline'
          className='min-h-12 gap-2 border-dashed'
          onClick={() => setIsCreating(true)}
        >
          <Plus className='h-4 w-4' aria-hidden='true' />
          {createLabel}
        </Button>
        {renderCreateDialog({ open: isCreating, onOpenChange: setIsCreating })}
      </SheetContent>
    </Sheet>
  );
}

interface TagsSheetButtonProps extends ComponentProps<typeof Button> {
  /** Test id of the button, which the open sheet hides from the a11y tree. */
  readonly testId: string;
}

/** A section page's Tags control, the sheet's usual trigger. */
export function TagsSheetButton({ testId, ...props }: TagsSheetButtonProps) {
  return (
    <Button
      variant='outline'
      className='min-h-11 gap-2'
      data-testid={testId}
      {...props}
    >
      <Tag className='h-4 w-4' aria-hidden='true' />
      Tags
    </Button>
  );
}

function TagTreeSheetBody<T>({
  state,
  options,
  emptyLabel,
  errorLabel,
  onNavigate,
}: {
  readonly state: TagTreeState<T>;
  readonly options: TagTreeOptions<T>;
  readonly emptyLabel: string;
  readonly errorLabel: string;
  readonly onNavigate: () => void;
}) {
  const isActiveLink = useActiveLinkCheck();

  switch (state.status) {
    case 'loading':
      return (
        <div role='status' aria-busy='true' className='space-y-2'>
          <span className='sr-only'>Loading tags</span>
          <Skeleton className='h-11 w-full' />
          <Skeleton className='h-11 w-3/4' />
          <Skeleton className='h-11 w-2/3' />
        </div>
      );
    case 'error':
      return (
        <div role='alert' className='flex items-center gap-3'>
          <p className='text-muted-foreground flex-1'>{errorLabel}</p>
          <Button variant='outline' className='min-h-11' onClick={state.retry}>
            Retry
          </Button>
        </div>
      );
    case 'ready':
      if (state.tree.length === 0) {
        return <p className='text-muted-foreground py-2'>{emptyLabel}</p>;
      }
      return (
        <TagTree
          tree={state.tree}
          options={options}
          isActiveLink={isActiveLink}
          onNavigate={onNavigate}
        />
      );
  }
}
