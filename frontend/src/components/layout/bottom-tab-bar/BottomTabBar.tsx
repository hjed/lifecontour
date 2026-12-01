'use client';

/**
 * The phone tab bar: one tap to each top-level section, and More for the
 * rest. Below `md` only; the desktop keeps the sidebar.
 *
 * The bar is fixed to the bottom edge, so it renders an in-flow spacer of the
 * same height: the end of every page can scroll clear of it, which keeps it
 * off a page's last control (a list's add row, the journal editor). Its
 * height is the tabs' 3.5rem, the bar's 1px top border and the safe area.
 *
 * While the user types into the page the bar is hidden, out of the way of the
 * on-screen keyboard. It stays mounted, and the spacer stays, so nothing it
 * opened is lost and the page does not jump.
 */

import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { useAuth } from '@/lib/auth/AuthProvider';
import { cn } from '@/lib/utils';

import { NavigationSheet } from '../Sidebar';
import {
  BOTTOM_TABS,
  activeTabId,
  type BottomTab,
  type SectionTab,
  type SectionTabId,
} from './tabs';
import { useTypingOnPage } from './useTypingOnPage';

const TAB_CLASSES =
  'relative flex min-h-14 w-full flex-col items-center justify-center gap-0.5 px-1 text-xs font-medium transition-colors focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset';

function TabContent({ tab }: { readonly tab: BottomTab }) {
  const Icon = tab.icon;
  return (
    <>
      <Icon className='size-5' aria-hidden='true' />
      {tab.label}
    </>
  );
}

/**
 * `page` on the section's own root, `true` anywhere under it: on a journal's
 * page the Journals tab marks the current section, not the current page.
 */
function currentMark(
  tab: SectionTab,
  current: SectionTabId | null,
  pathname: string | null
): 'page' | 'true' | undefined {
  if (current !== tab.id) return undefined;
  return pathname === tab.href ? 'page' : 'true';
}

export function BottomTabBar() {
  const { state } = useAuth();
  const pathname = usePathname();
  const typing = useTypingOnPage();

  if (!state.isAuthenticated) return null;

  const current = activeTabId(pathname ?? '');

  return (
    <>
      <div
        aria-hidden='true'
        className='h-[calc(3.5rem+1px+env(safe-area-inset-bottom))] md:hidden'
      />
      <nav
        aria-label='Main sections'
        data-testid='bottom-tab-bar'
        hidden={typing}
        className='bg-background border-border fixed inset-x-0 bottom-0 z-40 border-t pr-[env(safe-area-inset-right)] pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] md:hidden'
      >
        <ul className='grid grid-cols-5'>
          {BOTTOM_TABS.map(tab => (
            <li key={tab.id} className='flex'>
              {tab.kind === 'link' ? (
                <Link
                  href={tab.href}
                  aria-current={currentMark(tab, current, pathname)}
                  data-current={current === tab.id || undefined}
                  className={cn(
                    TAB_CLASSES,
                    'text-muted-foreground hover:text-foreground',
                    'data-current:text-primary data-current:font-semibold',
                    'data-current:before:bg-primary data-current:before:absolute data-current:before:inset-x-4 data-current:before:top-0 data-current:before:h-0.5 data-current:before:rounded-full'
                  )}
                >
                  <TabContent tab={tab} />
                </Link>
              ) : (
                <NavigationSheet
                  trigger={
                    <button
                      type='button'
                      className={cn(
                        TAB_CLASSES,
                        'text-muted-foreground hover:text-foreground'
                      )}
                    >
                      <TabContent tab={tab} />
                    </button>
                  }
                />
              )}
            </li>
          ))}
        </ul>
      </nav>
    </>
  );
}
