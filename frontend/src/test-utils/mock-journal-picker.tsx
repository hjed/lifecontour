import type { JournalResource } from '@/types/journals';

interface MockJournalPickerProps {
  readonly title: string;
  readonly triggerLabel: string;
  readonly excludeJournalId?: string;
  readonly onSelect: (journal: JournalResource) => Promise<void>;
}

type PickedJournal = Pick<JournalResource, 'id'> & {
  readonly attributes?: Partial<JournalResource['attributes']>;
};

/**
 * A `JournalPicker` module stand-in for `jest.mock('../JournalPicker', ...)`:
 * its trigger is a button named by `triggerLabel` that picks `picked` when
 * clicked, and it exposes `title` and `excludeJournalId` as data attributes.
 */
export function mockJournalPickerModule(picked: PickedJournal) {
  const MockJournalPicker = ({
    title,
    triggerLabel,
    excludeJournalId,
    onSelect,
  }: MockJournalPickerProps) => (
    <button
      type='button'
      aria-label={triggerLabel}
      data-title={title}
      data-exclude-id={excludeJournalId}
      onClick={() => void onSelect(picked as JournalResource)}
    />
  );
  MockJournalPicker.displayName = 'MockJournalPicker';
  return { JournalPicker: MockJournalPicker };
}
