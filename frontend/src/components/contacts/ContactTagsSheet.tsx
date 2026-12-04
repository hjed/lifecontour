'use client';

/**
 * The Contacts page's Tags control on a phone: the contact tag tree in a
 * bottom sheet, where the desktop has it in the sidebar. Each tag carries the
 * sidebar's management menu, which a touch opens by pressing and holding.
 */

import { useMemo, type ReactElement } from 'react';
import { useTags } from '@/lib/api/contacts';
import { buildTagTree, contactTagView } from '@/lib/tags/buildTagTree';
import {
  TagTreeSheet,
  type TagTreeOptions,
  type TagTreeSheetCreateDialogProps,
  type TagTreeState,
} from '@/components/layout/tag-tree';
import type { TagResource } from '@/types/contacts';
import { CreateTagDialog } from './CreateTagDialog';
import { TagContextMenu } from './TagContextMenu';

const CONTACT_TAG_TREE_OPTIONS: TagTreeOptions<TagResource> = {
  view: contactTagView,
  basePath: '/contacts',
  testIdPrefix: 'sheet-contact-',
  ariaLabel: 'Contact tags',
  wrapItem: (tag, row) => <TagContextMenu tag={tag}>{row}</TagContextMenu>,
};

function renderCreateDialog(
  props: TagTreeSheetCreateDialogProps
): ReactElement {
  return <CreateTagDialog {...props} />;
}

export function ContactTagsSheet() {
  const { data, isError, refetch } = useTags();

  const state = useMemo<TagTreeState<TagResource>>(() => {
    if (data) {
      return { status: 'ready', tree: buildTagTree(data.data, contactTagView) };
    }
    if (isError) {
      return { status: 'error', retry: () => void refetch() };
    }
    return { status: 'loading' };
  }, [data, isError, refetch]);

  return (
    <TagTreeSheet
      triggerLabel='Tags'
      triggerTestId='contacts-tags-trigger'
      title='Contact tags'
      description='Tap a tag to filter contacts. Press and hold to rename, move or delete it.'
      emptyLabel='No contact tags yet.'
      errorLabel="Couldn't load contact tags."
      createLabel='New tag'
      state={state}
      options={CONTACT_TAG_TREE_OPTIONS}
      renderCreateDialog={renderCreateDialog}
    />
  );
}
