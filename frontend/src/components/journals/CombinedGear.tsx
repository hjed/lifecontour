import { useId } from 'react';
import { Button } from '@/components/ui/button';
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

export function CombinedGear({
  label,
  gearItemIds,
}: Readonly<CombinedGearList>) {
  const headingId = useId();

  return (
    <div className='space-y-2 rounded-md border p-4 text-sm'>
      <h4 id={headingId} className='font-medium'>
        {label} — Gear (combined)
      </h4>
      <GearNames headingId={headingId} gearItemIds={gearItemIds} />
    </div>
  );
}

interface GearNamesProps {
  headingId: string;
  gearItemIds: string[];
}

function GearNames({ headingId, gearItemIds }: Readonly<GearNamesProps>) {
  const { gearItems, gearName, isError, refetch } = useGearItems();
  const count =
    gearItemIds.length === 1
      ? '1 gear item'
      : `${gearItemIds.length} gear items`;

  if (gearItems) {
    return (
      <ul
        aria-labelledby={headingId}
        className='text-muted-foreground max-h-48 space-y-1 overflow-y-auto'
      >
        {gearItemIds.map(gearItemId => (
          <li key={gearItemId}>{gearName(gearItemId)}</li>
        ))}
      </ul>
    );
  }
  if (isError) {
    return (
      <div className='space-y-2'>
        <p role='alert' className='text-destructive'>
          The merge keeps {count}, but their names could not be loaded.
        </p>
        <Button variant='outline' size='sm' onClick={() => void refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  return (
    <p role='status' className='text-muted-foreground'>
      Loading the names of {count}…
    </p>
  );
}
