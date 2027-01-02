'use client';

import { useId, useRef } from 'react';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';

import type { GearUsageData, GearUsageItem } from '@/types/journals';
import { useIntegrations } from '@/lib/api/integrations';
import {
  compactSummaryItems,
  GenericTypeEditorLayout,
} from './GenericTypeEditorLayout';
import { gearUsageItems, gearUsageItemsError } from './gearUsageItems';
import { GearItemPicker } from './GearItemPicker';
import { GearItemList, GearItemRow } from './GearItemRow';
import { useGearItems } from './useGearItems';
import { useTypeEditorState } from './useTypeEditorState';
import { toast } from 'sonner';
import { format } from 'date-fns';

interface GearUsageTypeEditorProps {
  readonly journalId?: string;
  readonly data?: GearUsageData;
  readonly onSave?: (data: GearUsageData) => Promise<void>;
  readonly className?: string;
  readonly 'data-testid'?: string;
  readonly createMode?: boolean;
  readonly onChange?: (data: GearUsageData) => void;
}

type ItemDateField = 'checkout_date' | 'checkin_date';

function safeFormatDate(dateStr?: string | null): string | null {
  if (!dateStr) return null;
  const d = new Date(dateStr);
  return Number.isNaN(d.getTime()) ? null : format(d, 'PP p');
}

/** An ISO instant as a `datetime-local` value in the browser's zone. */
function formatForInput(isoString?: string | null): string {
  if (!isoString) return '';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return '';
  const tzoffset = d.getTimezoneOffset() * 60000;
  return new Date(d.getTime() - tzoffset).toISOString().slice(0, 16);
}

function toIsoString(localString?: string): string | null {
  if (!localString) return null;
  const d = new Date(localString);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function GearUsageTypeEditor({
  journalId: _journalId,
  data,
  onSave,
  className,
  'data-testid': testId,
  createMode = false,
  onChange,
}: GearUsageTypeEditorProps) {
  const baseId = useId();
  const selectorRef = useRef<HTMLButtonElement>(null);
  const { gearName } = useGearItems();

  const { data: integrationsResponse } = useIntegrations();
  const snipeItConnected =
    integrationsResponse?.data?.find(i => i.id === 'snipeit')?.attributes
      ?.status === 'connected';

  const {
    isEditing,
    editData,
    setEditData,
    handleEdit,
    handleSave,
    handleCancel,
  } = useTypeEditorState<GearUsageData>({
    initialData: { items: gearUsageItems(data) },
    onSave,
    createMode,
    onChange,
  });

  const items = editData.items ?? [];
  const gearItemIds = items.map(item => item.gear_item_id);
  const editable = isEditing || createMode;

  const addItem = (gearItemId: string) =>
    setEditData(prev => ({
      items: [...(prev.items ?? []), { gear_item_id: gearItemId }],
    }));

  const removeItem = (gearItemId: string) =>
    setEditData(prev => ({
      items: (prev.items ?? []).filter(i => i.gear_item_id !== gearItemId),
    }));

  const setItemDate = (
    gearItemId: string,
    field: ItemDateField,
    value: string
  ) =>
    setEditData(prev => ({
      items: (prev.items ?? []).map(item =>
        item.gear_item_id === gearItemId
          ? { ...item, [field]: toIsoString(value) }
          : item
      ),
    }));

  const itemWindow = (item: GearUsageItem) => {
    if (!snipeItConnected) return null;
    const checkout = safeFormatDate(item.checkout_date);
    const checkin = safeFormatDate(item.checkin_date);
    if (!checkout && !checkin) return null;
    return `${checkout ?? 'Journal start'} – ${checkin ?? 'Journal end'}`;
  };

  const summaryItems = compactSummaryItems(
    items.length > 0
      ? {
          label: 'Gear Used',
          fullWidth: true,
          value: (
            <ul className='space-y-1' data-testid='gear-usage-items'>
              {items.map(item => (
                <li key={item.gear_item_id} data-testid='gear-usage-item'>
                  <span>{gearName(item.gear_item_id)}</span>
                  {itemWindow(item) && (
                    <span className='text-muted-foreground ml-2 font-normal'>
                      {itemWindow(item)}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          ),
        }
      : null
  );

  return (
    <GenericTypeEditorLayout
      className={className}
      testId={testId || 'gear-usage-type-editor'}
      createMode={createMode}
      isEditing={isEditing}
      emptyMessage='No gear usage details provided.'
      summaryItems={summaryItems}
      summaryTestId='gear-usage-summary'
      gridClassName='space-y-4'
      onEdit={handleEdit}
      onSave={async () => {
        const error = gearUsageItemsError(items);
        if (error) {
          toast.error(error);
          return;
        }
        await handleSave();
      }}
      onCancel={handleCancel}
    >
      <GearItemList
        label='Gear used'
        gearItemIds={gearItemIds}
        fallbackFocus={selectorRef}
      >
        {items.map(item => {
          const rowId = `${baseId}-${item.gear_item_id}`;
          return (
            <GearItemRow
              key={item.gear_item_id}
              gearItemId={item.gear_item_id}
              name={gearName(item.gear_item_id)}
              disabled={!editable}
              onRemove={() => removeItem(item.gear_item_id)}
              data-testid='gear-usage-item-row'
            >
              {snipeItConnected && (
                <div className='grid gap-4 sm:grid-cols-2'>
                  <div className='space-y-2'>
                    <Label htmlFor={`${rowId}-checkout`}>
                      Checkout Date (Buffer)
                    </Label>
                    <Input
                      id={`${rowId}-checkout`}
                      data-testid='checkout-date-input'
                      type='datetime-local'
                      value={formatForInput(item.checkout_date)}
                      onChange={e =>
                        setItemDate(
                          item.gear_item_id,
                          'checkout_date',
                          e.target.value
                        )
                      }
                      disabled={!editable}
                    />
                  </div>
                  <div className='space-y-2'>
                    <Label htmlFor={`${rowId}-checkin`}>
                      Checkin Date (Buffer)
                    </Label>
                    <Input
                      id={`${rowId}-checkin`}
                      data-testid='checkin-date-input'
                      type='datetime-local'
                      value={formatForInput(item.checkin_date)}
                      onChange={e =>
                        setItemDate(
                          item.gear_item_id,
                          'checkin_date',
                          e.target.value
                        )
                      }
                      disabled={!editable}
                    />
                  </div>
                </div>
              )}
            </GearItemRow>
          );
        })}
      </GearItemList>

      <GearItemPicker
        listedIds={gearItemIds}
        disabled={!editable}
        onPick={addItem}
        selectorRef={selectorRef}
      />
    </GenericTypeEditorLayout>
  );
}
