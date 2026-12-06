/**
 * @jest-environment jsdom
 */

/**
 * The list form: one dialog that creates a list, and edits a list's name and
 * icon. Rendered over a real `QueryClient` with `fetch` mocked, inside a host
 * that owns `open` the way the page's menu and the `/tasks` button will.
 */

import { useState } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';

import { createTestQueryClient } from '@/components/journals/test-helpers';
import { mockApiResponse } from '@/test-utils';
import { createMockTaskList } from '@/test-utils/tasks';
import type { TaskListResource } from '@/types/task-lists';
import {
  TaskListFormDialog,
  type TaskListFormFocus,
  type TaskListFormSubject,
} from '../TaskListFormDialog';

jest.mock('@/lib/constants', () => jest.requireActual('@/lib/constants'));

const CREATED = createMockTaskList({ id: '12', name: 'Groceries' });

function Host({
  subject,
  initialFocus,
}: {
  readonly subject: TaskListFormSubject;
  readonly initialFocus?: TaskListFormFocus;
}) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type='button' onClick={() => setOpen(true)}>
        Open the form
      </button>
      <TaskListFormDialog
        open={open}
        onOpenChange={setOpen}
        subject={subject}
        initialFocus={initialFocus}
      />
    </>
  );
}

function finishExitAnimation(content: Element | null) {
  const end = new Event('animationend');
  Object.defineProperty(end, 'animationName', { value: 'exit' });
  act(() => {
    content?.dispatchEvent(end);
  });
}

function renderDialog(
  subject: TaskListFormSubject,
  initialFocus?: TaskListFormFocus
) {
  const user = userEvent.setup();
  const view = render(
    <QueryClientProvider client={createTestQueryClient()}>
      <Host subject={subject} initialFocus={initialFocus} />
    </QueryClientProvider>
  );
  return { user, ...view };
}

