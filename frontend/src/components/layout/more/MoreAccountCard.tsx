'use client';

import Link from 'next/link';
import { ChevronRight } from 'lucide-react';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { useAuth } from '@/lib/auth/AuthProvider';
import { userInitials } from '@/lib/auth/user-initials';

/** The signed-in user, linking to their account settings. */
export function MoreAccountCard() {
  const { user } = useAuth().state;
  if (!user) {
    return null;
  }

  return (
    <Link
      href='/settings'
      className='bg-card text-card-foreground hover:bg-accent/50 focus-visible:ring-ring/50 flex min-w-0 items-center gap-3 rounded-xl border p-3 outline-none focus-visible:ring-3'
    >
      <Avatar className='size-11' aria-hidden='true'>
        <AvatarImage src={user.avatar_url || undefined} alt='' />
        <AvatarFallback className='bg-secondary text-secondary-foreground font-semibold'>
          {userInitials(user)}
        </AvatarFallback>
      </Avatar>
      <span className='flex min-w-0 flex-1 flex-col'>
        <span className='truncate font-semibold'>
          {user.name || user.email}
        </span>
        <span className='text-muted-foreground text-[13px] leading-[18px]'>
          Account and settings
        </span>
      </span>
      <ChevronRight
        className='text-muted-foreground size-4 shrink-0'
        aria-hidden='true'
      />
    </Link>
  );
}
