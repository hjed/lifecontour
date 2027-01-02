import React, { useState, useEffect } from 'react';
import type {
  FitnessData,
  FitnessMergeMode,
  GearMaintenanceData,
  JournalResource,
  MergeOverrides,
} from '@/types/journals';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { ScrollArea } from '@/components/ui/scroll-area';
import { formatDistance, formatDuration } from './ActivityStats';

interface MergeResolutionDialogProps {
  readonly targetJournal: JournalResource | null;
  readonly sourceJournal: JournalResource | null;
  readonly open: boolean;
  readonly isPending: boolean;
  readonly onOpenChange: (open: boolean) => void;
  /** Which fitness merge mode to pre-select; see `MergeJournalDialog`. */
  readonly defaultFitnessMergeMode?: FitnessMergeMode;
  readonly onResolve: (
    overrides: MergeOverrides,
    fitnessMergeMode: FitnessMergeMode
  ) => void;
  /** The merge flow's focus return, shared by both of its dialogs. */
  readonly onCloseAutoFocus: (event: Event) => void;
}

/**
 * A type-data value that travels with another conflict's chosen side instead of
 * being asked about separately, because the two describe the same fact.
 */
interface CompanionOverride {
  typeKey: string;
  fieldKey: string;
  targetValue: unknown;
  sourceValue: unknown;
}

interface Conflict {
  fieldId: string;
  label: string;
  targetValue: unknown;
  sourceValue: unknown;
  isText: boolean;
  /** Human-readable stand-ins for opaque values (e.g. a calendar name). */
  targetDisplay?: string;
  sourceDisplay?: string;
  /** Overrides emitted alongside this conflict's choice. */
  companions?: CompanionOverride[];
}

/** Field names whose humanised form is not just a title-cased identifier. */
const FIELD_LABELS: Record<string, string> = {
  calendar_id: 'Calendar',
};

/** Turn `MOOD_RATING` / `mood_value` into `Mood Rating` / `Mood Value`. */
function humanise(segment: string): string {
  return segment
    .split('_')
    .filter(Boolean)
    .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ');
}

function buildTypeDataLabel(typeKey: string, fieldKey: string): string {
  const field = FIELD_LABELS[fieldKey] ?? humanise(fieldKey);
  return `${humanise(typeKey)} — ${field}`;
}

function setTypeDataOverride(
  overrides: MergeOverrides,
  typeKey: string,
  fieldKey: string,
  value: unknown
): void {
  if (!overrides.type_data) overrides.type_data = {};
  if (!overrides.type_data[typeKey]) overrides.type_data[typeKey] = {};
  overrides.type_data[typeKey][fieldKey] = value;
}

/**
 * The calendar-row half of an event's timing. The clock times are meaningless
 * without the zone they were recorded in, and `is_all_day` decides whether they
 * exist at all. All of it belongs to the same answer as the date range, which
 * already shows the times.
 */
const EVENT_TIMING_FIELDS = [
  'start_time',
  'end_time',
  'timezone',
  'is_all_day',
];

/** The read API keys `type_data` by lowercase type; older payloads use the enum name. */
const EVENT_TYPE_KEYS = ['event', 'EVENT'] as const;

function isEventTimingField(typeKey: string, fieldKey: string): boolean {
  return (
    typeKey.toLowerCase() === 'event' && EVENT_TIMING_FIELDS.includes(fieldKey)
  );
}

function findEventTypeKey(journal: JournalResource | null): string | null {
  const typeData = journal?.attributes?.type_data as
    Record<string, unknown> | undefined;
  if (!typeData) return null;
  return EVENT_TYPE_KEYS.find(key => typeData[key]) ?? null;
}

/**
 * The timing fields that have to move with the date range's chosen side.
 *
 * Deliberately built from a fixed field list rather than from the conflicts
 * found above: a field only one side carries never becomes a conflict, and
 * those are exactly the cases that go wrong. An all-day journal has no clock
 * times, and a hand-written one often has no timezone while its synced twin
 * does — leaving either out lets the absent side inherit the other's value and
 * re-read its clock times. A `null` here is an answer ("this side has no
 * zone"), not a missing one.
 */
