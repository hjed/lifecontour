/**
 * @jest-environment jsdom
 */

import { useRef } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useFocusAfterRead } from '../useFocusAfterRead';
import type { RowFocus } from '../useRowFocusHandOff';

const LIST_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-list-id',
  target: 'button',
};

interface Row {
  readonly id: string;
  readonly disabled?: boolean;
}

interface PagedRowsProps {
  readonly rows: readonly Row[];
  readonly reading: boolean;
  readonly onShowMore: () => void;
}

function PagedRows({ rows, reading, onShowMore }: PagedRowsProps) {
  const list = useRef<HTMLUListElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusAfterRead = useFocusAfterRead(
    rows,
    reading,
    list,
    heading,
    LIST_ROW_FOCUS
  );
  return (
    <section>
      <h2 ref={heading} tabIndex={-1}>
        Lists
      </h2>
      <ul ref={list}>
        {rows.map(row => (
          <li key={row.id} data-list-id={row.id}>
            <button type='button' disabled={row.disabled}>
              Unarchive {row.id}
            </button>
          </li>
        ))}
      </ul>
      {!reading && rows.length < 2 && (
        <button
          type='button'
          onClick={event => {
            focusAfterRead(
              event.currentTarget,
              rows[rows.length - 1]?.id ?? null
            );
            onShowMore();
          }}
        >
          Show more
        </button>
      )}
    </section>
  );
}

async function showMoreThenLoad(second: Row): Promise<void> {
  const { rerender } = render(
    <PagedRows rows={[{ id: '1' }]} reading={false} onShowMore={() => {}} />
  );
  await userEvent.click(screen.getByRole('button', { name: 'Show more' }));
  rerender(<PagedRows rows={[{ id: '1' }]} reading onShowMore={() => {}} />);
  rerender(
    <PagedRows
      rows={[{ id: '1' }, second]}
      reading={false}
      onShowMore={() => {}}
    />
  );
}

describe('useFocusAfterRead with its own row target', () => {
  it('moves focus to the first row the read brought', async () => {
    await showMoreThenLoad({ id: '2' });

    expect(screen.getByRole('button', { name: 'Unarchive 2' })).toHaveFocus();
  });

  it('falls back when that row cannot take focus', async () => {
    await showMoreThenLoad({ id: '2', disabled: true });

    expect(screen.getByRole('heading', { name: 'Lists' })).toHaveFocus();
  });
});
