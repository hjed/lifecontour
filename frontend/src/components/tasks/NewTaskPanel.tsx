/**
 * The New dialog's Task panel: a task on a list or in a journal.
 *
 * The navigation specification has a task "require a destination": *A list*
 * (existing, or a new one named inline) or *A journal*. A switch picks it;
 * *On a list* is `CreateListTaskForm` and *In a journal* is `CreateTaskForm`
 * with the creating journal as a choice. Both stay mounted, so what was
 * entered in one survives switching, and the text is shared between them.
 *
 * **The destination is pre-filled from the page being viewed.** On a journal
 * page it is *In a journal*, with that journal as the creating journal;
 * everywhere else *On a list*, with the list being viewed chosen when there
 * is one. Both are read from the path, and the dialog's content remounts on
 * every opening, so each opening reads the page it was opened on. A read
 * still in flight is applied once it lands, by the form, and only to a field
 * the user has not touched.
 *
 * Keeping both mounted means each opening also reads the active lists and
 * sets up the journal searches, whichever destination is shown. That is
 * deliberate: the listing is shared and cached app-wide, and a form mounted
 * on first view would lose what the user typed in it on switching away.
 *
 * **The switch locks while either form is saving**, as the dialog's own type
 * switch does, so a save that finishes and closes the dialog cannot discard
 * what the user was entering in the other destination.
 *
 * After a create the dialog closes and the user stays where they were: New is
 * quick capture, and the toast announces the task.
 */

'use client';

import { useCallback, useId, useMemo, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { BookOpen, ListTodo } from 'lucide-react';

import { CreateListTaskForm } from '@/components/tasks/CreateListTaskForm';
import { CreateTaskForm } from '@/components/tasks/CreateTaskForm';
import { SegmentedSwitch } from '@/components/ui/segmented-switch';
import type { NewEntityPanelProps } from '@/components/layout/new-dialog/types';
import { useJournal } from '@/lib/api/journals';
import { taskListIdFromPath } from '@/lib/task-list-id';
import { journalIdFromPath } from '@/lib/viewed-journal';

export type NewTaskDestination = 'list' | 'journal';

const DESTINATIONS = {
  list: {
    label: 'On a list',
    icon: ListTodo,
    description:
      'On a list: at the bottom of one of your lists, due whenever you like.',
  },
  journal: {
    label: 'In a journal',
    icon: BookOpen,
    description:
      'In a journal: recorded where it arose, and due in a journal you have planned.',
  },
} as const satisfies Record<NewTaskDestination, object>;

const ORDER: readonly NewTaskDestination[] = ['list', 'journal'];

export function NewTaskPanel({
  onCreated,
  onCancel,
  onBusyChange,
  shownOnOpen = false,
}: NewEntityPanelProps) {
  const pathname = usePathname();
  const viewedJournalId = journalIdFromPath(pathname);
  const viewedListId = taskListIdFromPath(pathname) ?? undefined;
  const opensOn: NewTaskDestination = viewedJournalId ? 'journal' : 'list';
  const [chosen, setChosen] = useState<NewTaskDestination | null>(null);
  const destination = chosen ?? opensOn;

  // Disabled on an empty id, so nothing is read away from a journal page.
  const { data: viewed } = useJournal(viewedJournalId ?? '');
  const loadedId = viewed?.data.id;
  const loadedTitle = viewed?.data.attributes.title;
  // One object per journal, not per render: the form treats a new `initial`
  // as a new pre-fill to consider.
  const initialJournal = useMemo(
    () =>
      loadedId && loadedTitle !== undefined
        ? { id: String(loadedId), title: loadedTitle }
        : undefined,
    [loadedId, loadedTitle]
  );

  const [text, setText] = useState('');
  const sharedText = useMemo(
    () => ({ value: text, onChange: setText }),
    [text]
  );

  // Forwarded as it arrives rather than after a render, so the dialog hears
  // "busy" before the request leaves, as the forms promise.
  const busyRef = useRef<Record<NewTaskDestination, boolean>>({
    list: false,
    journal: false,
  });
  const [locked, setLocked] = useState(false);
  const reportBusy = useCallback(
    (from: NewTaskDestination, isBusy: boolean) => {
      busyRef.current = { ...busyRef.current, [from]: isBusy };
      const anyBusy = busyRef.current.list || busyRef.current.journal;
      setLocked(anyBusy);
      onBusyChange(anyBusy);
    },
    [onBusyChange]
  );
  const reportListBusy = useCallback(
    (isBusy: boolean) => reportBusy('list', isBusy),
    [reportBusy]
  );
  const reportJournalBusy = useCallback(
    (isBusy: boolean) => reportBusy('journal', isBusy),
    [reportBusy]
  );

  const sectionIdPrefix = useId();
  const sectionId = (id: NewTaskDestination) => `${sectionIdPrefix}-${id}`;
  const options = ORDER.map(id => ({
    value: id,
    label: DESTINATIONS[id].label,
    icon: DESTINATIONS[id].icon,
    controls: sectionId(id),
  }));

  return (
    <div className='space-y-4'>
      <SegmentedSwitch<NewTaskDestination>
        label='Where does it live?'
        options={options}
        value={destination}
        onChange={setChosen}
        locked={locked}
      />
      <section
        id={sectionId('list')}
        aria-label={DESTINATIONS.list.label}
        hidden={destination !== 'list'}
        className='space-y-4'
      >
        <p className='text-muted-foreground text-sm'>
          {DESTINATIONS.list.description}
        </p>
        <CreateListTaskForm
          onCreated={onCreated}
          onCancel={onCancel}
          onBusyChange={reportListBusy}
          initialListId={viewedListId}
          sharedText={sharedText}
          autoFocusText={shownOnOpen && opensOn === 'list'}
        />
      </section>
      <section
        id={sectionId('journal')}
        aria-label={DESTINATIONS.journal.label}
        hidden={destination !== 'journal'}
        className='space-y-4'
      >
        <p className='text-muted-foreground text-sm'>
          {DESTINATIONS.journal.description}
        </p>
        <CreateTaskForm
          creatingJournal={
            initialJournal
              ? { kind: 'choose', initial: initialJournal }
              : { kind: 'choose' }
          }
          onCreated={onCreated}
          onCancel={onCancel}
          onBusyChange={reportJournalBusy}
          sharedText={sharedText}
          autoFocusText={shownOnOpen && opensOn === 'journal'}
        />
      </section>
    </div>
  );
}