function buildEventTimingCompanions(
  targetJournal: JournalResource | null,
  sourceJournal: JournalResource | null
): CompanionOverride[] {
  const targetKey = findEventTypeKey(targetJournal);
  const sourceKey = findEventTypeKey(sourceJournal);
  if (!targetKey || !sourceKey) return [];

  const targetEvent = (
    targetJournal?.attributes?.type_data as Record<
      string,
      Record<string, unknown>
    >
  )[targetKey];
  const sourceEvent = (
    sourceJournal?.attributes?.type_data as Record<
      string,
      Record<string, unknown>
    >
  )[sourceKey];

  return EVENT_TIMING_FIELDS.map(fieldKey => ({
    typeKey: sourceKey,
    fieldKey,
    targetValue: targetEvent[fieldKey] ?? null,
    sourceValue: sourceEvent[fieldKey] ?? null,
  })).filter(companion => companion.targetValue !== companion.sourceValue);
}

/**
 * Resolve a calendar id to its name using the calendar embedded on the journal
 * that the value came from. Falls back to the raw id when there is no embedded
 * calendar, or when it describes a different calendar.
 */
function resolveCalendarName(
  journal: JournalResource | null,
  value: unknown
): string | undefined {
  const calendar = journal?.attributes?.calendar;
  if (!calendar?.name || calendar.id !== String(value)) return undefined;
  return calendar.name;
}

export type ResolutionChoice = 'target' | 'source' | 'custom';
export interface FieldResolution {
  choice: ResolutionChoice;
  customValue?: string;
}

/**
 * The read API keys `type_data` by the lowercase journal type; hand-built
 * payloads and older fixtures use the enum name. Accept either.
 */
const FITNESS_TYPE_KEYS = ['fitness', 'FITNESS'] as const;

function getFitnessData(journal: JournalResource | null): FitnessData | null {
  const typeData = journal?.attributes?.type_data;
  if (!typeData) return null;
  for (const key of FITNESS_TYPE_KEYS) {
    const data = (typeData as Record<string, unknown>)[key];
    if (data) return data as FitnessData;
  }
  return null;
}

function isFitnessConflict(fieldId: string): boolean {
  return FITNESS_TYPE_KEYS.some(key => fieldId.startsWith(`type_data.${key}.`));
}

function sumMetric(
  first: number | null | undefined,
  second: number | null | undefined
): number | undefined {
  const values = [first, second].filter(
    (value): value is number => typeof value === 'number'
  );
  return values.length > 0 ? values.reduce((a, b) => a + b, 0) : undefined;
}

function maxMetric(
  first: number | null | undefined,
  second: number | null | undefined
): number | undefined {
  const values = [first, second].filter(
    (value): value is number => typeof value === 'number'
  );
  return values.length > 0 ? Math.max(...values) : undefined;
}

/**
 * Average two heart rates, weighted by how long each part lasted. Mirrors the
 * backend's rule so the preview matches what the merge will actually store.
 */
function combineAverageHeartRate(
  target: FitnessData,
  source: FitnessData
): number | undefined {
  const parts = [
    { rate: target.heart_rate_avg, duration: target.duration },
    { rate: source.heart_rate_avg, duration: source.duration },
  ].filter(
    (part): part is { rate: number; duration: number | null | undefined } =>
      typeof part.rate === 'number'
  );

  if (parts.length === 0) return undefined;
  if (parts.length === 1) return parts[0].rate;

  // A duration that was never recorded gives nothing to weight by, and parts
  // that are all zero-length would divide by zero — either way, weigh them
  // equally. A recorded zero alongside a real duration is a genuine weight.
  const durations = parts.map(part => part.duration);
  const weights =
    durations.some(duration => duration === null || duration === undefined) ||
    durations.reduce(
      (total: number, duration) => total + (duration ?? 0),
      0
    ) === 0
      ? parts.map(() => 1)
      : durations.map(duration => duration ?? 0);
  const totalWeight = weights.reduce((a, b) => a + b, 0);
  const weightedSum = parts.reduce(
    (total, part, index) => total + part.rate * weights[index],
    0
  );
  return Math.round(weightedSum / totalWeight);
}

interface CombinedMetric {
  key: string;
  label: string;
  value: string;
}

