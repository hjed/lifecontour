import type { Metadata, Viewport } from 'next/types';
import { Inter } from 'next/font/google';
import './globals.css';
import { Providers } from '@/lib/providers';
import { BottomTabBar, Header, DesktopSidebar } from '@/components/layout';
import { SidebarProvider } from '@/contexts/SidebarContext';
import { Breadcrumb } from '@/components/navigation/Breadcrumb';
import { APP_NAME, APP_TAGLINE } from '@/lib/constants';
import { PALETTE_BOOTSTRAP_SCRIPT } from '@/lib/theme/palettes';

const inter = Inter({ subsets: ['latin'] });

export const metadata: Metadata = {
  title: { default: APP_NAME, template: `%s | ${APP_NAME}` },
  description: APP_TAGLINE,
  robots: 'noindex, nofollow', // Self-hosted instances hold personal data
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  // Lets the page reach under a notch and the home indicator, so
  // env(safe-area-inset-*) reports them and the chrome can pad around them.
  viewportFit: 'cover',
};

export default function RootLayout({
  children,
}: {
  readonly children: React.ReactNode;
}) {
  return (
    <html lang='en-AU' suppressHydrationWarning>
      <head>
        {/* Paints the cached colour palette before first paint so a returning
            visit never flashes the default one; the account's value replaces
            it once the settings read lands (PaletteProvider). */}
        <script
          dangerouslySetInnerHTML={{ __html: PALETTE_BOOTSTRAP_SCRIPT }}
        />
      </head>
      <body className={inter.className}>
        <div className='bg-background min-h-screen pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)] font-sans antialiased'>
          <Providers>
            <SidebarProvider>
              <Header />
              <DesktopSidebar />
              <main className='md:pl-64'>
                <div className='container mx-auto px-4 py-6'>
                  <Breadcrumb className='mb-4' />
                  {children}
                </div>
              </main>
              <BottomTabBar />
            </SidebarProvider>
          </Providers>
        </div>
      </body>
    </html>
  );
}
