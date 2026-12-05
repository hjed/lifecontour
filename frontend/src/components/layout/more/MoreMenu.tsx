'use client';

import { useId } from 'react';
import { DarkThemeSwitch } from './DarkThemeSwitch';
import { MoreAccountCard } from './MoreAccountCard';
import { MoreRow } from './MoreRow';
import type { MoreGroup } from './types';

/**
 * The phone's More page: the account, the destinations that have no tab of
 * their own, and the dark theme. The groups come from the route, which binds
 * the feature sheets.
 */
export function MoreMenu({
  groups,
}: {
  readonly groups: readonly MoreGroup[];
}) {
  return (
    <div className='mx-auto flex w-full max-w-xl min-w-0 flex-col gap-5 px-4 py-4'>
      <h1 className='text-xl font-semibold'>More</h1>
      <MoreAccountCard />
      {groups.map(group => (
        <MoreGroupSection key={group.title} group={group} />
      ))}
      <DarkThemeSwitch />
    </div>
  );
}

function MoreGroupSection({ group }: { readonly group: MoreGroup }) {
  const headingId = useId();

  return (
    <section aria-labelledby={headingId}>
      <h2
        id={headingId}
        className='text-muted-foreground mb-1 text-[13px] leading-[18px] font-semibold'
      >
        {group.title}
      </h2>
      <ul className='border-t'>
        {group.items.map(item => (
          <li key={item.label} className='border-b'>
            <MoreRow destination={item} />
          </li>
        ))}
      </ul>
    </section>
  );
}
