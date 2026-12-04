import { useState } from 'react';
import {
  Button,
  Sortable,
  SortableContent,
  SortableItem,
  SortableItemHandle,
} from 'lifecontour-frontend';
import { GripVertical } from 'lucide-react';

const LISTS = ['Groceries', 'House', 'Garden', 'Reading'];

function Row({ name }: { readonly name: string }) {
  return (
    <SortableItem
      value={name}
      className='bg-card flex items-center gap-2 rounded-lg border p-2'
    >
      <SortableItemHandle asChild>
        <Button
          variant='ghost'
          size='icon-sm'
          aria-label={`Reorder ${name}`}
          className='text-muted-foreground touch-manipulation'
        >
          <GripVertical aria-hidden='true' />
        </Button>
      </SortableItemHandle>
      <span className='text-sm'>{name}</span>
    </SortableItem>
  );
}

export function VerticalList() {
  const [lists, setLists] = useState(LISTS);
  return (
    <Sortable value={lists} onValueChange={setLists}>
      <SortableContent className='flex w-64 flex-col gap-2'>
        {lists.map(name => (
          <Row key={name} name={name} />
        ))}
      </SortableContent>
    </Sortable>
  );
}

export function Grid() {
  const [lists, setLists] = useState(LISTS);
  return (
    <Sortable value={lists} onValueChange={setLists} orientation='mixed'>
      <SortableContent className='grid w-96 grid-cols-2 gap-2'>
        {lists.map(name => (
          <Row key={name} name={name} />
        ))}
      </SortableContent>
    </Sortable>
  );
}
