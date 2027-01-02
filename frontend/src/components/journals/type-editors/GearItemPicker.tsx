import { useId, useState, type RefObject } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { defaultFilter } from 'cmdk';
import { Plus, ChevronsUpDown, Check } from 'lucide-react';
import { toast } from 'sonner';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import { createGearItem } from '@/lib/api/gearItems';
import { invalidateAfterMutation } from '@/lib/api/invalidate-after-mutation';
import { cn } from '@/lib/utils';
import { useGearItems } from './useGearItems';

interface GearItemPickerProps {
  readonly listedIds: readonly string[];
  readonly disabled: boolean;
  readonly onPick: (gearItemId: string) => void;
  readonly selectorRef: RefObject<HTMLButtonElement | null>;
}

const matchesName = (_id: string, search: string, names: string[] = []) =>
  defaultFilter(names.join(' '), search);

/** Adds a gear item to a list, creating it first if it is new. */
export function GearItemPicker({
  listedIds,
  disabled,
  onPick,
  selectorRef,
}: GearItemPickerProps) {
  const selectorId = useId();
  const [openCombobox, setOpenCombobox] = useState(false);
  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const returnFocusFromCreate = useReturnFocus(
    createDialogOpen,
    () => selectorRef.current
  );
  const [newGearItemName, setNewGearItemName] = useState('');
  const [isCreatingGearItem, setIsCreatingGearItem] = useState(false);
  const queryClient = useQueryClient();
  const { gearItems } = useGearItems();
  const isListed = (gearItemId: string) => listedIds.includes(gearItemId);

  const handleCreateGearItem = async () => {
    if (!newGearItemName.trim()) return;

    setIsCreatingGearItem(true);
    try {
      const newItem = await createGearItem({
        data: {
          type: 'gear-items',
          attributes: {
            name: newGearItemName.trim(),
          },
        },
      });
      await invalidateAfterMutation(queryClient, { queryKey: ['gear-items'] });
      onPick(newItem.id);
      setCreateDialogOpen(false);
      setNewGearItemName('');
      toast.success('Gear item created');
    } catch {
      toast.error('Failed to create gear item');
    } finally {
      setIsCreatingGearItem(false);
    }
  };

  return (
    <>
      <div className='flex flex-col space-y-2'>
        <Label htmlFor={selectorId}>Add Gear Item</Label>
        <Popover
          open={openCombobox && !disabled}
          onOpenChange={setOpenCombobox}
        >
          <PopoverTrigger asChild>
            <Button
              id={selectorId}
              variant='outline'
              ref={selectorRef}
              role='combobox'
              aria-expanded={openCombobox && !disabled}
              disabled={disabled}
              className='w-full justify-between'
              data-testid='gear-item-selector'
            >
              Select gear item...
              <ChevronsUpDown className='ml-2 h-4 w-4 shrink-0 opacity-50' />
            </Button>
          </PopoverTrigger>
          <PopoverContent className='w-[400px] p-0' align='start'>
            <Command filter={matchesName}>
              <CommandInput placeholder='Search gear items...' />
              <CommandList>
                <CommandEmpty className='flex flex-col items-center justify-center gap-2 p-2'>
                  <p className='text-muted-foreground text-sm'>
                    No gear item found.
                  </p>
                  <Button
                    variant='outline'
                    size='sm'
                    onClick={() => {
                      setOpenCombobox(false);
                      setCreateDialogOpen(true);
                    }}
                  >
                    <Plus className='mr-2 h-4 w-4' /> Create Gear Item
                  </Button>
                </CommandEmpty>
                <CommandGroup>
                  {/* Gear already listed stays findable, disabled, so a
                      search for it does not offer to create it again. */}
                  {gearItems?.map(gear => (
                    <CommandItem
                      key={gear.id}
                      value={gear.id}
                      keywords={[gear.name]}
                      disabled={isListed(gear.id)}
                      onSelect={() => {
                        onPick(gear.id);
                        setOpenCombobox(false);
                      }}
                    >
                      <Check
                        className={cn(
                          'mr-2 h-4 w-4',
                          isListed(gear.id) ? 'opacity-100' : 'opacity-0'
                        )}
                        aria-hidden='true'
                      />
                      {gear.name}
                      {isListed(gear.id) && (
                        <span className='text-muted-foreground ml-auto text-xs'>
                          Added
                        </span>
                      )}
                    </CommandItem>
                  ))}
                </CommandGroup>
              </CommandList>
            </Command>
          </PopoverContent>
        </Popover>
      </div>

      <Dialog
        open={createDialogOpen}
        onOpenChange={open => {
          if (!isCreatingGearItem) setCreateDialogOpen(open);
        }}
      >
        <DialogContent onCloseAutoFocus={returnFocusFromCreate}>
          <DialogHeader>
            <DialogTitle>Create Gear Item</DialogTitle>
            <DialogDescription>
              Add a new gear item to your inventory.
            </DialogDescription>
          </DialogHeader>
          <div className='space-y-4 py-4'>
            <div className='space-y-2'>
              <Label htmlFor='new-gear-item-name'>Name</Label>
              <Input
                id='new-gear-item-name'
                value={newGearItemName}
                onChange={e => setNewGearItemName(e.target.value)}
                placeholder='e.g. Climbing Rope (60m)'
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              variant='outline'
              onClick={() => setCreateDialogOpen(false)}
              disabled={isCreatingGearItem}
            >
              Cancel
            </Button>
            <Button
              onClick={handleCreateGearItem}
              disabled={isCreatingGearItem || !newGearItemName.trim()}
            >
              Create
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
