/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BookOpen, ListTodo } from 'lucide-react';

import { SegmentedSwitch } from '../segmented-switch';

type Destination = 'list' | 'journal';

const options = [
  { value: 'list', label: 'On a list', icon: ListTodo, controls: 'list-panel' },
  { value: 'journal', label: 'In a journal', icon: BookOpen },
] as const;

function renderSwitch(
  props: Partial<{
    value: Destination;
    locked: boolean;
    onChange: (value: Destination) => void;
  }> = {}
) {
  const onChange = props.onChange ?? jest.fn();
  render(
    <SegmentedSwitch<Destination>
      label='Where does it live?'
      options={options}
      value={props.value ?? 'list'}
      onChange={onChange}
      locked={props.locked ?? false}
    />
  );
  return { onChange };
}

describe('SegmentedSwitch', () => {
  it('is a named group of buttons, one pressed', () => {
    renderSwitch();

    const group = screen.getByRole('group', { name: 'Where does it live?' });
    expect(group).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'On a list' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    expect(
      screen.getByRole('button', { name: 'In a journal' })
    ).toHaveAttribute('aria-pressed', 'false');
  });

  it('can be named by a visible label', () => {
    render(
      <>
        <span id='due-label'>Due (optional)</span>
        <SegmentedSwitch<Destination>
          labelledBy='due-label'
          options={options}
          value='list'
          onChange={jest.fn()}
        />
      </>
    );

    expect(
      screen.getByRole('group', { name: 'Due (optional)' })
    ).toBeInTheDocument();
  });

  it('names the panel an option controls', () => {
    renderSwitch();

    expect(screen.getByRole('button', { name: 'On a list' })).toHaveAttribute(
      'aria-controls',
      'list-panel'
    );
    expect(
      screen.getByRole('button', { name: 'In a journal' })
    ).not.toHaveAttribute('aria-controls');
  });

  it('reports the option chosen', async () => {
    const user = userEvent.setup();
    const { onChange } = renderSwitch();

    await user.click(screen.getByRole('button', { name: 'In a journal' }));

    expect(onChange).toHaveBeenCalledWith('journal');
  });

  it('keeps the pressed option and refuses the others while locked', async () => {
    const user = userEvent.setup();
    const { onChange } = renderSwitch({ locked: true });

    expect(screen.getByRole('button', { name: 'On a list' })).toBeEnabled();
    const other = screen.getByRole('button', { name: 'In a journal' });
    expect(other).toBeDisabled();

    await user.click(other);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('meets the 44px touch target on phones', () => {
    renderSwitch();

    for (const button of screen.getAllByRole('button')) {
      expect(button).toHaveClass('min-h-11');
    }
  });
});
