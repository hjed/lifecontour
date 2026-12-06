/**
 * @jest-environment jsdom
 */

import { useRef, useState, type ComponentType, type ReactNode } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetTitle,
} from '@/components/ui/sheet';
import { useReturnFocus } from '../useReturnFocus';

interface RootProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly children: ReactNode;
}

interface ContentProps {
  readonly onCloseAutoFocus: (event: Event) => void;
  readonly children: ReactNode;
}

interface Primitive {
  readonly name: string;
  readonly slot: string;
  readonly Root: ComponentType<RootProps>;
  readonly Content: ComponentType<ContentProps>;
  readonly Title: ComponentType<{ readonly children: ReactNode }>;
  readonly Description: ComponentType<{ readonly children: ReactNode }>;
  readonly Done: ComponentType<{ readonly children: ReactNode }>;
}

const DIALOG: Primitive = {
  name: 'Dialog',
  slot: 'dialog-content',
  Root: Dialog,
  Content: DialogContent,
  Title: DialogTitle,
  Description: DialogDescription,
  Done: DialogClose,
};

const PRIMITIVES: readonly Primitive[] = [
  DIALOG,
  {
    name: 'Sheet',
    slot: 'sheet-content',
    Root: Sheet,
    Content: SheetContent,
    Title: SheetTitle,
    Description: SheetDescription,
    Done: SheetClose,
  },
  {
    name: 'AlertDialog',
    slot: 'alert-dialog-content',
    Root: AlertDialog,
    Content: AlertDialogContent,
    Title: AlertDialogTitle,
    Description: AlertDialogDescription,
    Done: AlertDialogCancel,
  },
];

interface HarnessProps {
  readonly primitive?: Primitive;
  readonly withFallback?: boolean;
  readonly startOpen?: boolean;
}

interface PanelProps {
  readonly primitive: Primitive;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly openings: number;
  readonly fallback: (() => HTMLElement | null) | undefined;
  readonly onRemoveOpener: () => void;
  readonly onDisableOpener: () => void;
  readonly onRemovePanel: () => void;
}

function Panel({
  primitive: { Root, Content, Title, Description, Done },
  open,
  onOpenChange,
  openings,
  fallback,
  onRemoveOpener,
  onDisableOpener,
  onRemovePanel,
}: PanelProps) {
  const returnFocus = useReturnFocus(open, fallback);
  return (
    <Root open={open} onOpenChange={onOpenChange}>
      <Content key={openings} onCloseAutoFocus={returnFocus}>
        <Title>Panel</Title>
        <Description>A panel with no trigger.</Description>
        <button type='button' onClick={onRemoveOpener}>
          Remove opener
        </button>
        <button type='button' onClick={onDisableOpener}>
          Disable opener
        </button>
        <button type='button' onClick={onRemovePanel}>
          Remove panel
        </button>
        <Done>Done</Done>
      </Content>
    </Root>
  );
}

function Harness({
  primitive = DIALOG,
  withFallback = true,
  startOpen = false,
}: HarnessProps) {
  const [open, setOpen] = useState(startOpen);
  const [openings, setOpenings] = useState(0);
  const [openerShown, setOpenerShown] = useState(true);
  const [openerDisabled, setOpenerDisabled] = useState(false);
  const [panelShown, setPanelShown] = useState(true);
  const fallback = useRef<HTMLButtonElement>(null);

  const openPanel = () => {
    setOpenings(count => count + 1);
    setOpen(true);
  };

  return (
    <>
      {openerShown && (
        <button type='button' onClick={openPanel} disabled={openerDisabled}>
          Opener
        </button>
      )}
      <button type='button' ref={fallback}>
        Fallback
      </button>
      <button type='button'>Elsewhere</button>
      <p>Plain text</p>
      {panelShown && (
        <Panel
          primitive={primitive}
          open={open}
          onOpenChange={setOpen}
          openings={openings}
          fallback={withFallback ? () => fallback.current : undefined}
          onRemoveOpener={() => setOpenerShown(false)}
          onDisableOpener={() => setOpenerDisabled(true)}
          onRemovePanel={() => setPanelShown(false)}
        />
      )}
    </>
  );
}

const button = (name: string) =>
  screen.getByRole('button', { name, hidden: true });

const contentOf = (primitive: Primitive) =>
  document.querySelector(`[data-slot="${primitive.slot}"]`);

/**
 * jsdom has no CSS animations, so Radix's Presence unmounts at once. Giving the
 * content an exit animation keeps it mounted, `data-state="closed"`, until
 * `animationend`, as in a browser.
 */
function withExitAnimation(primitive: Primitive): () => void {
  const realStyle = window.getComputedStyle.bind(window);
  const spy = jest
    .spyOn(window, 'getComputedStyle')
    .mockImplementation((element, pseudo) => {
      const style = realStyle(element, pseudo);
      if (!element.matches(`[data-slot="${primitive.slot}"]`)) return style;
      return new Proxy(style, {
        get: (target, key) =>
          key === 'animationName'
            ? element.getAttribute('data-state') === 'closed'
              ? 'exit'
              : 'enter'
            : Reflect.get(target, key),
      });
    });
  return () => spy.mockRestore();
}

