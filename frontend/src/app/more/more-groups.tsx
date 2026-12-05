'use client';

import { Mountain, Plug, Star, Tag } from 'lucide-react';
import { ContactTagsSheet } from '@/components/contacts/ContactTagsSheet';
import { JournalTagsSheet } from '@/components/journals/JournalTagsSheet';
import { MoreMenu, type MoreGroup } from '@/components/layout/more';

const MORE_GROUPS: readonly MoreGroup[] = [
  {
    title: 'Journals',
    items: [
      {
        kind: 'sheet',
        label: 'Journal tags',
        icon: Tag,
        Sheet: JournalTagsSheet,
      },
      {
        kind: 'link',
        label: 'Outdoor logbook',
        icon: Mountain,
        href: '/journals/outdoor-logbook',
      },
    ],
  },
  {
    title: 'Contacts',
    items: [
      {
        kind: 'link',
        label: 'Favourites',
        icon: Star,
        href: '/contacts/favourites',
      },
      {
        kind: 'sheet',
        label: 'Contact tags',
        icon: Tag,
        Sheet: ContactTagsSheet,
      },
    ],
  },
  {
    title: 'App',
    items: [
      {
        kind: 'link',
        label: 'Integrations',
        icon: Plug,
        href: '/integrations',
      },
    ],
  },
];

/** The More page's menu, bound to the app's sections. */
export function AppMoreMenu() {
  return <MoreMenu groups={MORE_GROUPS} />;
}
