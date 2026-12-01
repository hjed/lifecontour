import { BottomTabBar } from 'lifecontour-frontend';

/**
 * The bar is `fixed` to the bottom of the viewport. A transformed frame
 * becomes the containing block for that fixed positioning, so the card shows
 * the bar along the bottom of a phone-sized page instead of escaping it.
 */
const frame = {
  position: 'relative' as const,
  transform: 'translateZ(0)',
  height: '720px',
  overflow: 'hidden',
};

/**
 * On a journal page: Journals is the current section. More opens the
 * navigation sheet; the bar steps aside while the user types into the page.
 */
export function Default() {
  return (
    <div style={frame} className='bg-background'>
      <main className='px-4 py-6'>
        <h1 className='text-lg font-semibold'>Journals</h1>
        <p className='text-muted-foreground text-sm'>
          24 entries logged since 1 May 2024.
        </p>
      </main>
      <BottomTabBar />
    </div>
  );
}
