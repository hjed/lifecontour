/**
 * Contact addresses list component with inline editing and add/remove functionality.
 *
 * Displays a list of contact addresses with the ability to:
 * - Edit individual address fields inline
 * - Add new addresses
 * - Remove existing addresses
 * - Archive addresses no longer in use, and restore them
 * - Manage primary designation constraints
 */

'use client';

import { useState } from 'react';
import { Archive, ArchiveRestore, Plus, Trash2, MapPin } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useRowDeleteFocus } from './useRowDeleteFocus';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  InlineEditAddressField,
  formatAddressForDisplay,
} from './InlineEditAddressField';
import { InlineEditField } from './InlineEditField';
import { ArchivedValuesSection } from './ArchivedValuesSection';
import {
  useAddContactAddress,
  useDeleteContactAddress,
  useSetContactValueArchived,
  useUpdateContactAddressFields,
} from '@/lib/api/contacts';
import { partitionArchived } from '@/lib/archived-values';
import {
  ContactAddressResource,
  ContactAddressAttributes,
} from '@/types/contacts';
import { AddressData } from './InlineEditAddressField';
import { closingOnConflict } from '@/lib/write-conflicts';

// Common country codes for the select dropdown
const COMMON_COUNTRIES = [
  { code: 'AU', name: 'Australia' },
  { code: 'US', name: 'United States' },
  { code: 'GB', name: 'United Kingdom' },
  { code: 'CA', name: 'Canada' },
  { code: 'NZ', name: 'New Zealand' },
  { code: 'DE', name: 'Germany' },
  { code: 'FR', name: 'France' },
  { code: 'JP', name: 'Japan' },
  { code: 'CN', name: 'China' },
  { code: 'IN', name: 'India' },
];

export interface ContactAddressesListProps {
  /** Contact ID */
  readonly contactId: string;
  /** List of contact addresses */
  readonly addresses: readonly ContactAddressResource[];
  /** Whether the component is disabled */
  readonly disabled?: boolean;
  /** Additional CSS classes */
  readonly className?: string;
  /** Test ID for testing */
  readonly 'data-testid'?: string;
}

// Initial state for new address form
const initialAddressState: Omit<ContactAddressAttributes, 'is_primary'> & {
  is_primary: boolean;
} = {
  street_line_1: '',
  street_line_2: '',
  locality: '',
  region: '',
  postal_code: '',
  country_code: 'AU',
  label: '',
  is_primary: false,
};

/**
 * Contact addresses list component with inline editing and add/remove functionality.
 */
