/**
 * @jest-environment jsdom
 */

import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import type { TaskIcon } from '@/types/task-icons';

import { TaskFlagIconFields } from '../TaskFlagIconFields';

function Harness({
  initialFlagged = false,
  initialIcon = null,
  disabled = false,
}: {
  readonly initialFlagged?: boolean;
  readonly initialIcon?: TaskIcon | null;
  readonly disabled?: boolean;
}) {
  const [flagged, setFlagged] = useState(initialFlagged);
  const [icon, setIcon] = useState<TaskIcon | null>(initialIcon);
  return (
    <>
      <TaskFlagIconFields
        flagged={flagged}
        onFlaggedChange={setFlagged}
        icon={icon}
        onIconChange={setIcon}
        disabled={disabled}
      />
      <output data-testid='state'>{`${flagged}:${icon ?? 'none'}`}</output>
    </>
  );
}

const state = () => screen.getByTestId('state');

describe('TaskFlagIconFields', () => {
  it('flags and unflags the task with a pressed toggle', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const flag = screen.getByRole('button', { name: 'Flag' });
    expect(flag).toHaveAttribute('aria-pressed', 'false');

    await user.click(flag);
    expect(flag).toHaveAttribute('aria-pressed', 'true');
    expect(state()).toHaveTextContent('true:none');

    await user.click(flag);
    expect(state()).toHaveTextContent('false:none');
  });

  it('chooses an icon from the picker it opens, and names it', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('button', { name: 'Icon' }));
    await user.click(screen.getByRole('radio', { name: 'Luggage' }));

    expect(state()).toHaveTextContent('false:luggage');
    expect(
      screen.getByRole('button', { name: 'Icon: Luggage' })
    ).toBeInTheDocument();
  });

  it('clears the icon with No icon', async () => {
    const user = userEvent.setup();
    render(<Harness initialIcon='luggage' />);

    await user.click(screen.getByRole('button', { name: 'Icon: Luggage' }));
    await user.click(screen.getByRole('radio', { name: 'No icon' }));

    expect(state()).toHaveTextContent('false:none');
    expect(screen.getByRole('button', { name: 'Icon' })).toBeInTheDocument();
  });

  it('refuses changes while disabled', () => {
    render(<Harness disabled />);

    expect(screen.getByRole('button', { name: 'Flag' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Icon' })).toBeDisabled();
  });

  it('locks the icon picker when the form locks while it is open', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Harness />);

    await user.click(screen.getByRole('button', { name: 'Icon' }));
    rerender(<Harness disabled />);

    expect(screen.getByRole('radio', { name: 'Luggage' })).toBeDisabled();
  });

  it('meets the 44px touch target on phones', () => {
    render(<Harness />);

    expect(screen.getByRole('button', { name: 'Flag' })).toHaveClass(
      'min-h-11'
    );
    expect(screen.getByRole('button', { name: 'Icon' })).toHaveClass(
      'min-h-11'
    );
  });
});
