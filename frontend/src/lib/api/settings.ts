/**
 * User settings API client + React Query hooks.
 *
 * Persists the user's default timezone on the backend so it can be used by
 * server-side AI prompt generation, and the default country used to fill in
 * imported addresses that have none. A localStorage cache is kept in sync so
 * the synchronous {@link getDefaultTimezone} helper (used when creating new
 * events) reflects the latest value without an async fetch.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import {
  DEFAULT_PALETTE,
  applyPalette,
  isThemePalette,
  type ThemePalette,
} from '@/lib/theme/palettes';
import type { JsonApiErrorResponse } from '@/types/api';
import type {
  UserSettingsAttributes,
  UserSettingsPatch,
  UserSettingsResponse,
} from '@/types/settings';
import { invalidateAfterMutation } from './invalidate-after-mutation';
// `journalKeys` comes from `./journal-keys` rather than `./journals`, which
// imports *this* module — see that file's header for the cycle it removes.
import { journalKeys } from './journal-keys';
import { journalRefReaders } from './journal-ref-readers';

const USER_SETTINGS_ENDPOINT = '/api/user-settings';

/** localStorage key shared with the timezone settings UI as a cache. */
export const TIMEZONE_STORAGE_KEY = 'pms-default-timezone';

export const userSettingsKeys = {
  all: ['user-settings'] as const,
  detail: () => [...userSettingsKeys.all, 'detail'] as const,
};

