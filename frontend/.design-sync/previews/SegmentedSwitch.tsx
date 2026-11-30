import { SegmentedSwitch } from 'lifecontour-frontend';
import { BookOpen, ListTodo, User } from 'lucide-react';
import { useState } from 'react';

type Destination = 'list' | 'journal';

const destinations = [
  { value: 'list', label: 'On a list', icon: ListTodo },
  { value: 'journal', label: 'In a journal', icon: BookOpen },
] as const;

export function WithIcons() {
  const [value, setValue] = useState<Destination>('list');
  return (
    <div className='max-w-sm'>
      <SegmentedSwitch<Destination>
        label='Where does it live?'
        options={destinations}
        value={value}
        onChange={setValue}
      />
    </div>
  );
}

type Due = 'none' | 'date' | 'journal';

export function TextOnly() {
  const [value, setValue] = useState<Due>('date');
  return (
    <div className='max-w-sm'>
      <SegmentedSwitch<Due>
        label='Due'
        options={[
          { value: 'none', label: 'No date' },
          { value: 'date', label: 'On a date' },
          { value: 'journal', label: 'In a journal' },
        ]}
        value={value}
        onChange={setValue}
      />
    </div>
  );
}

export function LockedWhileSaving() {
  return (
    <div className='max-w-sm'>
      <SegmentedSwitch<'task' | 'journal' | 'contact'>
        label='What to create'
        options={[
          { value: 'task', label: 'Task', icon: ListTodo },
          { value: 'journal', label: 'Journal', icon: BookOpen },
          { value: 'contact', label: 'Contact', icon: User },
        ]}
        value='task'
        onChange={() => {}}
        locked
      />
    </div>
  );
}
