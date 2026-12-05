import type { ReactElement } from 'react';
import { Mountain, Plug, Star, Tag } from 'lucide-react';
import {
  BottomTabBar,
  MoreMenu,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
  type MoreGroup,
} from 'lifecontour-frontend';

/**
 * Stands in for a section's tag sheet (the app binds `JournalTagsSheet` and
 * `ContactTagsSheet`, which the kit leaves out): it opens from the row it is
 * given, as they do.
 */
function PreviewTagsSheet({ trigger }: { readonly trigger: ReactElement }) {
  return (
    <Sheet>
      <SheetTrigger asChild>{trigger}</SheetTrigger>
      <SheetContent side='bottom' className='p-4'>
        <SheetTitle>Tags</SheetTitle>
        <SheetDescription>Tap a tag to filter.</SheetDescription>
      </SheetContent>
    </Sheet>
  );
}

const GROUPS: readonly MoreGroup[] = [
  {
    title: 'Journals',
    items: [
      {
        kind: 'sheet',
        label: 'Journal tags',
        icon: Tag,
        Sheet: PreviewTagsSheet,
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
        Sheet: PreviewTagsSheet,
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

/** A transformed frame holds the fixed tab bar inside the card. */
const frame = {
  position: 'relative' as const,
  transform: 'translateZ(0)',
  height: '844px',
  overflow: 'hidden',
};

/**
 * The phone's More page above the tab bar: the account card, the groups of
 * destinations with no tab of their own, and the Dark theme switch. Rows are
 * links, or open a sheet in place (the tag rows).
 */
export function Default() {
  return (
    <div style={frame} className='bg-background text-foreground'>
      <main>
        <MoreMenu groups={GROUPS} />
      </main>
      <BottomTabBar />
    </div>
  );
}