/** The zone the browser reports. `'UTC'` during SSR, where there is none. */
export function getBrowserTimezone(): string {
  if (typeof window === 'undefined') {
    return 'UTC';
  }
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/**
 * The user's default timezone from the localStorage cache, falling back to the
 * browser's. Synchronous, so a caller can use it without awaiting the settings
 * read — and so it can be reached from `lib/` without importing a component.
 *
 * It lives here rather than beside the settings UI that writes it because the
 * cache key does, and because `lib/api/` must not depend on `components/`.
 *
 * A caller that *can* see the settings read should prefer
 * {@link useUserTimezone}: this answer is a guess, and a guess is only the
 * right thing while the real answer is still in flight.
 */
export function getDefaultTimezone(): string {
  if (typeof window === 'undefined') {
    return 'UTC';
  }
  const stored = localStorage.getItem(TIMEZONE_STORAGE_KEY);
  return stored || getBrowserTimezone();
}

/** Write the timezone to the localStorage cache (no-op during SSR). */
export function cacheTimezone(timezone: string): void {
  if (typeof window === 'undefined') return;
  localStorage.setItem(TIMEZONE_STORAGE_KEY, timezone);
}

/**
 * Drop the cached timezone. Called on logout: the cache is keyed by browser,
 * not by account, so left in place it would answer for whoever signs in next —
 * indefinitely, for a user who has configured no zone of their own.
 */
export function clearCachedTimezone(): void {
  if (typeof window === 'undefined') return;
  localStorage.removeItem(TIMEZONE_STORAGE_KEY);
}

export async function fetchUserSettings(): Promise<UserSettingsResponse> {
  const response = await fetch(USER_SETTINGS_ENDPOINT, {
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
  });

  if (!response.ok) {
    const errorData: JsonApiErrorResponse = await response.json();
    throw new Error(
      errorData.errors?.[0]?.detail || 'Failed to load user settings'
    );
  }

  return response.json();
}

/** PATCH the fields `patch` names; the others are left as they are. */
export async function updateUserSettings(
  patch: UserSettingsPatch,
  fallbackError = 'Failed to save settings'
): Promise<UserSettingsResponse> {
  const response = await fetch(USER_SETTINGS_ENDPOINT, {
    method: 'PATCH',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(patch),
  });

  if (!response.ok) {
    const errorData: JsonApiErrorResponse = await response.json();
    throw new Error(errorData.errors?.[0]?.detail || fallbackError);
  }

  return response.json();
}

interface UseUserSettingsOptions {
  /**
   * `false` holds the read, e.g. for a caller mounted app-wide that has no
   * signed-in user yet (the read would only 401).
   */
  enabled?: boolean;
}

/**
 * Store the fields a settings save owns, keeping the rest of the cached row.
 *
 * The two settings cards save independently, and each response carries every
 * field as the server held it when *that* request ran. Seeding the whole
 * response would let a slower save restore a value the other card has since
 * changed — an old timezone (then copied into the timezone cache) or an old
 * palette (then repainted).
 */
function storeSavedSettings(
  queryClient: ReturnType<typeof useQueryClient>,
  response: UserSettingsResponse,
  fields: readonly (keyof UserSettingsAttributes)[]
): void {
  queryClient.setQueryData<UserSettingsResponse>(
    userSettingsKeys.detail(),
    cached => {
      if (!cached) {
        return response;
      }
      const saved = Object.fromEntries(
        fields.map(field => [field, response.data.attributes[field]])
      );
      return {
        ...cached,
        data: {
          ...cached.data,
          attributes: { ...cached.data.attributes, ...saved },
        },
      };
    }
  );
}

export function useUserSettings({
  enabled = true,
}: UseUserSettingsOptions = {}) {
  return useQuery({
    queryKey: userSettingsKeys.detail(),
    queryFn: fetchUserSettings,
    staleTime: 10 * 60 * 1000, // 10 minutes
    enabled,
  });
}

/**
 * The zone to anchor a user-facing day boundary on.
 *
 * A journal's `event_date_range` bounds are stored as the UTC instant of
 * midnight *on some day in some zone*, and which zone that is has to be the
 * same one on the way in and on the way out or an untouched range drifts a
 * calendar day (issue #1401). The browser's zone cannot be that anchor — it
 * changes when the user travels — so the configured zone wins whenever there
 * is one.
 *
 * **The cache is a stand-in for a read that has not landed, and nothing more.**
 * Once the settings read resolves it is the answer, including when it answers
 * `null`: a user who has configured nothing gets the *browser's* zone, not
 * whatever `pms-default-timezone` happens to hold. That distinction is the
 * whole reason the API's `timezone` is nullable rather than defaulting to
 * `'UTC'`, and skipping it would undo it — the key is keyed by browser rather
 * than by account, so a stale value would otherwise anchor an unconfigured
 * user's writes in the previous account's zone for as long as they used that
 * browser. (Logout clears it too, via {@link clearCachedTimezone}, for the
 * callers that cannot see the read at all.)
 */
export function useUserTimezone(): string {
  const { data, isPending } = useUserSettings();

  if (isPending) {
    return getDefaultTimezone();
  }
  return data?.data.attributes.timezone ?? getBrowserTimezone();
}

/**
 * The zone a journal's `event_date_range` bounds are anchored in.
 *
 * The event's **own** recorded zone wins whenever it has one, because
 * `journal_calendar_info.timezone` is the zone the readers on the other side
 * interpret those bounds through — `event_date_in_timezone`,
 * `journal_write_service`, the Google worker's `google_event_times` and the
 * agenda query's `AT TIME ZONE COALESCE(tz.name, 'UTC')`. Bounds anchored in a
 * zone the row does not record are read as the wrong calendar day by every one
 * of them, and for an imported timed event, re-declaring the zone to match the
 * anchor would be worse still: its clock times are local to that zone, so
 * changing it moves the event in absolute time and pushes that move to Google.
 *
 * Only when the journal records nothing does the user's zone apply — and a new
 * event records the user's zone, so for anything created here the two agree.
 *
 * It is a named rule rather than an expression spelled out at each site
 * because the read path and the write path disagreeing about the zone *is* the
 * defect (issue #1401): they must resolve it identically or a range nobody
 * touched moves a day on save.
 */
export function journalTimezone(
  eventTimezone: string | null | undefined,
  userTimezone: string
): string {
  return eventTimezone || userTimezone;
}

/** {@link journalTimezone}, reading the user's zone from the settings query. */
export function useJournalTimezone(eventTimezone?: string | null): {
  timezone: string;
  userTimezone: string;
} {
  const userTimezone = useUserTimezone();
  return {
    timezone: journalTimezone(eventTimezone, userTimezone),
    userTimezone,
  };
}

/**
 * Save the timezone and default country in one PATCH. Send only the fields the
 * user changed: the timezone cannot be cleared, so sending a zone the user
 * never chose would turn "not set" into a choice for good (issue #1401).
 */
export function useUpdateLocalisation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (patch: UserSettingsPatch) =>
      updateUserSettings(patch, 'Failed to save localisation settings'),
    onSuccess: response => {
      // Typed nullable because a *read* can answer "not set"; a PUT echoes the
      // value it just saved, so this branch is the type system's, not a case.
      const saved = response.data.attributes.timezone;
      if (saved) {
        cacheTimezone(saved);
      }
      // Seeded, not merely invalidated. The invalidation below is
      // fire-and-forget, so until its refetch lands the query still holds the
      // zone the user has just replaced — and a non-null stored value outranks
      // everything else in `useUserTimezone`. Without this, a journal saved in
      // that window is anchored in the old zone despite a successful save.
      storeSavedSettings(queryClient, response, [
        'timezone',
        'default_country',
      ]);
      // **Changing the zone changes what the server thinks "today" is**, and
      // two answers are derived from that rather than stored: whether a task
      // has *lapsed*, and the journal list's `tasks_due_count`, which is the
      // same rule applied to a whole page. Both are already cached under the
      // app-wide five-minute `staleTime`, so without naming them here a user
      // who corrects their timezone keeps being shown verdicts reached in the
      // old one — including a badge for a commitment that has just lapsed.
      //
      // `journalKeys.lists()` is the reachable set on the journal side: only
      // the list endpoint computes the count. `journalRefReaders()` is the whole
      // task side, because every task read carries `lapsed` and `lapse_reason`,
      // and every task list, whose `associated_journal.date` is the zone's day.
      //
      // One call rather than several: the key sets must all be cancelled before
      // any is invalidated, or the later ones stay exposed to the #1203 race.
      void invalidateAfterMutation(
        queryClient,
        { queryKey: userSettingsKeys.all },
        { queryKey: journalKeys.lists() },
        ...journalRefReaders()
      );
      toast.success('Localisation settings saved');
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });
}

