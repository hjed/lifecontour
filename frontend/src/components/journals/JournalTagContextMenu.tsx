/**
 * JournalTagContextMenu — wraps a journal tag row with its management menu,
 * as the contacts `TagContextMenu` does for contact tags.
 */

'use client';

import React from 'react';
import { TagRowContextMenu } from '@/components/shared/TagRowContextMenu';
import { JournalTagManagementDialog } from './JournalTagManagementDialog';
import type { JournalTag } from '@/types/journals';

export interface JournalTagContextMenuProps {
  readonly children: React.ReactNode;
  readonly tag: JournalTag;
}

export function JournalTagContextMenu({
  children,
  tag,
}: JournalTagContextMenuProps) {
  return (
    <TagRowContextMenu tag={tag} EditDialog={JournalTagManagementDialog}>
      {children}
    </TagRowContextMenu>
  );
}
