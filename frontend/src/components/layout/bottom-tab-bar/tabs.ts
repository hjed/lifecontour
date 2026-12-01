/**
 * The phone tab bar's entries, in bar order.
 *
 * One list, so a further top-level section (a note) is one more entry. More
 * is the overflow: it opens the navigation sheet rather than a page.
 */

import type { Route } from 'next';
import { BookOpen, Home, ListTodo, Menu, Users } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

export type SectionTabId = 'home' | 'journals' | 'tasks' | 'contacts';
export type BottomTabId = SectionTabId | 'more';

interface TabBase {
  readonly label: string;
  readonly icon: LucideIcon;
}

export interface SectionTab extends TabBase {
  readonly kind: 'link';
  readonly id: SectionTabId;
  readonly href: Route;
}

export interface MoreTab extends TabBase {
  readonly kind: 'more';
  readonly id: 'more';
}

export type BottomTab = SectionTab | MoreTab;

export const BOTTOM_TABS: readonly BottomTab[] = [
  { kind: 'link', id: 'home', label: 'Home', icon: Home, href: '/' },
  {
    kind: 'link',
    id: 'journals',
    label: 'Journals',
    icon: BookOpen,
    href: '/journals',
  },
  { kind: 'link', id: 'tasks', label: 'Tasks', icon: ListTodo, href: '/tasks' },
  {
    kind: 'link',
    id: 'contacts',
    label: 'Contacts',
    icon: Users,
    href: '/contacts',
  },
  { kind: 'more', id: 'more', label: 'More', icon: Menu },
];

function isInSection(pathname: string, href: Route): boolean {
  if (href === '/') return pathname === '/';
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** The section the page at `pathname` belongs to, or null outside the four. */
export function activeTabId(pathname: string): SectionTabId | null {
  for (const tab of BOTTOM_TABS) {
    if (tab.kind === 'link' && isInSection(pathname, tab.href)) return tab.id;
  }
  return null;
}
