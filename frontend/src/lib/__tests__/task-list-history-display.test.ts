/**
 * Tests for the wording and icon kind of a task list's own history rows.
 *
 * A list's rows keep the event's field names, and the
 * generic wording reads them wrongly: an archive is a value appearing, so it
 * would read — and be drawn — as "created", and an unarchive as "deleted".
 */

import { taskListEntry } from '../history-display';

const listRow = (
  field_name: string,
  old_value: string | null,
  new_value: string | null
) => ({ entity_type: 'task_list', field_name, old_value, new_value });

describe('taskListEntry', () => {
  it.each([
    [
      listRow('__created__', null, 'Packing'),
      'List created: “Packing”',
      'created',
    ],
    [
      listRow('name', 'Packing', 'Hut trip packing'),
      'Renamed from “Packing” to “Hut trip packing”',
      'updated',
    ],
    [listRow('icon', null, 'tent'), 'Icon set to Tent', 'updated'],
    [
      listRow('icon', 'tent', 'luggage'),
      'Icon changed from Tent to Luggage',
      'updated',
    ],
    [listRow('icon', 'tent', null), 'Icon cleared', 'updated'],
    [
      listRow('archived_at', null, '2026-11-02T03:00:00+00:00'),
      'Archived',
      'updated',
    ],
    [
      listRow('archived_at', '2026-11-02T03:00:00+00:00', null),
      'Unarchived',
      'updated',
    ],
    [
      listRow('associated_journal_id', null, '12'),
      'Linked to a journal',
      'updated',
    ],
    [
      listRow('associated_journal_id', '12', '13'),
      'Linked to a different journal',
      'updated',
    ],
    [
      listRow('associated_journal_id', '12', null),
      'Unlinked from its journal',
      'updated',
    ],
  ])('words %o as “%s” (%s)', (row, description, kind) => {
    expect(taskListEntry(row)).toEqual({ description, kind });
  });

  it('names an icon it does not know by its key', () => {
    expect(taskListEntry(listRow('icon', null, 'zeppelin'))).toEqual({
      description: 'Icon set to zeppelin',
      kind: 'updated',
    });
  });

  it.each([
    listRow('colour', null, 'blue'),
    listRow('__deleted__', 'Packing', null),
  ])('leaves a list row it has no wording for to the generic path: %o', row => {
    expect(taskListEntry(row)).toBeNull();
  });

  it.each(['task', 'journal', 'contact'])(
    'leaves a %s row of the same field name alone',
    entity_type => {
      expect(
        taskListEntry({
          entity_type,
          field_name: 'name',
          old_value: 'A',
          new_value: 'B',
        })
      ).toBeNull();
    }
  );
});
