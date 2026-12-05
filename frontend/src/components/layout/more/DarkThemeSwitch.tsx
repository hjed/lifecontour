'use client';

import { useId } from 'react';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { setDarkMode, useDarkMode } from '@/lib/theme/colour-mode';

/** This device's light/dark mode, kept in step with the header's toggle. */
export function DarkThemeSwitch() {
  const id = useId();
  const isDark = useDarkMode();

  return (
    <div className='flex min-h-11 items-center gap-3'>
      <Label htmlFor={id} className='flex-1 text-[15px] font-normal'>
        Dark theme
      </Label>
      <Switch id={id} checked={isDark} onCheckedChange={setDarkMode} />
    </div>
  );
}
