'use client';

/**
 * The Journals page's Tags control on a phone: the journal tag tree in a
 * bottom sheet, where the desktop has it in the sidebar. Each tag carries the
 * sidebar's management menu, which a touch opens by pressing and holding.
 */

import { useMemo, type ReactElement } from 'react';
import { useJournalTags } from '@/lib/api/journals';
import { buildTagTree, journalTagView } from '@/lib/tags/buildTagTree';
import {
  TagTreeSheet,
  type TagTreeOptions,
  type TagTreeSheetCreateDialogProps,
  type TagTreeState,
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

export function JournalTagsSheet() {
  const { data, isError, refetch } = useJournalTags();

  const state = useMemo<TagTreeState<JournalTag>>(() => {
    if (data) {
      return { status: 'ready', tree: buildTagTree(data.data, journalTagView) };
    }
    if (isError) {
      return { status: 'error', retry: () => void refetch() };
    }
    return { status: 'loading' };
  }, [data, isError, refetch]);

  return (
    <TagTreeSheet
      triggerLabel='Tags'
      triggerTestId='journal-tags-trigger'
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
