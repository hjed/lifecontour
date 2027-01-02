import type {
  GearMaintenanceChanges,
  GearMaintenanceData,
} from '@/types/journals';

/**
 * What to save of an edit that began with the gear in `loaded`.
 *
 * Sent as items added and removed: the journal may have gained gear since, which
 * sending the whole list would take off it again.
 */
export function gearMaintenanceChanges(
  loaded: readonly string[],
  edited: GearMaintenanceData
): GearMaintenanceChanges {
  const listed = edited.gear_item_ids ?? [];
  const added = listed.filter(id => !loaded.includes(id));
  const removed = loaded.filter(id => !listed.includes(id));
  const changes: GearMaintenanceData & GearMaintenanceChanges = { ...edited };
  delete changes.gear_item_id;
  delete changes.gear_item_ids;
  if (added.length > 0) changes.add_gear_item_ids = added;
  if (removed.length > 0) changes.remove_gear_item_ids = removed;
  return changes;
}
