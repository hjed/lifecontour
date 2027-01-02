'use client';

import { useId, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';

import type {
  GearMaintenanceChanges,
  GearMaintenanceData,
} from '@/types/journals';
import {
  compactSummaryItems,
  GenericTypeEditorLayout,
} from './GenericTypeEditorLayout';
import { GearItemPicker } from './GearItemPicker';
import { GearItemList, GearItemRow } from './GearItemRow';
import { gearMaintenanceChanges } from './maintainedGear';
import { useGearItems } from './useGearItems';
import { useTypeEditorState } from './useTypeEditorState';

interface GearMaintenanceTypeEditorProps {
  readonly journalId?: string;
  readonly data?: GearMaintenanceData | null;
  readonly onSave?: (data: GearMaintenanceChanges) => Promise<void>;
  readonly className?: string;
  readonly 'data-testid'?: string;
  readonly createMode?: boolean;
  readonly onChange?: (data: GearMaintenanceData) => void;
}

const DEFAULT_DATA: GearMaintenanceData = {};

// Mirrors the backend MaintenanceType enum. The last five match Snipe-IT's
// maintenance kinds one-to-one, so an imported record keeps its kind.
const MAINTENANCE_TYPES = [
  'routine inspection',
  'routine maintenance',
  'repairing gear',
  'retiring gear',
  'upgrading gear',
  'calibration',
  'software support',
  'hardware support',
  'configuration change',
] as const;

export function GearMaintenanceTypeEditor({
  journalId: _journalId,
  data,
  onSave,
  className,
  'data-testid': testId,
  createMode = false,
  onChange,
}: GearMaintenanceTypeEditorProps) {
  const baseId = useId();
  const selectorRef = useRef<HTMLButtonElement>(null);
  const [loadedGear, setLoadedGear] = useState<readonly string[]>([]);
  const { gearName } = useGearItems();

  const {
    isEditing,
    editData,
    setEditData,
    handleEdit,
    handleSave,
    handleCancel,
  } = useTypeEditorState<GearMaintenanceData>({
    initialData: data ?? DEFAULT_DATA,
    onEdit: edited => data ?? edited,
    onSave:
      onSave && (edited => onSave(gearMaintenanceChanges(loadedGear, edited))),
    createMode,
    onChange,
  });

  const editable = isEditing || createMode;
  const shown = editable ? editData : (data ?? editData);
  const gear = shown.gear_item_ids ?? [];

  const addItem = (gearItemId: string) =>
    setEditData(prev => ({
      ...prev,
      gear_item_ids: [...(prev.gear_item_ids ?? []), gearItemId],
    }));

  const removeItem = (gearItemId: string) =>
    setEditData(prev => ({
      ...prev,
      gear_item_ids: (prev.gear_item_ids ?? []).filter(id => id !== gearItemId),
    }));

  const startEditing = () => {
    setLoadedGear(gear);
    handleEdit();
  };

  const save = async () => {
    const neverHadGear = !data?.gear_item_ids;
    if (neverHadGear && gear.length === 0) {
      toast.error('Gear Maintenance requires at least one gear item.');
      return;
    }
    await handleSave();
  };

  const summaryItems = compactSummaryItems(
    gear.length > 0
      ? {
          label: 'Gear Maintained',
          fullWidth: true,
          value: (
            <ul className='space-y-1'>
              {gear.map(id => (
                <li key={id} data-testid='gear-maintenance-item'>
                  {gearName(id)}
                </li>
              ))}
            </ul>
          ),
        }
      : null,
    shown?.maintenance_type
      ? {
          label: 'Maintenance Type',
          value: shown.maintenance_type,
        }
      : null,
    shown?.retirement_reason
      ? {
          label: 'Retirement Reason',
          value: shown.retirement_reason,
        }
      : null,
    shown?.activity_types && shown.activity_types.length > 0
      ? {
          label: 'Activity Types',
          value: shown.activity_types.join(', '),
        }
      : null
  );

  return (
    <GenericTypeEditorLayout
      className={className}
      testId={testId || 'gear-maintenance-type-editor'}
      createMode={createMode}
      isEditing={isEditing}
      emptyMessage='No gear maintenance details provided.'
      summaryItems={summaryItems}
      summaryTestId='gear-maintenance-summary'
      onEdit={startEditing}
      onSave={save}
      onCancel={handleCancel}
    >
      <div className='space-y-4'>
        <GearItemList
          label='Gear maintained'
          gearItemIds={gear}
          fallbackFocus={selectorRef}
        >
          {gear.map(id => (
            <GearItemRow
              key={id}
              gearItemId={id}
              name={gearName(id)}
              disabled={!editable}
              onRemove={() => removeItem(id)}
              data-testid='gear-maintenance-item-row'
            />
          ))}
        </GearItemList>
        <GearItemPicker
          listedIds={gear}
          disabled={!editable}
          onPick={addItem}
          selectorRef={selectorRef}
        />

        <div className='grid gap-4 sm:grid-cols-2'>
          <div className='space-y-2'>
            <Label htmlFor={`${baseId}-maintenance-type`}>
              Maintenance Type
            </Label>
            <Select
              value={editData.maintenance_type ?? ''}
              onValueChange={value =>
                setEditData(prev => ({
                  ...prev,
                  maintenance_type: value,
                  retirement_reason:
                    value === 'retiring gear' ? prev.retirement_reason : null,
                }))
              }
              disabled={!editable}
            >
              <SelectTrigger
                id={`${baseId}-maintenance-type`}
                data-testid='maintenance-type-selector'
              >
                <SelectValue placeholder='Select type...' />
              </SelectTrigger>
              <SelectContent>
                {MAINTENANCE_TYPES.map(type => (
                  <SelectItem key={type} value={type}>
                    {type}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {editData.maintenance_type === 'retiring gear' && (
            <div className='space-y-2'>
              <Label htmlFor={`${baseId}-retirement-reason`}>
                Retirement Reason
              </Label>
              <Input
                id={`${baseId}-retirement-reason`}
                data-testid='retirement-reason-input'
                value={editData.retirement_reason ?? ''}
                onChange={e =>
                  setEditData(prev => ({
                    ...prev,
                    retirement_reason: e.target.value || null,
                  }))
                }
                disabled={!editable}
                placeholder='e.g. Too much wear and tear'
              />
            </div>
          )}
        </div>

        <div className='space-y-2'>
          <Label className='mb-2 flex items-center gap-2'>Activity Types</Label>
          <div className='grid grid-cols-2 gap-3 sm:grid-cols-3'>
            {[
              { value: 'abseiling_trip', label: 'Abseiling' },
              { value: 'bushwalking', label: 'Bushwalking' },
              { value: 'canoeing', label: 'Canoeing' },
              { value: 'canyoning', label: 'Canyoning' },
              { value: 'caving', label: 'Caving' },
              { value: 'climbing', label: 'Climbing' },
              {
                value: 'cross_country_skiing',
                label: 'Cross-Country Skiing',
              },
              { value: 'diving', label: 'Diving' },
              { value: 'downhill_skiing', label: 'Downhill Skiing' },
              { value: 'kayaking', label: 'Kayaking' },
              { value: 'outdoor_training', label: 'Outdoor Training' },
              { value: 'snorkelling', label: 'Snorkelling' },
            ].map(subtype => {
              const isChecked =
                editData.activity_types?.includes(subtype.value) ?? false;
              return (
                <div
                  key={subtype.value}
                  className='flex items-center space-x-2'
                >
                  <Checkbox
                    id={`${baseId}-${subtype.value}`}
                    checked={isChecked}
                    disabled={!editable}
                    onCheckedChange={checked => {
                      const current = editData.activity_types ?? [];
                      let next;
                      if (checked === true) {
                        next = [...current, subtype.value];
                      } else {
                        next = current.filter(v => v !== subtype.value);
                      }
                      setEditData(prev => ({
                        ...prev,
                        activity_types: next.length > 0 ? next : null,
                      }));
                    }}
                    data-testid={`activity-type-${subtype.value}`}
                  />
                  <Label
                    htmlFor={`${baseId}-${subtype.value}`}
                    className='text-sm leading-none font-medium peer-disabled:cursor-not-allowed peer-disabled:opacity-70'
                  >
                    {subtype.label}
                  </Label>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </GenericTypeEditorLayout>
  );
}
