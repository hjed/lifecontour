/**
 * TagRowContextMenu — wraps a tag's row in the sidebar or a phone Tags sheet
 * with its management menu, whose Edit Tag item opens the namespace's edit
 * dialog for the tag.
 *
 * The wrapped row contains the focusable tag link, so the browser's keyboard
 * context-menu key reaches the trigger too, and a touch opens it by pressing
 * and holding.
 */

'use client';

import React, { useRef, useState, type ComponentType } from 'react';
import { Pencil } from 'lucide-react';
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuTrigger,
} from '@/components/ui/context-menu';

/** Props the menu passes to the namespace's edit dialog. */
export interface TagEditDialogProps<T> {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  /** The tag's own link in its row, where focus belongs after the dialog. */
  readonly returnFocusTo: () => HTMLElement | null;
  readonly tag: T;
}

export interface TagRowContextMenuProps<T> {
  readonly children: React.ReactNode;
  readonly tag: T;
  readonly EditDialog: ComponentType<TagEditDialogProps<T>>;
}

function rowLink(row: HTMLElement | null): HTMLElement | null {
  return row?.querySelector<HTMLElement>('a[href]') ?? null;
}

export function TagRowContextMenu<T>({
  children,
  tag,
  EditDialog,
}: TagRowContextMenuProps<T>) {
  const [showEditDialog, setShowEditDialog] = useState(false);
  const rowRef = useRef<HTMLElement>(null);

  return (
    <>
      <ContextMenu>
        <ContextMenuTrigger asChild ref={rowRef}>
          {children}
        </ContextMenuTrigger>
        <ContextMenuContent className='w-48'>
          <ContextMenuItem
            className='max-md:min-h-11'
            onSelect={() => setShowEditDialog(true)}
          >
            <Pencil className='mr-2 h-4 w-4' aria-hidden='true' />
            Edit Tag
          </ContextMenuItem>
        </ContextMenuContent>
      </ContextMenu>

      {/* Kept mounted so the dialog's open prop drives visibility. */}
      <EditDialog
        open={showEditDialog}
        onOpenChange={setShowEditDialog}
        returnFocusTo={() => rowLink(rowRef.current)}
        tag={tag}
      />
    </>
  );
}
