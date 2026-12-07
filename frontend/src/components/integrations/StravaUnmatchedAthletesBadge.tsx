'use client';

import { useState } from 'react';
import {
  useJournalUnmatchedStravaAthletes,
  useCreateStravaMapping,
} from '@/lib/api/integrations';
import { Button } from '@/components/ui/button';
import { useReturnFocus } from '@/hooks/useReturnFocus';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { ContactSearchCombobox } from '@/components/contacts/ContactSearchCombobox';
import { ContactResource } from '@/types/contacts';
import { Activity } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { useQueryClient } from '@tanstack/react-query';
import { journalKeys } from '@/lib/api/journals';
import { invalidateAfterMutation } from '@/lib/api/invalidate-after-mutation';

interface StravaUnmatchedAthletesBadgeProps {
  readonly journalId: string;
  readonly returnFocusTo?: (() => HTMLElement | null) | undefined;
}

export function StravaUnmatchedAthletesBadge({
  journalId,
  returnFocusTo,
}: StravaUnmatchedAthletesBadgeProps) {
  const queryClient = useQueryClient();
  const { data, isLoading } = useJournalUnmatchedStravaAthletes(journalId);
  const createMapping = useCreateStravaMapping();

  const [selectedAthlete, setSelectedAthlete] = useState<{
    id: string;
    name: string;
  } | null>(null);
  const [isLinking, setIsLinking] = useState(false);
  const returnFocus = useReturnFocus(selectedAthlete !== null, returnFocusTo);
  const athletes = isLoading ? [] : (data?.data ?? []);

  const linkParticipant = async (
    athlete: { id: string; name: string },
    contact: ContactResource
  ) => {
    setIsLinking(true);
    try {
      await createMapping.mutateAsync({
        strava_athlete_id: athlete.id,
        strava_athlete_name: athlete.name,
        contact_id: Number(contact.id),
      });
      await invalidateAfterMutation(
        queryClient,
        { queryKey: ['integrations', 'strava', 'unmatched', journalId] },
        // Invalidate journal details since a participant was likely added
        { queryKey: journalKeys.detail(journalId) }
      );
      setSelectedAthlete(null);
    } catch {
      // useCreateStravaMapping reports the failure.
    } finally {
      setIsLinking(false);
    }
  };

  return (
    <>
      {athletes.length > 0 && (
        <div className='flex flex-col gap-2'>
          <div className='text-muted-foreground text-sm font-medium'>
            Unmatched Strava Athletes
          </div>
          <div className='flex flex-wrap gap-2'>
            {athletes.map(athlete => (
              <Badge
                key={athlete.id}
                variant='secondary'
                className='hover:bg-secondary/80 flex h-auto min-h-11 max-w-full cursor-pointer items-center gap-1.5 sm:min-h-0'
                asChild
              >
                <button
                  type='button'
                  onClick={() =>
                    setSelectedAthlete({
                      id: athlete.attributes.strava_athlete_id,
                      name: athlete.attributes.strava_athlete_name,
                    })
                  }
                >
                  <Activity className='h-3 w-3 shrink-0' />
                  <span className='truncate'>
                    {athlete.attributes.strava_athlete_name}
                  </span>
                  <span className='text-primary ml-1 text-xs underline underline-offset-2'>
                    Link
                  </span>
                </button>
              </Badge>
            ))}
          </div>
        </div>
      )}

      <Dialog
        open={!!selectedAthlete}
        onOpenChange={open => {
          if (!open && !isLinking) setSelectedAthlete(null);
        }}
      >
        <DialogContent onCloseAutoFocus={returnFocus}>
          <DialogHeader>
            <DialogTitle>Link Strava Athlete</DialogTitle>
            <DialogDescription>
              Select a contact to link with Strava athlete &quot;
              {selectedAthlete?.name}&quot;. This will add the contact to all
              past and future journals involving this athlete.
            </DialogDescription>
          </DialogHeader>

          <div className='py-4'>
            <ContactSearchCombobox
              onSelect={contact => {
                if (selectedAthlete) {
                  void linkParticipant(selectedAthlete, contact);
                }
              }}
              placeholder='Search contacts...'
              disabled={isLinking}
            />
          </div>

          <div className='flex justify-end'>
            <Button
              variant='outline'
              disabled={isLinking}
              onClick={() => setSelectedAthlete(null)}
            >
              Cancel
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
