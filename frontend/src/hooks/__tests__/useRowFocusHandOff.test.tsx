/**
 * @jest-environment jsdom
 */

import { useRef } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useRowFocusHandOff, type RowFocus } from '../useRowFocusHandOff';

/** Rows that hand focus to their own button, named by the list's id. */
const LIST_ROW_FOCUS: RowFocus = {
  idAttribute: 'data-list-id',
  target: 'button',
};

interface Row {
  readonly id: string;
  readonly disabled?: boolean;
}

function Rows({ rows }: { readonly rows: readonly Row[] }) {
  const list = useRef<HTMLUListElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { onFocus, onBlur } = useRowFocusHandOff(
    rows,
    list,
    heading,
    LIST_ROW_FOCUS
  );
  return (
    <section onFocus={onFocus} onBlur={onBlur}>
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
    </section>
  );
}

const button = (id: string) =>
  screen.getByRole('button', { name: `Unarchive ${id}` });

describe('useRowFocusHandOff with its own row target', () => {
  it('hands focus to the next row’s target when the focused row leaves', async () => {
    const { rerender } = render(<Rows rows={[{ id: '1' }, { id: '2' }]} />);
    await userEvent.click(button('1'));

    rerender(<Rows rows={[{ id: '2' }]} />);

    expect(button('2')).toHaveFocus();
  });

  it('falls back when the row it would go to cannot take focus', async () => {
    const { rerender } = render(
      <Rows rows={[{ id: '1' }, { id: '2', disabled: true }]} />
    );
    await userEvent.click(button('1'));

    rerender(<Rows rows={[{ id: '2', disabled: true }]} />);

    expect(screen.getByRole('heading', { name: 'Lists' })).toHaveFocus();
  });

  it('still hands focus on when the window lost focus while the row was leaving', async () => {
    const { rerender } = render(<Rows rows={[{ id: '1' }, { id: '2' }]} />);
    await userEvent.click(button('1'));

    fireEvent.focusOut(button('1'), { relatedTarget: null });
    rerender(<Rows rows={[{ id: '2' }]} />);

    expect(button('2')).toHaveFocus();
  });
});
