import type { Metadata } from 'next';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { AppMoreMenu } from './more-groups';

export const metadata: Metadata = {
  title: 'More',
};

export default function MoreRoute() {
  return (
    <AuthGuard>
      <AppMoreMenu />
    </AuthGuard>
  );
}
