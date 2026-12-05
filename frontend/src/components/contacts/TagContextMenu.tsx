'use client';

import React from 'react';
import { TagResource } from '@/types/contacts';
import { TagRowContextMenu } from '@/components/shared/TagRowContextMenu';
import { TagManagementDialog } from './TagManagementDialog';

export interface TagContextMenuProps {
  readonly children: React.ReactNode;
  readonly tag: TagResource;
}

/** A contact tag's row with its management menu (Edit Tag). */
export function TagContextMenu({ children, tag }: TagContextMenuProps) {
  return (
    <TagRowContextMenu tag={tag} EditDialog={TagManagementDialog}>
      {children}
    </TagRowContextMenu>
  );
}
