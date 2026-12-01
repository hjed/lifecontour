import { settledAuth } from '@/test-utils/auth';

/**
 * `jest.mock('@/lib/auth/AuthProvider')` for tests that render the sidebar
 * signed in. The provider stays real, for test wrappers that mount it.
 */
export const { AuthProvider } =
  jest.requireActual<typeof import('../AuthProvider')>('../AuthProvider');

export const useAuth = jest.fn(() => settledAuth(true));
