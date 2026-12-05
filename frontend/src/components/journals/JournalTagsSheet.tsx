'use client';

/**
 * The Journals page's Tags control on a phone: the journal tag tree in a
 * bottom sheet, where the desktop has it in the sidebar. Each tag carries the
 * sidebar's management menu, which a touch opens by pressing and holding.
 */

import type { ReactElement } from 'react';
import { useJournalTags } from '@/lib/api/journals';
import { journalTagView } from '@/lib/tags/buildTagTree';
import {
  TagTreeSheet,
  TagsSheetButton,
  type TagTreeOptions,
  type TagTreeSheetCreateDialogProps,
  useTagTreeState,
} from '@/components/layout/tag-tree';
import type { JournalTag } from '@/types/journals';
import { JournalCreateTagDialog } from './JournalCreateTagDialog';
import { JournalTagContextMenu } from './JournalTagContextMenu';

const JOURNAL_TAG_TREE_OPTIONS: TagTreeOptions<JournalTag> = {
  view: journalTagView,
  basePath: '/journals',
  testIdPrefix: 'sheet-journal-',
  ariaLabel: 'Journal tags',
  wrapItem: (tag, row) => (
    <JournalTagContextMenu tag={tag}>{row}</JournalTagContextMenu>
  ),
};

function renderCreateDialog(
  props: TagTreeSheetCreateDialogProps
): ReactElement {
  return <JournalCreateTagDialog {...props} />;
}

interface JournalTagsSheetProps {
  /** Opens the sheet; defaults to the section page's Tags button. */
  readonly trigger?: ReactElement;
}

export function JournalTagsSheet({
  trigger = <TagsSheetButton testId='journal-tags-trigger' />,
}: JournalTagsSheetProps) {
  const state = useTagTreeState(useJournalTags(), journalTagView);

  return (
    <TagTreeSheet
      trigger={trigger}
      title='Journal tags'
      description='Tap a tag to filter journals. Press and hold to rename, move or delete it.'
      emptyLabel='No journal tags yet.'
      errorLabel="Couldn't load journal tags."
      createLabel='New tag'
      state={state}
      options={JOURNAL_TAG_TREE_OPTIONS}
      renderCreateDialog={renderCreateDialog}
    />
  );
}
