/**
 * The phone tab bar's entries, in bar order.
 *
 * One list, so a further top-level section (a note) is one more entry. More
 * is the overflow: its page holds what has no tab of its own.
 */

import type { Route } from 'next';
import { BookOpen, Home, ListTodo, Menu, Users } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import { isInSection } from '@/lib/is-in-section';

export type BottomTabId = 'home' | 'journals' | 'tasks' | 'contacts' | 'more';

export interface BottomTab {
  readonly id: BottomTabId;
  readonly label: string;
  readonly icon: LucideIcon;
  readonly href: Route;
  /** Pages outside `href` that only this tab leads to on a phone. */
  readonly alsoCovers?: readonly Route[];
}

export const BOTTOM_TABS: readonly BottomTab[] = [
  { id: 'home', label: 'Home', icon: Home, href: '/' },
  { id: 'journals', label: 'Journals', icon: BookOpen, href: '/journals' },
  { id: 'tasks', label: 'Tasks', icon: ListTodo, href: '/tasks' },
  { id: 'contacts', label: 'Contacts', icon: Users, href: '/contacts' },
  {
    id: 'more',
    label: 'More',
    icon: Menu,
    href: '/more',
    alsoCovers: ['/settings', '/integrations'],
  },
];

/** The tab the page at `pathname` belongs to, or null if none leads to it. */
export function activeTabId(pathname: string): BottomTabId | null {
  const tab = BOTTOM_TABS.find(({ href, alsoCovers = [] }) =>
    [href, ...alsoCovers].some(root => isInSection(pathname, root))
  );
  return tab?.id ?? null;
}
