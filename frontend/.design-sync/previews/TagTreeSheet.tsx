import { useEffect, useRef } from 'react';
import { TagTreeSheet, TagsSheetButton } from 'lifecontour-frontend';

interface PreviewTag {
  readonly id: string;
  readonly name: string;
  readonly parentId: string | null;
}

interface PreviewNode {
  readonly tag: PreviewTag;
  readonly children: PreviewNode[];
}

const node = (
  id: string,
  name: string,
  parentId: string | null = null,
  children: PreviewNode[] = []
): PreviewNode => ({ tag: { id, name, parentId }, children });

const TREE = [
  node('club', 'Club', null, [
    node('committee', 'Committee', 'club'),
    node('trips', 'Trips', 'club'),
  ]),
  node('family', 'Family'),
  node('house', 'House'),
  node('work', 'Work'),
];

/**
 * The Journals tab's Tags control on a phone, with its sheet open. The open
 * state is private to the component, so the card clicks the real trigger on
 * mount, as the `MobileSidebar` card does.
 */
export function Default() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current
      ?.querySelector<HTMLElement>('[aria-haspopup="dialog"]')
      ?.click();
  }, []);

  return (
    <div ref={ref} className='p-4'>
      <TagTreeSheet<PreviewTag>
        trigger={<TagsSheetButton testId='preview-tags-trigger' />}
        title='Journal tags'
        description='Tap a tag to filter journals. Press and hold to rename, move or delete it.'
        emptyLabel='No journal tags yet.'
        errorLabel="Couldn't load journal tags."
        createLabel='New tag'
        state={{ status: 'ready', tree: TREE }}
        options={{
          view: previewTag => previewTag,
          basePath: '/journals',
          testIdPrefix: 'preview-',
          ariaLabel: 'Journal tags',
        }}
        renderCreateDialog={() => null}
      />
    </div>
  );
}
