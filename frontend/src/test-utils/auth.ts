import type { AuthContextValue } from '@/types/auth';

/**
 * What `useAuth` returns once the session check has settled, signed in or
 * out. Only `state` is filled: it is all the sidebar reads.
 */
export function settledAuth(isAuthenticated: boolean): AuthContextValue {
  return {
    state: { user: null, isLoading: false, isAuthenticated },
  } as unknown as AuthContextValue;
}
