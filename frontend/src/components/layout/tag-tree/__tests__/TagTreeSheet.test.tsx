/**
 * @jest-environment jsdom
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { usePathname, useSearchParams } from 'next/navigation';
import {
  buildTagTree,
  type TagTreeAdapter,
  type TagTreeNode,
} from '@/lib/tags/buildTagTree';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import {
  TagTreeSheet,
  TagsSheetButton,
  type TagTreeState,
} from '../TagTreeSheet';
import type { TagTreeOptions } from '../TagTree';

jest.mock('next/navigation', () => ({
  usePathname: jest.fn(() => '/journals'),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUsePathname = usePathname as jest.MockedFunction<typeof usePathname>;
const mockUseSearchParams = useSearchParams as jest.MockedFunction<
  typeof useSearchParams
>;

interface FakeTag {
  readonly id: string;
  readonly name: string;
  readonly parentId: string | null;
}

const fakeTagView: TagTreeAdapter<FakeTag> = tag => tag;

const OPTIONS: TagTreeOptions<FakeTag> = {
  view: fakeTagView,
  basePath: '/journals',
  testIdPrefix: 'sheet-test-',
  ariaLabel: 'Test tags',
};

const TREE: TagTreeNode<FakeTag>[] = buildTagTree(
  [
    { id: 'club', name: 'Club', parentId: null },
    { id: 'trips', name: 'Trips', parentId: 'club' },
    { id: 'family', name: 'Family', parentId: null },
  ],
  fakeTagView
);

function CreateDialog({
  open,
  onOpenChange,
}: {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogTitle>Create Test Tag</DialogTitle>
      </DialogContent>
    </Dialog>
  );
}

function renderSheet(state: TagTreeState<FakeTag>) {
  return render(
    <TagTreeSheet
      trigger={<TagsSheetButton testId='test-tags-trigger' />}
      title='Test tags'
      description='Tap a tag to filter.'
      emptyLabel='No test tags yet.'
      errorLabel="Couldn't load test tags."
      createLabel='New tag'
      state={state}
      options={OPTIONS}
      renderCreateDialog={props => <CreateDialog {...props} />}
    />
  );
}

async function openSheet() {
  const user = userEvent.setup();
  await user.click(screen.getByRole('button', { name: 'Tags' }));
  return {
    user,
    sheet: await screen.findByRole('dialog', { name: 'Test tags' }),
  };
}

describe('TagTreeSheet', () => {
  beforeEach(() => {
    mockUsePathname.mockReturnValue('/journals');
    mockUseSearchParams.mockReturnValue(
      new URLSearchParams() as ReturnType<typeof useSearchParams>
    );
  });

  it('opens a sheet named by its title and described by its description', async () => {
    renderSheet({ status: 'ready', tree: TREE });

    const trigger = screen.getByRole('button', { name: 'Tags' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(trigger).toHaveAttribute('aria-haspopup', 'dialog');

    const { sheet } = await openSheet();

    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(sheet).toHaveAccessibleDescription('Tap a tag to filter.');
  });

  it('lists the roots and reveals a branch through its toggle', async () => {
    renderSheet({ status: 'ready', tree: TREE });
    const { user, sheet } = await openSheet();

    const tree = within(sheet).getByRole('list', { name: 'Test tags' });
    expect(within(tree).getByRole('link', { name: 'Club' })).toHaveAttribute(
      'href',
      '/journals?tag=club'
    );
    expect(within(tree).queryByRole('link', { name: 'Trips' })).toBeNull();

    await user.click(
      within(sheet).getByRole('button', { name: 'Expand Club' })
    );

    expect(within(sheet).getByRole('link', { name: 'Trips' })).toHaveAttribute(
      'href',
      '/journals?tag=trips'
    );
  });

  it('marks the tag being viewed as the current page', async () => {
    mockUseSearchParams.mockReturnValue(
      new URLSearchParams('tag=family') as ReturnType<typeof useSearchParams>
    );
    renderSheet({ status: 'ready', tree: TREE });
    const { sheet } = await openSheet();

    expect(within(sheet).getByRole('link', { name: 'Family' })).toHaveAttribute(
      'aria-current',
      'page'
    );
    expect(
      within(sheet).getByRole('link', { name: 'Club' })
    ).not.toHaveAttribute('aria-current');
  });

  it('closes when a tag is chosen and hands focus back to the trigger', async () => {
    renderSheet({ status: 'ready', tree: TREE });
    const { user, sheet } = await openSheet();

    await user.click(within(sheet).getByRole('link', { name: 'Family' }));

    expect(screen.queryByRole('dialog', { name: 'Test tags' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Tags' })).toHaveFocus();
  });

  it('closes on Close and on Escape', async () => {
    renderSheet({ status: 'ready', tree: TREE });
    const first = await openSheet();
    await first.user.click(
      within(first.sheet).getByRole('button', { name: 'Close' })
    );
    expect(screen.queryByRole('dialog', { name: 'Test tags' })).toBeNull();

    const second = await openSheet();
    await second.user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Test tags' })).toBeNull();
  });

  it('opens the create dialog over the sheet and keeps the sheet when it closes', async () => {
    renderSheet({ status: 'ready', tree: TREE });
    const { user, sheet } = await openSheet();

    await user.click(within(sheet).getByRole('button', { name: 'New tag' }));
    expect(
      await screen.findByRole('dialog', { name: 'Create Test Tag' })
    ).toBeInTheDocument();

    await user.keyboard('{Escape}');

    expect(
      screen.queryByRole('dialog', { name: 'Create Test Tag' })
    ).toBeNull();
    expect(
      screen.getByRole('dialog', { name: 'Test tags' })
    ).toBeInTheDocument();
  });

  it('shows that the tags are loading', async () => {
    renderSheet({ status: 'loading' });
    const { sheet } = await openSheet();

    expect(within(sheet).getByRole('status')).toHaveAttribute(
      'aria-busy',
      'true'
    );
    expect(within(sheet).queryByRole('list')).toBeNull();
  });

  it('says the tags could not load and retries on request', async () => {
    const retry = jest.fn();
    renderSheet({ status: 'error', retry });
    const { user, sheet } = await openSheet();

    expect(within(sheet).getByRole('alert')).toHaveTextContent(
      "Couldn't load test tags."
    );
    await user.click(within(sheet).getByRole('button', { name: 'Retry' }));

    expect(retry).toHaveBeenCalledTimes(1);
  });

  it('offers New tag when there are no tags yet', async () => {
    renderSheet({ status: 'ready', tree: [] });
    const { sheet } = await openSheet();

    expect(within(sheet).getByText('No test tags yet.')).toBeInTheDocument();
    expect(within(sheet).queryByRole('list')).toBeNull();
    expect(
      within(sheet).getByRole('button', { name: 'New tag' })
    ).toBeInTheDocument();
  });
});
