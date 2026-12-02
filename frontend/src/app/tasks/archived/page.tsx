import type { Metadata } from 'next';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { ArchivedTaskLists } from '@/components/tasks/ArchivedTaskLists';

export const metadata: Metadata = {
  title: 'Archived lists',
};

export default function ArchivedTaskListsRoute() {
  return (
    <AuthGuard>
      <ArchivedTaskLists />
    </AuthGuard>
  );
}
