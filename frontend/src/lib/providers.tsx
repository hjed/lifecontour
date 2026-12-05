'use client';

/**
 * Application providers for TanStack Query, authentication, and other global state.
 *
 * This component wraps the entire application with necessary providers
 * following the AI guidelines for clean dependency injection.
 */

import { QueryClientProvider } from '@tanstack/react-query';
import { ReactQueryDevtools } from '@tanstack/react-query-devtools';
import { ThemeProvider } from 'next-themes';
import { useState } from 'react';
import { WriteConflictDialog } from '@/components/shared/WriteConflictDialog';
import { Toaster } from '@/components/ui/sonner';
import { AuthProvider } from '@/lib/auth/AuthProvider';
import { createAppQueryClient } from '@/lib/query-client';
import { PaletteProvider } from '@/lib/theme/PaletteProvider';

interface ProvidersProps {
  children: React.ReactNode;
}

export function Providers({ children }: ProvidersProps) {
  // Create QueryClient with optimized settings for AI assistant understanding
  const [queryClient] = useState(createAppQueryClient);

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider
        attribute='class'
        defaultTheme='system'
        enableSystem
        disableTransitionOnChange
      >
        <AuthProvider>
          {/* The account's colour palette (data-palette on <html>); light/dark
              is the .dark class, see lib/theme/colour-mode.ts. */}
          <PaletteProvider>{children}</PaletteProvider>

          {/* Toast notifications */}
          {/* Colours come from ui/sonner.tsx, which maps sonner's
              --normal-* variables onto the app's theme tokens. */}
          <Toaster position='top-right' toastOptions={{ duration: 4000 }} />

          {/* Writes refused because the record changed elsewhere (412) */}
          <WriteConflictDialog />

          {/* React Query DevTools - only in development */}
          {process.env.NODE_ENV === 'development' && (
            // In the page's flow, not floating over the phone tab bar's More,
            // and in the content column, not over the fixed desktop sidebar.
            <div className='md:pl-64'>
              <ReactQueryDevtools
                initialIsOpen={false}
                buttonPosition='relative'
              />
            </div>
          )}
        </AuthProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