function buildCombinedMetrics(
  target: FitnessData,
  source: FitnessData
): CombinedMetric[] {
  const distance = sumMetric(target.distance, source.distance);
  const duration = sumMetric(target.duration, source.duration);
  const elevationGain = sumMetric(target.elevation_gain, source.elevation_gain);
  const elevationLoss = sumMetric(target.elevation_loss, source.elevation_loss);
  const calories = sumMetric(target.calories, source.calories);
  const averageHeartRate = combineAverageHeartRate(target, source);
  const maxHeartRate = maxMetric(target.heart_rate_max, source.heart_rate_max);

  return [
    distance !== undefined
      ? { key: 'distance', label: 'Distance', value: formatDistance(distance) }
      : null,
    duration !== undefined
      ? { key: 'duration', label: 'Duration', value: formatDuration(duration) }
      : null,
    elevationGain !== undefined
      ? {
          key: 'elevation_gain',
          label: 'Elevation Gain',
          value: `${elevationGain} m`,
        }
      : null,
    elevationLoss !== undefined
      ? {
          key: 'elevation_loss',
          label: 'Elevation Loss',
          value: `${elevationLoss} m`,
        }
      : null,
    calories !== undefined
      ? { key: 'calories', label: 'Calories', value: `${calories} kcal` }
      : null,
    averageHeartRate !== undefined
      ? {
          key: 'heart_rate_avg',
          label: 'Avg Heart Rate',
          value: `${averageHeartRate} bpm`,
        }
      : null,
    maxHeartRate !== undefined
      ? {
          key: 'heart_rate_max',
          label: 'Max Heart Rate',
          value: `${maxHeartRate} bpm`,
        }
      : null,
  ].filter((metric): metric is CombinedMetric => metric !== null);
}

interface FitnessMergeModeSectionProps {
  readonly mode: FitnessMergeMode;
  readonly onModeChange: (mode: FitnessMergeMode) => void;
  readonly targetFitness: FitnessData;
  readonly sourceFitness: FitnessData;
}

/**
 * Chooses between adding the two activities together and picking one value per
 * field, and previews what adding them together would produce.
 */
