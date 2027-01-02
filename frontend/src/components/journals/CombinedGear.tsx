import { useId } from 'react';
import type {
  GearMaintenanceData,
  GearUsageData,
  JournalResource,
} from '@/types/journals';
import { useGearItems } from './type-editors/useGearItems';

const LISTED_GEAR = {
  gear_maintenance: {
    label: 'Gear Maintenance',
    idsIn: (entry: object) => (entry as GearMaintenanceData).gear_item_ids,
  },
  gear_usage: {
    label: 'Gear Usage',
    idsIn: (entry: object) =>
      (entry as GearUsageData).items?.map(item => item.gear_item_id),
  },
} as const;

export interface CombinedGearList {
  label: string;
  gearItemIds: string[];
}

/** The gear a merge of these journals keeps, for each type both list gear of. */
export function combinedGear(
  target: JournalResource | null,
  source: JournalResource | null
): CombinedGearList[] {
  return Object.entries(LISTED_GEAR).flatMap(([typeKey, { label, idsIn }]) => {
    const [targetIds, sourceIds] = [target, source].map(journal => {
      const typeData = journal?.attributes.type_data as
        Record<string, object | null> | null | undefined;
      return idsIn(typeData?.[typeKey] ?? {}) ?? [];
    });
    if (targetIds.length === 0 || sourceIds.length === 0) return [];
    return { label, gearItemIds: [...new Set([...targetIds, ...sourceIds])] };
  });
}

export function CombinedGear({ label, gearItemIds }: CombinedGearList) {
  const headingId = useId();
  const { gearName } = useGearItems();

  return (
    <div className='space-y-2 rounded-md border p-4 text-sm'>
      <h4 id={headingId} className='font-medium'>
        {label} — Gear (combined)
      </h4>
      <ul
        aria-labelledby={headingId}
        className='text-muted-foreground max-h-48 space-y-1 overflow-y-auto'
      >
        {gearItemIds.map(gearItemId => (
          <li key={gearItemId}>{gearName(gearItemId)}</li>
        ))}
      </ul>
    </div>
  );
}
