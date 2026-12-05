'use client';

/**
 * The Contacts page's Tags control on a phone: the contact tag tree in a
 * bottom sheet, where the desktop has it in the sidebar. Each tag carries the
 * sidebar's management menu, which a touch opens by pressing and holding.
 */

import type { ReactElement } from 'react';
import { useTags } from '@/lib/api/contacts';
import { contactTagView } from '@/lib/tags/buildTagTree';
import {
  TagTreeSheet,
  TagsSheetButton,
  type TagTreeOptions,
  type TagTreeSheetCreateDialogProps,
  useTagTreeState,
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

interface ContactTagsSheetProps {
  /** Opens the sheet; defaults to the section page's Tags button. */
  readonly trigger?: ReactElement;
}

export function ContactTagsSheet({
  trigger = <TagsSheetButton testId='contacts-tags-trigger' />,
}: ContactTagsSheetProps) {
  const state = useTagTreeState(useTags(), contactTagView);

  return (
    <TagTreeSheet
      trigger={trigger}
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