function answer(
  respond: () => Promise<Response> | Response = () =>
    mockApiResponse({ data: CREATED }, { status: 201 })
): jest.Mock {
  const fetchMock = jest.fn(() => Promise.resolve(respond()));
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

/** A response held open until the test lets it go. */
function held(): {
  respond: () => Promise<Response>;
  release: (response: Response) => void;
} {
  let release: (response: Response) => void = () => undefined;
  const pending = new Promise<Response>(resolve => {
    release = resolve;
  });
  return { respond: () => pending, release };
}

function sentBody(fetchMock: jest.Mock, call = 0): unknown {
  const init = fetchMock.mock.calls[call]?.[1] as RequestInit | undefined;
  return JSON.parse(String(init?.body));
}

const dialog = () => screen.queryByRole('dialog');
const nameField = () => screen.getByRole('textbox', { name: 'Name' });
const createButton = () => screen.getByRole('button', { name: 'Create list' });

const create = (onCreated = jest.fn<void, [TaskListResource]>()) => ({
  subject: { kind: 'create', onCreated } as const,
  onCreated,
});

describe('TaskListFormDialog', () => {
  describe('creating a list', () => {
    it('opens empty, on the name, with no icon chosen', () => {
      answer();
      renderDialog(create().subject);

      expect(screen.getByRole('dialog', { name: 'New list' })).toBeVisible();
      expect(nameField()).toHaveValue('');
      expect(nameField()).toHaveFocus();
      expect(screen.getByRole('radio', { name: 'No icon' })).toBeChecked();
    });

    it.each([
      ['with an icon', 'Tent', { name: 'Groceries', icon: 'tent' }],
      ['without one', null, { name: 'Groceries' }],
    ])(
      'creates the list %s, trimmed, then closes',
      async (_case, iconName, attributes) => {
        const fetchMock = answer();
        const { subject, onCreated } = create();
        const { user } = renderDialog(subject);

        await user.type(nameField(), '  Groceries  ');
        if (iconName) {
          await user.click(screen.getByRole('radio', { name: iconName }));
        }
        await user.click(createButton());

        await waitFor(() => expect(onCreated).toHaveBeenCalledWith(CREATED));
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/task-lists');
        expect(sentBody(fetchMock)).toEqual({
          data: { type: 'task-lists', attributes },
        });
        await waitFor(() => expect(dialog()).not.toBeInTheDocument());
      }
    );

    it('submits from the name field with Enter', async () => {
      const fetchMock = answer();
      const { subject, onCreated } = create();
      const { user } = renderDialog(subject);

      await user.type(nameField(), 'Groceries{Enter}');

      await waitFor(() => expect(onCreated).toHaveBeenCalled());
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('does not create from Enter in the icon search', async () => {
      const fetchMock = answer();
      const { user } = renderDialog(create().subject);

      await user.type(nameField(), 'Groceries');
      await user.type(
        screen.getByRole('searchbox', { name: 'Search icons' }),
        'tent{Enter}'
      );

      expect(fetchMock).not.toHaveBeenCalled();
      expect(dialog()).toBeVisible();
    });

    it('refuses a blank name on the field, keeping focus there, and sends nothing', async () => {
      const fetchMock = answer();
      const { user } = renderDialog(create().subject);

      await user.type(nameField(), '   ');
      await user.click(createButton());

      expect(await screen.findByText('Name is required')).toBeVisible();
      expect(nameField()).toHaveAttribute('aria-invalid', 'true');
      expect(nameField()).toHaveAccessibleDescription(
        expect.stringContaining('Name is required')
      );
      expect(nameField()).toHaveFocus();
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('refuses a name over 200 characters', async () => {
      const fetchMock = answer();
      const { user } = renderDialog(create().subject);

      await user.click(nameField());
      await user.paste('a'.repeat(201));
      await user.click(createButton());

      expect(
        await screen.findByText('Must be no more than 200 characters')
      ).toBeVisible();
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('cannot be closed while the create is in flight', async () => {
      const request = held();
      answer(request.respond);
      const { subject, onCreated } = create();
      const { user } = renderDialog(subject);

      await user.type(nameField(), 'Groceries');
      await user.click(createButton());

      expect(screen.getByRole('button', { name: 'Creating…' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Close' })).toBeDisabled();
      await user.keyboard('{Escape}');
      expect(dialog()).toBeVisible();

      request.release(mockApiResponse({ data: CREATED }, { status: 201 }));

      await waitFor(() => expect(onCreated).toHaveBeenCalledWith(CREATED));
      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
    });

    it('can be dismissed again after its host closed it mid-save', async () => {
      const request = held();
      answer(request.respond);
      const onOpenChange = jest.fn<void, [boolean]>();
      const user = userEvent.setup();
      const queryClient = createTestQueryClient();
      const dialogWith = (open: boolean) => (
        <QueryClientProvider client={queryClient}>
          <TaskListFormDialog
            open={open}
            onOpenChange={onOpenChange}
            subject={create().subject}
          />
        </QueryClientProvider>
      );
      const { rerender } = render(dialogWith(true));
      await user.type(nameField(), 'Groceries');
      await user.click(createButton());

      rerender(dialogWith(false));
      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
      rerender(dialogWith(true));
      await screen.findByRole('dialog', { name: 'New list' });
      await user.keyboard('{Escape}');

      expect(onOpenChange).toHaveBeenLastCalledWith(false);
    });

    it('does not report a create that lands after the form has gone', async () => {
      const request = held();
      answer(request.respond);
      const { subject, onCreated } = create();
      const { user, unmount } = renderDialog(subject);

      await user.type(nameField(), 'Groceries');
      await user.click(createButton());
      unmount();
      request.release(mockApiResponse({ data: CREATED }, { status: 201 }));
      await new Promise(resolve => setTimeout(resolve, 0));

      expect(onCreated).not.toHaveBeenCalled();
    });

    it('stays open with what was typed when the create fails', async () => {
      answer(() =>
        mockApiResponse(
          { errors: [{ status: '500', detail: 'Boom' }] },
          { status: 500 }
        )
      );
      const { subject, onCreated } = create();
      const { user } = renderDialog(subject);

      await user.type(nameField(), 'Groceries');
      await user.click(screen.getByRole('radio', { name: 'Tent' }));
      await user.click(createButton());

      await waitFor(() => expect(createButton()).toBeEnabled());
      expect(dialog()).toBeVisible();
      expect(nameField()).toHaveValue('Groceries');
      expect(screen.getByRole('radio', { name: 'Tent' })).toBeChecked();
      expect(onCreated).not.toHaveBeenCalled();
    });

    it('starts empty again after Cancel', async () => {
      answer();
      const { user } = renderDialog(create().subject);

      await user.type(nameField(), 'Groceries');
      await user.click(screen.getByRole('button', { name: 'Cancel' }));
      await waitFor(() => expect(dialog()).not.toBeInTheDocument());

      await user.click(screen.getByRole('button', { name: 'Open the form' }));

      expect(nameField()).toHaveValue('');
    });

    it.each<
      [string, (user: ReturnType<typeof userEvent.setup>) => Promise<void>]
    >([
      ['Escape', async user => user.keyboard('{Escape}')],
      [
        'Cancel',
        async user =>
          user.click(screen.getByRole('button', { name: 'Cancel' })),
      ],
      [
        'a create',
        async user => {
          await user.type(nameField(), 'Groceries');
          await user.click(createButton());
        },
      ],
    ])('gives focus back to what opened it after %s', async (_case, close) => {
      answer();
      const { user } = renderDialog(create().subject);
      await user.keyboard('{Escape}');
      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
      const opener = screen.getByRole('button', { name: 'Open the form' });
      await user.click(opener);
      await screen.findByRole('dialog', { name: 'New list' });

      await close(user);

      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
      expect(opener).toHaveFocus();
    });

    it('takes focus and starts empty when reopened during its exit animation', async () => {
      // jsdom has no CSS animations, so Radix's Presence unmounts at once. Give
      // the dialog an exit animation, so closing keeps it mounted until
      // `animationend`, as in a browser.
      const realStyle = window.getComputedStyle.bind(window);
      const styleSpy = jest
        .spyOn(window, 'getComputedStyle')
        .mockImplementation((element, pseudo) => {
          const style = realStyle(element, pseudo);
          if (!element.matches('[data-slot="dialog-content"]')) return style;
          return new Proxy(style, {
            get: (target, key) =>
              key === 'animationName'
                ? element.getAttribute('data-state') === 'closed'
                  ? 'exit'
                  : 'enter'
                : Reflect.get(target, key),
          });
        });
      try {
        answer();
        const user = userEvent.setup({ pointerEventsCheck: 0 });
        render(
          <QueryClientProvider client={createTestQueryClient()}>
            <Host subject={create().subject} />
          </QueryClientProvider>
        );
        await user.type(nameField(), 'Groceries');
        await user.keyboard('{Escape}');
        const closing = document.querySelector('[data-slot="dialog-content"]');
        expect(closing).toHaveAttribute('data-state', 'closed');

        // The closing dialog still hides the rest of the page from the
        // accessibility tree until it unmounts.
        const opener = screen.getByRole('button', {
          name: 'Open the form',
          hidden: true,
        });
        await user.click(opener);

        await waitFor(() => expect(nameField()).toHaveFocus());
        expect(nameField()).toHaveValue('');

        finishExitAnimation(closing);
        await waitFor(() => expect(closing).not.toBeInTheDocument());
        expect(nameField()).toHaveFocus();

        await user.keyboard('{Escape}');
        finishExitAnimation(dialog());
        await waitFor(() => expect(opener).toHaveFocus());
      } finally {
        styleSpy.mockRestore();
      }
    });

    it('has a close button of its own', async () => {
      answer();
      const { user } = renderDialog(create().subject);

      await user.click(screen.getByRole('button', { name: 'Close' }));

      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
    });
  });

  describe('editing a list', () => {
    const PACKING = createMockTaskList({ name: 'Packing', icon: 'luggage' });
    const edit = (list: TaskListResource = PACKING) =>
      ({ kind: 'edit', list }) as const;
    const saveButton = () => screen.getByRole('button', { name: 'Save' });
    const updated = () =>
      mockApiResponse({ data: createMockTaskList({ name: 'Camping' }) });

    it('opens on the list as it stands', () => {
      answer(updated);
      renderDialog(edit());

      expect(screen.getByRole('dialog', { name: 'Edit list' })).toBeVisible();
      expect(nameField()).toHaveValue('Packing');
      expect(screen.getByRole('radio', { name: 'Luggage' })).toBeChecked();
    });

    it.each<
      [
        string,
        (user: ReturnType<typeof userEvent.setup>) => Promise<void>,
        object,
      ]
    >([
      [
        'a rename',
        async user => {
          await user.clear(nameField());
          await user.type(nameField(), 'Camping');
        },
        { name: 'Camping' },
      ],
      [
        'a new icon',
        async user => {
          await user.click(screen.getByRole('radio', { name: 'Tent' }));
        },
        { icon: 'tent' },
      ],
      [
        'a cleared icon',
        async user => {
          await user.click(screen.getByRole('radio', { name: 'No icon' }));
        },
        { icon: null },
      ],
      [
        'both at once',
        async user => {
          await user.clear(nameField());
          await user.type(nameField(), 'Camping');
          await user.click(screen.getByRole('radio', { name: 'Tent' }));
        },
        { name: 'Camping', icon: 'tent' },
      ],
    ])('sends only %s, then closes', async (_case, change, attributes) => {
      const fetchMock = answer(updated);
      const { user } = renderDialog(edit());

      await change(user);
      await user.click(saveButton());

      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/task-lists/7');
      expect((fetchMock.mock.calls[0]?.[1] as RequestInit).method).toBe(
        'PATCH'
      );
      expect(sentBody(fetchMock)).toEqual({
        data: { type: 'task-lists', id: '7', attributes },
      });
    });

    it('changes only what the user changed when the list moved meanwhile', async () => {
      const fetchMock = answer(updated);
      const user = userEvent.setup();
      const queryClient = createTestQueryClient();
      const dialogFor = (list: TaskListResource) => (
        <QueryClientProvider client={queryClient}>
          <TaskListFormDialog
            open
            onOpenChange={jest.fn()}
            subject={edit(list)}
          />
        </QueryClientProvider>
      );
      const { rerender } = render(dialogFor(PACKING));

      rerender(
        dialogFor(
          createMockTaskList({
            ...PACKING.attributes,
            name: 'Renamed elsewhere',
          })
        )
      );
      await user.click(screen.getByRole('radio', { name: 'Tent' }));
      await user.click(saveButton());

      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
      expect(sentBody(fetchMock)).toEqual({
        data: { type: 'task-lists', id: '7', attributes: { icon: 'tent' } },
      });
    });

    it('closes without a request when nothing changed', async () => {
      const fetchMock = answer(updated);
      const { user } = renderDialog(edit());

      await user.click(saveButton());

      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('focuses and selects the name to rename', () => {
      answer(updated);
      renderDialog(edit(), 'name');

      expect(nameField()).toHaveFocus();
      const field = nameField() as HTMLInputElement;
      expect([field.selectionStart, field.selectionEnd]).toEqual([0, 7]);
    });

    it('focuses the chosen icon to change it', () => {
      answer(updated);
      renderDialog(edit(), 'icon');

      expect(screen.getByRole('radio', { name: 'Luggage' })).toHaveFocus();
    });

    it('focuses "No icon" to change the icon of a list that has none', () => {
      answer(updated);
      renderDialog(edit(createMockTaskList({ icon: null })), 'icon');

      expect(screen.getByRole('radio', { name: 'No icon' })).toHaveFocus();
    });

    it('discards an edit on Cancel, and opens on the list again', async () => {
      const fetchMock = answer(updated);
      const { user } = renderDialog(edit());

      await user.clear(nameField());
      await user.type(nameField(), 'Camping');
      await user.click(screen.getByRole('radio', { name: 'Tent' }));
      await user.click(screen.getByRole('button', { name: 'Cancel' }));
      await waitFor(() => expect(dialog()).not.toBeInTheDocument());

      await user.click(screen.getByRole('button', { name: 'Open the form' }));

      expect(nameField()).toHaveValue('Packing');
      expect(screen.getByRole('radio', { name: 'Luggage' })).toBeChecked();
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('cannot be closed while the save is in flight', async () => {
      const request = held();
      answer(request.respond);
      const { user } = renderDialog(edit());

      await user.click(screen.getByRole('radio', { name: 'Tent' }));
      await user.click(saveButton());

      expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled();
      await user.keyboard('{Escape}');
      expect(dialog()).toBeVisible();

      request.release(updated());
      await waitFor(() => expect(dialog()).not.toBeInTheDocument());
    });
  });
});