/**
 * Save the colour palette on the account.
 *
 * Repaints at once rather than waiting for the PATCH, and puts the previous
 * palette back if it fails. Reads in flight are cancelled so an older answer
 * cannot overwrite the save, and only `theme_palette` is stored from the
 * response (see {@link storeSavedSettings}). On success the cache is updated, and
 * `PaletteProvider` mirrors the saved value to localStorage from there.
 * Nothing else is invalidated: unlike the timezone, the palette changes no
 * answer the server derives.
 */
export function useUpdateAppearance() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (palette: ThemePalette) =>
      updateUserSettings(
        { theme_palette: palette === DEFAULT_PALETTE ? null : palette },
        'Failed to save the colour palette'
      ),
    onMutate: async (palette: ThemePalette) => {
      // A settings read already in flight predates this save; let it land and
      // it would put the old palette back.
      await queryClient.cancelQueries({ queryKey: userSettingsKeys.detail() });
      const stored = queryClient.getQueryData<UserSettingsResponse>(
        userSettingsKeys.detail()
      )?.data.attributes.theme_palette;
      applyPalette(palette);
      return { previous: isThemePalette(stored) ? stored : DEFAULT_PALETTE };
    },
    onSuccess: async response => {
      // And one started while the PATCH was in flight is no fresher.
      await queryClient.cancelQueries({ queryKey: userSettingsKeys.detail() });
      storeSavedSettings(queryClient, response, ['theme_palette']);
    },
    onError: (error: Error, _palette, context) => {
      // Logout clears every query and resets the palette; a save that fails
      // after it must not paint the signed-out page in the old account's.
      const signedOut =
        queryClient.getQueryData(userSettingsKeys.detail()) === undefined;
      if (!signedOut) {
        applyPalette(context?.previous ?? DEFAULT_PALETTE);
      }
      toast.error(error.message);
    },
  });
}