function finishExitAnimation(content: Element) {
  const end = new Event('animationend');
  Object.defineProperty(end, 'animationName', { value: 'exit' });
  act(() => {
    content.dispatchEvent(end);
  });
}

describe('useReturnFocus', () => {
  it.each(PRIMITIVES)(
    'gives focus back to the opener when a $name closes',
    async primitive => {
      const user = userEvent.setup();
      render(<Harness primitive={primitive} />);

      await user.click(button('Opener'));
      await waitFor(() =>
        expect(contentOf(primitive)).toContainElement(focused())
      );
      await user.keyboard('{Escape}');

      await waitFor(() => expect(contentOf(primitive)).not.toBeInTheDocument());
      await waitFor(() => expect(button('Opener')).toHaveFocus());
    }
  );

  it('gives focus to the fallback when the opener has gone', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(button('Opener'));
    await user.click(button('Remove opener'));
    await user.keyboard('{Escape}');

    await waitFor(() => expect(button('Fallback')).toHaveFocus());
  });

  it('gives focus to the fallback when the opener cannot take focus', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(button('Opener'));
    await user.click(button('Disable opener'));
    await user.keyboard('{Escape}');

    await waitFor(() => expect(button('Fallback')).toHaveFocus());
  });

  it('leaves focus on the page when the opener has gone and there is no fallback', async () => {
    const user = userEvent.setup();
    render(<Harness withFallback={false} />);

    await user.click(button('Opener'));
    await user.click(button('Remove opener'));
    await user.keyboard('{Escape}');

    await waitFor(() => expect(contentOf(DIALOG)).not.toBeInTheDocument());
    expect(document.body).toHaveFocus();
  });

  it('gives focus back when the host removes the panel while it is open', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(button('Opener'));
    await user.click(button('Remove panel'));

    await waitFor(() => expect(contentOf(DIALOG)).not.toBeInTheDocument());
    await waitFor(() => expect(button('Opener')).toHaveFocus());
  });

  it('gives focus to the fallback when nothing had focus as it opened', async () => {
    const user = userEvent.setup();
    render(<Harness startOpen />);

    await waitFor(() => expect(contentOf(DIALOG)).toContainElement(focused()));
    await user.keyboard('{Escape}');

    await waitFor(() => expect(button('Fallback')).toHaveFocus());
  });

  describe('while the panel is closing', () => {
    let restoreStyle: () => void;
    beforeEach(() => {
      restoreStyle = withExitAnimation(DIALOG);
    });
    afterEach(() => restoreStyle());

    const closeIntoExitAnimation = async (
      user: ReturnType<typeof userEvent.setup>
    ) => {
      await user.click(button('Opener'));
      await user.keyboard('{Escape}');
      const closing = contentOf(DIALOG);
      expect(closing).toHaveAttribute('data-state', 'closed');
      return closing as Element;
    };

    it('leaves focus where the user moved it', async () => {
      const user = userEvent.setup({ pointerEventsCheck: 0 });
      render(<Harness />);
      const closing = await closeIntoExitAnimation(user);

      await user.click(button('Elsewhere'));
      finishExitAnimation(closing);

      await waitFor(() => expect(closing).not.toBeInTheDocument());
      await new Promise(resolve => setTimeout(resolve, 0));
      expect(button('Elsewhere')).toHaveFocus();
    });

    it('does not pull focus back after a click on plain content', async () => {
      const user = userEvent.setup({ pointerEventsCheck: 0 });
      render(<Harness />);
      const closing = await closeIntoExitAnimation(user);

      await user.click(screen.getByText('Plain text'));
      finishExitAnimation(closing);

      await waitFor(() => expect(closing).not.toBeInTheDocument());
      await new Promise(resolve => setTimeout(resolve, 0));
      expect(button('Opener')).not.toHaveFocus();
    });

    it('keeps focus in a panel reopened before the last one finished closing', async () => {
      const user = userEvent.setup({ pointerEventsCheck: 0 });
      render(<Harness />);
      const closing = await closeIntoExitAnimation(user);

      await user.click(button('Opener'));
      const reopened = await screen.findByRole('dialog');
      await waitFor(() => expect(reopened).toContainElement(focused()));
      finishExitAnimation(closing);
      await waitFor(() => expect(closing).not.toBeInTheDocument());
      await new Promise(resolve => setTimeout(resolve, 0));
      expect(reopened).toContainElement(focused());

      await user.keyboard('{Escape}');
      finishExitAnimation(reopened);

      await waitFor(() => expect(button('Opener')).toHaveFocus());
    });
  });
});

function focused(): HTMLElement {
  const active = document.activeElement;
  if (!(active instanceof HTMLElement)) throw new Error('nothing focused');
  return active;
}