export function ContactAddressesList({
  contactId,
  addresses,
  disabled = false,
  className,
  'data-testid': testId,
}: ContactAddressesListProps) {
  const [isAddingAddress, setIsAddingAddress] = useState(false);
  const [newAddress, setNewAddress] = useState(initialAddressState);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [addressToDelete, setAddressToDelete] = useState<string | null>(null);
  const { addButtonRef, titleRef, returnFocusFromDelete } =
    useRowDeleteFocus(deleteDialogOpen);

  const addAddressMutation = useAddContactAddress(contactId);
  const deleteAddressMutation = useDeleteContactAddress(contactId);
  const archiveMutation = useSetContactValueArchived(contactId);
  const updateFieldsMutation = useUpdateContactAddressFields(contactId);
  const [inUse, archived] = partitionArchived(addresses);

  const setArchived = async (addressId: string, isArchived: boolean) => {
    try {
      await archiveMutation.mutateAsync({
        kind: 'address',
        id: addressId,
        archived: isArchived,
      });
    } catch (error) {
      // Error handling is done by the mutation hook
      console.error('Failed to archive address:', error);
    }
  };

  const resetAddForm = () => {
    setNewAddress(initialAddressState);
    setIsAddingAddress(false);
  };

  const handleAddAddress = async () => {
    if (!newAddress.street_line_1.trim()) {
      return;
    }

    try {
      // A conflict closes the form too: the conflict dialog holds the new
      // address and can re-apply it.
      await closingOnConflict(
        addAddressMutation.mutateAsync({
          address: {
            street_line_1: newAddress.street_line_1.trim(),
            street_line_2: newAddress.street_line_2?.trim() || undefined,
            locality: newAddress.locality?.trim() || undefined,
            region: newAddress.region?.trim() || undefined,
            postal_code: newAddress.postal_code?.trim() || undefined,
            country_code: newAddress.country_code,
            label: newAddress.label?.trim() || undefined,
            is_primary: newAddress.is_primary,
          },
        })
      );
      resetAddForm();
    } catch (error) {
      // Error handling is done by the mutation hook
      console.error('Failed to add address:', error);
    }
  };

  const handleDeleteClick = (addressId: string) => {
    setAddressToDelete(addressId);
    setDeleteDialogOpen(true);
  };

  const handleConfirmDelete = async () => {
    if (!addressToDelete) return;

    try {
      await deleteAddressMutation.mutateAsync({
        addressId: addressToDelete,
      });
    } catch (error) {
      // Error handling is done by the mutation hook
      console.error('Failed to delete address:', error);
    } finally {
      setDeleteDialogOpen(false);
      setAddressToDelete(null);
    }
  };

  const handleFieldUpdate = async (
    addressId: string,
    fieldName: string,
    value: string
  ) => {
    try {
      await updateFieldsMutation.mutateAsync({
        addressId,
        fields: { [fieldName]: value },
      });
    } catch (error) {
      console.error('Failed to update address field:', error);
      throw error; // Re-throw to trigger inline edit error handling
    }
  };

  const handleAddressUpdate = async (
    addressId: string,
    addressData: AddressData
  ) => {
    // Only the fields the edit changed: re-sending the rest would restore
    // whatever this page last read over a newer value.
    const current = addresses.find(
      a => a.id?.toString() === addressId
    )?.attributes;
    const edited: Record<string, string> = {
      street_line_1: addressData.street_line_1 || '',
      street_line_2: addressData.street_line_2 || '',
      locality: addressData.locality || '',
      region: addressData.region || '',
      postal_code: addressData.postal_code || '',
      country_code: addressData.country_code || '',
    };
    const fields = Object.fromEntries(
      Object.entries(edited).filter(
        ([field, value]) =>
          value !==
          ((current?.[field as keyof typeof current] as string | undefined) ||
            '')
      )
    );
    if (Object.keys(fields).length === 0) return;

    // One write for the whole edit, so a conflict replays all of it.
    try {
      await updateFieldsMutation.mutateAsync({ addressId, fields });
    } catch (error) {
      console.error('Failed to update address:', error);
      throw error; // Re-throw to trigger inline edit error handling
    }
  };

  return (
    <Card className={className} data-testid={testId}>
      <CardHeader className='flex flex-row items-center justify-between space-y-0 pb-2'>
        <CardTitle
          ref={titleRef}
          tabIndex={-1}
          className='text-base font-medium'
        >
          Addresses
        </CardTitle>
        <Button
          ref={addButtonRef}
          variant='outline'
          size='sm'
          onClick={() => setIsAddingAddress(true)}
          disabled={disabled || isAddingAddress}
          aria-label='Add address'
        >
          <Plus className='h-4 w-4' aria-hidden='true' />
        </Button>
      </CardHeader>
      <CardContent className='space-y-3'>
        {inUse.map(address => (
          <div
            key={address.id}
            className='flex items-start justify-between space-x-3 rounded-md border p-3'
            data-testid={`contact-address-${address.id}`}
          >
            <div className='flex min-w-0 flex-1 items-start space-x-2'>
              <MapPin
                className='text-muted-foreground mt-1 h-4 w-4 flex-shrink-0'
                aria-hidden='true'
              />
              <div className='min-w-0 flex-1'>
                <InlineEditAddressField
                  value={address.attributes}
                  onSave={addressData =>
                    handleAddressUpdate(
                      address.id?.toString() || '',
                      addressData
                    )
                  }
                  placeholder='Add address'
                  disabled={disabled}
                  aria-label={`Address${address.attributes.label ? ` (${address.attributes.label})` : ''}`}
                />
                {address.attributes.label && (
                  <div className='mt-1'>
                    <InlineEditField
                      value={address.attributes.label}
                      onSave={newLabel =>
                        handleFieldUpdate(
                          address.id?.toString() || '',
                          'label',
                          newLabel
                        )
                      }
                      placeholder='Address label'
                      disabled={disabled}
                      className='text-muted-foreground text-xs'
                      aria-label='Address label'
                    />
                  </div>
                )}
              </div>
            </div>
            <Button
              variant='ghost'
              size='sm'
              onClick={() => setArchived(address.id?.toString() || '', true)}
              disabled={disabled || archiveMutation.isPending}
              aria-label={`Archive address ${formatAddressForDisplay(address.attributes)}`}
              title='Archive: no longer in use, kept for reference'
            >
              <Archive
                className='text-muted-foreground h-4 w-4'
                aria-hidden='true'
              />
            </Button>
            <Button
              variant='ghost'
              size='sm'
              onClick={() => handleDeleteClick(address.id?.toString() || '')}
              disabled={disabled || deleteAddressMutation.isPending}
              aria-label='Delete address'
            >
              <Trash2 className='text-destructive h-4 w-4' aria-hidden='true' />
            </Button>
          </div>
        ))}

        {inUse.length === 0 && !isAddingAddress && (
          <p className='text-muted-foreground py-4 text-center text-sm'>
            {archived.length > 0
              ? 'No addresses in use.'
              : 'No addresses yet. Click the + button to add one.'}
          </p>
        )}

        {isAddingAddress && (
          <div className='space-y-4 rounded-md border border-dashed p-3'>
            <p className='text-sm font-medium'>Add New Address</p>

            <div className='space-y-2'>
              <Label htmlFor='street-line-1'>Street Address *</Label>
              <Input
                id='street-line-1'
                value={newAddress.street_line_1}
                onChange={e =>
                  setNewAddress({
                    ...newAddress,
                    street_line_1: e.target.value,
                  })
                }
                placeholder='123 Main Street'
                data-testid='address-street-input'
              />
            </div>

            <div className='space-y-2'>
              <Label htmlFor='street-line-2'>Street Address Line 2</Label>
              <Input
                id='street-line-2'
                value={newAddress.street_line_2 || ''}
                onChange={e =>
                  setNewAddress({
                    ...newAddress,
                    street_line_2: e.target.value,
                  })
                }
                placeholder='Apt, Suite, Unit, etc.'
              />
            </div>

            <div className='grid grid-cols-2 gap-4'>
              <div className='space-y-2'>
                <Label htmlFor='locality'>City</Label>
                <Input
                  id='locality'
                  value={newAddress.locality || ''}
                  onChange={e =>
                    setNewAddress({ ...newAddress, locality: e.target.value })
                  }
                  placeholder='Sydney'
                  data-testid='address-suburb-input'
                />
              </div>
              <div className='space-y-2'>
                <Label htmlFor='region'>State/Region</Label>
                <Input
                  id='region'
                  value={newAddress.region || ''}
                  onChange={e =>
                    setNewAddress({ ...newAddress, region: e.target.value })
                  }
                  placeholder='NSW'
                  data-testid='address-state-input'
                />
              </div>
            </div>

            <div className='grid grid-cols-2 gap-4'>
              <div className='space-y-2'>
                <Label htmlFor='postal-code'>Postal Code</Label>
                <Input
                  id='postal-code'
                  value={newAddress.postal_code || ''}
                  onChange={e =>
                    setNewAddress({
                      ...newAddress,
                      postal_code: e.target.value,
                    })
                  }
                  placeholder='2000'
                  data-testid='address-postcode-input'
                />
              </div>
              <div className='space-y-2'>
                <Label htmlFor='country-code'>Country</Label>
                <Select
                  value={newAddress.country_code}
                  onValueChange={value =>
                    setNewAddress({ ...newAddress, country_code: value })
                  }
                >
                  <SelectTrigger id='country-code'>
                    <SelectValue placeholder='Select country' />
                  </SelectTrigger>
                  <SelectContent>
                    {COMMON_COUNTRIES.map(country => (
                      <SelectItem key={country.code} value={country.code}>
                        {country.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className='space-y-2'>
              <Label htmlFor='address-label'>Label (optional)</Label>
              <Input
                id='address-label'
                value={newAddress.label || ''}
                onChange={e =>
                  setNewAddress({ ...newAddress, label: e.target.value })
                }
                placeholder='e.g., Home, Work'
              />
            </div>

            <div className='flex items-center space-x-2'>
              <Checkbox
                id='address-primary'
                checked={newAddress.is_primary}
                onCheckedChange={checked =>
                  setNewAddress({ ...newAddress, is_primary: checked === true })
                }
              />
              <Label htmlFor='address-primary' className='text-sm font-normal'>
                Set as primary address
              </Label>
            </div>

            <div className='flex items-center space-x-2 pt-2'>
              <Button
                variant='outline'
                size='sm'
                onClick={resetAddForm}
                disabled={addAddressMutation.isPending}
              >
                Cancel
              </Button>
              <Button
                size='sm'
                onClick={handleAddAddress}
                disabled={
                  !newAddress.street_line_1.trim() ||
                  addAddressMutation.isPending
                }
              >
                {addAddressMutation.isPending ? 'Adding...' : 'Add Address'}
              </Button>
            </div>
          </div>
        )}

        <ArchivedValuesSection
          noun='addresses'
          count={archived.length}
          data-testid='archived-contact-addresses'
        >
          {archived.map(address => {
            const display = formatAddressForDisplay(address.attributes);
            return (
              <div
                key={address.id}
                className='flex items-start justify-between space-x-3 rounded-md border border-dashed p-3'
                data-testid={`archived-contact-address-${address.id}`}
              >
                <div className='text-muted-foreground flex min-w-0 flex-1 items-start space-x-2 text-sm'>
                  <MapPin
                    className='mt-0.5 h-4 w-4 flex-shrink-0'
                    aria-hidden='true'
                  />
                  <div className='min-w-0 flex-1'>
                    {/* Editable in place, like an address in use, so a
                        correction does not need a restore (and a sync) first. */}
                    <InlineEditAddressField
                      value={address.attributes}
                      onSave={addressData =>
                        handleAddressUpdate(
                          address.id?.toString() || '',
                          addressData
                        )
                      }
                      placeholder='Add address'
                      disabled={disabled}
                      aria-label={`Address${address.attributes.label ? ` (${address.attributes.label})` : ''}`}
                    />
                    {address.attributes.label && (
                      <p className='mt-1 text-xs'>{address.attributes.label}</p>
                    )}
                  </div>
                </div>
                <Button
                  variant='ghost'
                  size='sm'
                  onClick={() =>
                    setArchived(address.id?.toString() || '', false)
                  }
                  disabled={disabled || archiveMutation.isPending}
                  aria-label={`Restore address ${display}`}
                  title='Restore: back in use'
                >
                  <ArchiveRestore className='h-4 w-4' aria-hidden='true' />
                </Button>
                <Button
                  variant='ghost'
                  size='sm'
                  onClick={() =>
                    handleDeleteClick(address.id?.toString() || '')
                  }
                  disabled={disabled || deleteAddressMutation.isPending}
                  aria-label='Delete address'
                >
                  <Trash2
                    className='text-destructive h-4 w-4'
                    aria-hidden='true'
                  />
                </Button>
              </div>
            );
          })}
        </ArchivedValuesSection>
      </CardContent>

      {/* Delete Confirmation Dialog */}
      <Dialog open={deleteDialogOpen} onOpenChange={setDeleteDialogOpen}>
        <DialogContent
          showCloseButton={false}
          onCloseAutoFocus={returnFocusFromDelete}
        >
          <DialogHeader>
            <DialogTitle>Delete Address</DialogTitle>
            <DialogDescription>
              Are you sure you want to delete this address? This action cannot
              be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant='outline'
              onClick={() => setDeleteDialogOpen(false)}
              disabled={deleteAddressMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              variant='destructive'
              onClick={handleConfirmDelete}
              disabled={deleteAddressMutation.isPending}
            >
              {deleteAddressMutation.isPending ? 'Deleting...' : 'Delete'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
