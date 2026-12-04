import { render, screen } from '@testing-library/react';
import {
  Sortable,
  SortableContent,
  SortableItem,
} from '@/components/ui/sortable';
import { DragHandle } from '../DragHandle';

function renderHandle() {
  render(
    <Sortable value={['house']}>
      <SortableContent>
        <SortableItem value='house'>
          <DragHandle label='Reorder House' />
        </SortableItem>
      </SortableContent>
    </Sortable>
  );
  return screen.getByRole('button', { name: 'Reorder House' });
}

describe('DragHandle', () => {
  it('is a button named by what it moves, with its icon hidden', () => {
    const handle = renderHandle();

    expect(handle).toHaveAttribute('type', 'button');
    expect(handle.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });

  it('is a 44px target on phones that lets a swipe scroll the page', () => {
    const handle = renderHandle();

    expect(handle).toHaveClass('max-sm:size-11', 'touch-manipulation');
    expect(handle).not.toHaveClass('touch-none');
  });
});
