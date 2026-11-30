import type { Metadata } from 'next';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { TasksOverview } from '@/components/tasks/TasksOverview';

export const metadata: Metadata = {
  title: 'Tasks',
};

export default function TasksRoute() {
  return (
    <AuthGuard>
      <TasksOverview />
    </AuthGuard>
  );
}