function FitnessMergeModeSection({
  mode,
  onModeChange,
  targetFitness,
  sourceFitness,
}: FitnessMergeModeSectionProps) {
  const combinedMetrics = buildCombinedMetrics(targetFitness, sourceFitness);

  return (
    <div className='space-y-3 rounded-md border p-4'>
      <h4 className='text-sm font-medium'>Fitness Activity</h4>
      <RadioGroup
        value={mode}
        onValueChange={(value: string) =>
          onModeChange(value as FitnessMergeMode)
        }
        className='space-y-2 text-sm'
      >
        <div className='flex items-start space-x-2'>
          <RadioGroupItem
            value='additive'
            id='fitness-additive'
            data-testid='radio-fitness-additive'
            className='mt-1'
          />
          <div className='grid gap-1.5 leading-none'>
            <Label htmlFor='fitness-additive' className='font-semibold'>
              Combine both activities
            </Label>
            <p className='text-muted-foreground'>
              Two parts of one outing. Distances, durations, elevation and
              calories are added together, and both Strava activities stay
              linked to the merged journal.
            </p>
          </div>
        </div>
        <div className='flex items-start space-x-2'>
          <RadioGroupItem
            value='replace'
            id='fitness-replace'
            data-testid='radio-fitness-replace'
            className='mt-1'
          />
          <div className='grid gap-1.5 leading-none'>
            <Label htmlFor='fitness-replace' className='font-semibold'>
              Keep one value per field
            </Label>
            <p className='text-muted-foreground'>
              The same activity recorded twice. Choose field by field below;
              only the surviving activity stays linked.
            </p>
          </div>
        </div>
      </RadioGroup>

      {mode === 'additive' && combinedMetrics.length > 0 && (
        <div
          className='bg-muted grid grid-cols-2 gap-2 rounded-md p-3 text-sm'
          data-testid='fitness-combined-preview'
        >
          {combinedMetrics.map(metric => (
            <div key={metric.key} className='flex justify-between gap-2'>
              <span className='text-muted-foreground'>{metric.label}</span>
              <span className='font-medium'>{metric.value}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Types whose data the merge combines rather than choosing a side: the merged
 * journal keeps every gear item either journal lists.
 */
const TYPES_MERGED_WITHOUT_CONFLICT: ReadonlySet<string> = new Set([
  'gear_usage',
]);

/**
 * A merge keeps one gear item when each journal maintains one, and asks by its
 * `gear_item_id`. Once either lists several it keeps them all.
 */
const isMaintainedGearKeptWithoutAsking = (
  typeKey: string,
  fieldKey: string,
  ...entries: object[]
): boolean => {
  if (typeKey.toLowerCase() !== 'gear_maintenance') return false;
  if (fieldKey === 'gear_item_ids') return true;
  return (
    fieldKey === 'gear_item_id' &&
    entries.some(
      entry => ((entry as GearMaintenanceData).gear_item_ids?.length ?? 0) > 1
    )
  );
};

export function MergeResolutionDialog({
  targetJournal,
  sourceJournal,
  open,
  isPending,
  onOpenChange,
  defaultFitnessMergeMode = 'additive',
  onResolve,
  onCloseAutoFocus,
}: MergeResolutionDialogProps) {
  const [conflicts, setConflicts] = useState<Conflict[] | null>(null);
  const [resolutions, setResolutions] = useState<
    Record<string, FieldResolution>
  >({});
  const [fitnessMergeMode, setFitnessMergeMode] = useState<FitnessMergeMode>(
    defaultFitnessMergeMode
  );

  const targetFitness = getFitnessData(targetJournal);
  const sourceFitness = getFitnessData(sourceJournal);
  // Only two fitness journals can be added together, so that is the only case
  // where the choice means anything.
  const canCombineFitness = targetFitness !== null && sourceFitness !== null;
  const effectiveFitnessMergeMode: FitnessMergeMode = canCombineFitness
    ? fitnessMergeMode
    : 'replace';
  const isCombiningFitness = effectiveFitnessMergeMode === 'additive';

  useEffect(() => {
    if (!targetJournal || !sourceJournal) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setConflicts(null);
      return;
    }

    const target = targetJournal.attributes;
    const source = sourceJournal.attributes;
    const newConflicts: Conflict[] = [];
    const initialResolutions: Record<
      string,
      { choice: 'target' | 'source' | 'custom' }
    > = {};

    // Determine default choice based on precedence (target manual beats source event, etc)
    // We can just default to 'target' for simplicity on the UI, but user can change it.
    const defaultChoice = 'target';

    // Title
    if (source.title && target.title && source.title !== target.title) {
      newConflicts.push({
        fieldId: 'title',
        label: 'Title',
        targetValue: target.title,
        sourceValue: source.title,
        isText: true,
      });
      initialResolutions['title'] = { choice: defaultChoice };
    }

    // Content
    if (source.content && target.content && source.content !== target.content) {
      newConflicts.push({
        fieldId: 'content',
        label: 'Content',
        targetValue: target.content,
        sourceValue: source.content,
        isText: true,
      });
      initialResolutions['content'] = { choice: defaultChoice };
    }

    // Event Date Range
    const sourceDateStr = source.event_date_range
      ? `${source.event_date_range.start}-${source.event_date_range.end}`
      : null;
    const targetDateStr = target.event_date_range
      ? `${target.event_date_range.start}-${target.event_date_range.end}`
      : null;
    let eventTiming: Conflict | null = null;
    if (sourceDateStr && targetDateStr && sourceDateStr !== targetDateStr) {
      eventTiming = {
        fieldId: 'event_date_range',
        label: 'Event Dates',
        targetValue: target.event_date_range,
        sourceValue: source.event_date_range,
        isText: false,
      };
      newConflicts.push(eventTiming);
      initialResolutions['event_date_range'] = { choice: defaultChoice };
    }

    // Type Data
    if (source.type_data && target.type_data) {
      Object.keys(source.type_data).forEach(typeKey => {
        if (TYPES_MERGED_WITHOUT_CONFLICT.has(typeKey)) return;
        const tKey = typeKey as keyof typeof target.type_data;
        const targetObj = target.type_data?.[tKey];
        const sourceObj = source.type_data?.[tKey];

        if (targetObj && sourceObj) {
          Object.keys(sourceObj).forEach(fieldKey => {
            if (
              isMaintainedGearKeptWithoutAsking(
                typeKey,
                fieldKey,
                targetObj,
                sourceObj
              )
            )
              return;
            const sVal = (sourceObj as Record<string, unknown>)[fieldKey];
            const tVal = (targetObj as Record<string, unknown>)[fieldKey];
            if (
              sVal !== null &&
              tVal !== null &&
              sVal !== undefined &&
              tVal !== undefined &&
              sVal !== tVal
            ) {
              // The event's clock times (and the zone they are read in, and
              // whether it is all-day at all) are the same fact as its date
              // range, which already shows both date and time: asking twice
              // reads as duplication, and answering the rows differently would
              // leave the merged event contradicting itself. They ride along
              // with the range's choice instead — see the companions below.
              if (eventTiming && isEventTimingField(typeKey, fieldKey)) return;

              const fieldId = `type_data.${typeKey}.${fieldKey}`;
              const isCalendar = fieldKey === 'calendar_id';
              newConflicts.push({
                fieldId,
                label: buildTypeDataLabel(typeKey, fieldKey),
                targetValue: tVal,
                sourceValue: sVal,
                // A calendar id is an opaque identifier, not free text the
                // user should be able to hand-edit.
                isText: typeof sVal === 'string' && !isCalendar,
                targetDisplay: isCalendar
                  ? resolveCalendarName(targetJournal, tVal)
                  : undefined,
                sourceDisplay: isCalendar
                  ? resolveCalendarName(sourceJournal, sVal)
                  : undefined,
              });
              initialResolutions[fieldId] = { choice: defaultChoice };
            }
          });
        }
      });
    }

    if (eventTiming) {
      eventTiming.companions = buildEventTimingCompanions(
        targetJournal,
        sourceJournal
      );
      if (eventTiming.companions.length) {
        eventTiming.label = 'Event Dates & Times';
      }
    }

    setConflicts(newConflicts);
    // Only set initial resolutions if we haven't resolved them yet

    setResolutions(prev =>
      Object.keys(prev).length === 0 ? initialResolutions : prev
    );
  }, [targetJournal, sourceJournal]);

  // Combining the activities replaces the per-field fitness choices wholesale,
  // so those rows are hidden — but kept in state, so turning combining back off
  // restores whatever the user had already picked.
  const visibleConflicts = (conflicts ?? []).filter(
    conflict => !(isCombiningFitness && isFitnessConflict(conflict.fieldId))
  );

  const handleResolutionChange = (
    fieldId: string,
    choice: 'target' | 'source' | 'custom'
  ) => {
    setResolutions(prev => ({
      ...prev,
      [fieldId]: { ...prev[fieldId], choice },
    }));
  };

  const handleCustomValueChange = (fieldId: string, customValue: string) => {
    setResolutions(prev => ({
      ...prev,
      [fieldId]: { ...prev[fieldId], customValue },
    }));
  };

  const handleSubmit = () => {
    if (!conflicts) return;
    const overrides: MergeOverrides = {};

    visibleConflicts.forEach(conflict => {
      const res = resolutions[conflict.fieldId];
      if (!res) return;

      let chosenValue: unknown = undefined;
      if (res.choice === 'target') {
        chosenValue = conflict.targetValue;
      } else if (res.choice === 'source') {
        chosenValue = conflict.sourceValue;
      } else if (res.choice === 'custom') {
        chosenValue = res.customValue;
      }

      if (chosenValue !== undefined) {
        if (conflict.fieldId.startsWith('type_data.')) {
          const parts = conflict.fieldId.split('.');
          setTypeDataOverride(overrides, parts[1], parts[2], chosenValue);
        } else {
          // @ts-expect-error dynamic assignment
          overrides[conflict.fieldId] = chosenValue;
        }
      }

      // A hand-typed value has no companion to speak of, so the folded-in
      // fields only follow a target/source choice.
      if (res.choice === 'custom') return;
      conflict.companions?.forEach(companion => {
        setTypeDataOverride(
          overrides,
          companion.typeKey,
          companion.fieldKey,
          res.choice === 'source'
            ? companion.sourceValue
            : companion.targetValue
        );
      });
    });

    onResolve(overrides, effectiveFitnessMergeMode);
  };

  const renderConflictValue = (val: unknown, display?: string) => {
    if (display) return display;
    if (val === null || val === undefined) return 'None';
    if (typeof val === 'object') {
      const v = val as { start?: string; end?: string };
      if (v.start && v.end) {
        return `${new Date(v.start).toLocaleString()} - ${new Date(v.end).toLocaleString()}`;
      }
      return JSON.stringify(val);
    }
    return String(val);
  };

  // If there are no conflicts, we shouldn't really be in this dialog,
  // but if we are, we can just show a message.
  if (conflicts === null) {
    return (
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent
          className='sm:max-w-md'
          onCloseAutoFocus={onCloseAutoFocus}
        >
          <DialogHeader>
            <DialogTitle>Loading Conflicts</DialogTitle>
            <DialogDescription>
              Comparing journals for merge conflicts...
            </DialogDescription>
          </DialogHeader>
        </DialogContent>
      </Dialog>
    );
  }

  if (visibleConflicts.length === 0 && !canCombineFitness) {
    return (
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent
          className='sm:max-w-md'
          onCloseAutoFocus={onCloseAutoFocus}
        >
          <DialogHeader>
            <DialogTitle>Confirm Merge</DialogTitle>
            <DialogDescription>
              No conflicts detected. The journals will be merged automatically.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant='outline'
              onClick={() => onOpenChange(false)}
              disabled={isPending}
            >
              Cancel
            </Button>
            <Button
              onClick={handleSubmit}
              disabled={isPending}
              className='bg-destructive hover:bg-destructive/90 text-white'
            >
              {isPending ? 'Merging...' : 'Merge'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className='flex max-h-[80vh] flex-col sm:max-w-xl'
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <DialogHeader>
          <DialogTitle>Resolve Merge Conflicts</DialogTitle>
          <DialogDescription>
            The selected source journal has conflicting data with the target
            journal. Please choose which values to keep.
          </DialogDescription>
        </DialogHeader>

        <ScrollArea className='my-4 flex-1 overflow-y-auto pr-4'>
          <div className='space-y-6'>
            {canCombineFitness && targetFitness && sourceFitness && (
              <FitnessMergeModeSection
                mode={fitnessMergeMode}
                onModeChange={setFitnessMergeMode}
                targetFitness={targetFitness}
                sourceFitness={sourceFitness}
              />
            )}

            {visibleConflicts.map(conflict => {
              const res = resolutions[conflict.fieldId];
              return (
                <div
                  key={conflict.fieldId}
                  className='space-y-3 rounded-md border p-4'
                >
                  <h4 className='text-sm font-medium'>{conflict.label}</h4>
                  <RadioGroup
                    value={res?.choice}
                    onValueChange={(val: string) =>
                      handleResolutionChange(
                        conflict.fieldId,
                        val as ResolutionChoice
                      )
                    }
                    className='space-y-2 text-sm'
                  >
                    <div className='flex items-start space-x-2'>
                      <RadioGroupItem
                        value='target'
                        id={`target-${conflict.fieldId}`}
                        data-testid={`radio-target-${conflict.fieldId}`}
                        className='mt-1'
                      />
                      <div className='grid gap-1.5 leading-none'>
                        <Label
                          htmlFor={`target-${conflict.fieldId}`}
                          className='font-semibold'
                        >
                          Target (Current)
                        </Label>
                        <p className='text-muted-foreground whitespace-pre-wrap'>
                          {renderConflictValue(
                            conflict.targetValue,
                            conflict.targetDisplay
                          )}
                        </p>
                      </div>
                    </div>
                    <div className='flex items-start space-x-2'>
                      <RadioGroupItem
                        value='source'
                        id={`source-${conflict.fieldId}`}
                        data-testid={`radio-source-${conflict.fieldId}`}
                        className='mt-1'
                      />
                      <div className='grid gap-1.5 leading-none'>
                        <Label
                          htmlFor={`source-${conflict.fieldId}`}
                          className='font-semibold'
                        >
                          Source (Incoming)
                        </Label>
                        <p className='text-muted-foreground whitespace-pre-wrap'>
                          {renderConflictValue(
                            conflict.sourceValue,
                            conflict.sourceDisplay
                          )}
                        </p>
                      </div>
                    </div>
                    {conflict.isText && (
                      <div className='flex items-start space-x-2'>
                        <RadioGroupItem
                          value='custom'
                          id={`custom-${conflict.fieldId}`}
                          data-testid={`radio-custom-${conflict.fieldId}`}
                          className='mt-1'
                        />
                        <div className='grid w-full gap-1.5 leading-none'>
                          <Label
                            htmlFor={`custom-${conflict.fieldId}`}
                            className='font-semibold'
                          >
                            Custom Value
                          </Label>
                          {res?.choice === 'custom' && (
                            <div className='mt-2'>
                              {conflict.fieldId === 'content' ? (
                                <Textarea
                                  value={res.customValue ?? ''}
                                  onChange={e =>
                                    handleCustomValueChange(
                                      conflict.fieldId,
                                      e.target.value
                                    )
                                  }
                                  placeholder='Enter custom combined content...'
                                  className='min-h-[100px]'
                                />
                              ) : (
                                <Input
                                  value={res.customValue ?? ''}
                                  onChange={e =>
                                    handleCustomValueChange(
                                      conflict.fieldId,
                                      e.target.value
                                    )
                                  }
                                  placeholder={`Enter custom ${conflict.label.toLowerCase()}...`}
                                />
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </RadioGroup>
                </div>
              );
            })}
          </div>
        </ScrollArea>

        <DialogFooter className='pt-2'>
          <Button
            variant='outline'
            onClick={() => onOpenChange(false)}
            disabled={isPending}
          >
            Cancel
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={isPending}
            className='bg-primary text-primary-foreground'
          >
            {isPending ? 'Merging...' : 'Resolve and Merge'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
