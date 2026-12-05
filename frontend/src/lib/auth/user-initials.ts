import type { SessionUser } from '@/types/auth';

export function userInitials(user: Pick<SessionUser, 'name' | 'email'>) {
  if (user.name) {
    return user.name
      .split(' ')
      .map(part => part[0])
      .join('')
      .toUpperCase()
      .slice(0, 2);
  }
  return user.email.slice(0, 2).toUpperCase() || 'U';
}
