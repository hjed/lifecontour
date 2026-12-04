'use client';

import React, { useRef, useState } from 'react';
import { TagResource } from '@/types/contacts';
import { TagManagementDialog } from './TagManagementDialog';
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuTrigger,
} from '@/components/ui/context-menu';
import { Pencil } from 'lucide-react';

/** The tag's own link in its row, where focus belongs after the dialog. */
function rowLink(row: HTMLElement | null): HTMLElement | null {
  return row?.querySelector<HTMLElement>('a[href]') ?? null;
}

export interface TagContextMenuProps {
  readonly children: React.ReactNode;
  readonly tag: TagResource;
}

export function TagContextMenu({ children, tag }: TagContextMenuProps) {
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

      {/* We unmount/mount cautiously or just rely on open prop.
          Given it's a dialog with internal State for Form, we just keep it mounted
          and let the open prop control visibility. */}
      <TagManagementDialog
        open={showEditDialog}
        onOpenChange={setShowEditDialog}
        returnFocusTo={() => rowLink(rowRef.current)}
        tag={tag}
      />
    </>
  );
}
