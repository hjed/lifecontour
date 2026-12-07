/** @jest-environment jsdom */
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StravaUnmatchedAthletesBadge } from '../StravaUnmatchedAthletesBadge';
import { renderWithProviders } from '@/test-utils';
import {
  useCreateStravaMapping,
  useJournalUnmatchedStravaAthletes,
} from '@/lib/api/integrations';
import { invalidateAfterMutation } from '@/lib/api/invalidate-after-mutation';

jest.mock('@/lib/api/integrations', () => ({
  useJournalUnmatchedStravaAthletes: jest.fn(),
  useCreateStravaMapping: jest.fn(),
}));

jest.mock('@/lib/api/invalidate-after-mutation', () => ({
  invalidateAfterMutation: jest.fn(),
}));

jest.mock('@/components/contacts/ContactSearchCombobox', () => ({
  ContactSearchCombobox: ({
    onSelect,
    disabled,
  }: {
    onSelect: (contact: { id: string }) => void;
    disabled?: boolean;
  }) => (
    <button
      type='button'
      disabled={disabled}
      onClick={() => onSelect({ id: '42' })}
    >
      Pick Jane Doe
    </button>
  ),
}));

interface PendingLink {
  readonly succeed: () => Promise<void>;
  readonly fail: () => Promise<void>;
}

const links: PendingLink[] = [];
const mutateAsync = jest.fn(
  () =>
    new Promise<void>((resolve, reject) => {
      links.push({
        succeed: () => act(async () => resolve()),
        fail: () => act(async () => reject(new Error('Strava is down'))),
      });
    })
);

function athlete(id: string, name: string) {
  return {
    id,
    attributes: { strava_athlete_id: id, strava_athlete_name: name },
  };
}

function mockAthletes(athletes: ReturnType<typeof athlete>[]) {
  (useJournalUnmatchedStravaAthletes as jest.Mock).mockReturnValue({
    isLoading: false,
    data: { data: athletes },
  });
}

function renderBadge(athletes: ReturnType<typeof athlete>[]) {
  mockAthletes(athletes);
  renderWithProviders(<StravaUnmatchedAthletesBadge journalId='1' />);
  return userEvent.setup();
}

async function pickContactFor(
  user: ReturnType<typeof userEvent.setup>,
  athleteName: string
) {
  await user.click(
    screen.getByRole('button', { name: new RegExp(athleteName) })
  );
  await user.click(
    await screen.findByRole('button', { name: 'Pick Jane Doe' })
  );
}

const picker = () => screen.getByRole('button', { name: 'Pick Jane Doe' });

beforeEach(() => {
  jest.clearAllMocks();
  links.length = 0;
  (invalidateAfterMutation as jest.Mock).mockResolvedValue(undefined);
  (useCreateStravaMapping as jest.Mock).mockReturnValue({
    mutateAsync,
    isPending: false,
  });
});

describe('StravaUnmatchedAthletesBadge focus on close', () => {
  it('returns focus to the athlete badge when the dialog is dismissed', async () => {
    const user = renderBadge([athlete('99', 'Sam Rider')]);
    const badge = screen.getByRole('button', { name: /Sam Rider/ });

    await user.click(badge);
    await screen.findByRole('dialog', { name: 'Link Strava Athlete' });
    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(badge).toHaveFocus());
  });

  it.each([
    ['another athlete is still unmatched', [athlete('98', 'Alex Climber')]],
    ['it was the last unmatched athlete', []],
  ])(
    'gives focus to the host fallback once linking removes the badge (%s)',
    async (_case, remaining) => {
      const user = userEvent.setup();
      mockAthletes([athlete('99', 'Sam Rider'), ...remaining]);
      const host = () => (
        <>
          <div tabIndex={-1} id='contacts-label'>
            Contacts
          </div>
          <StravaUnmatchedAthletesBadge
            journalId='1'
            returnFocusTo={() => document.getElementById('contacts-label')}
          />
        </>
      );
      const { rerender } = renderWithProviders(host());

      await pickContactFor(user, 'Sam Rider');
      mockAthletes(remaining);
      rerender(host());
      await links[0].succeed();

      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      await waitFor(() => expect(screen.getByText('Contacts')).toHaveFocus());
    }
  );

  it('keeps the dialog open until the athletes list has re-read', async () => {
    const user = userEvent.setup();
    mockAthletes([athlete('99', 'Sam Rider')]);
    let finishRefetch = () => {};
    (invalidateAfterMutation as jest.Mock).mockReturnValue(
      new Promise<void>(resolve => {
        finishRefetch = resolve;
      })
    );
    renderWithProviders(<StravaUnmatchedAthletesBadge journalId='1' />);

    await pickContactFor(user, 'Sam Rider');
    await links[0].succeed();

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(picker()).toBeDisabled();
    await act(async () => finishRefetch());
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('stops a second pick while the first link is in flight', async () => {
    const user = renderBadge([athlete('99', 'Sam Rider')]);

    await pickContactFor(user, 'Sam Rider');

    expect(picker()).toBeDisabled();
    expect(mutateAsync).toHaveBeenCalledTimes(1);
  });

  it('lets the user pick again after a failed link', async () => {
    const user = renderBadge([athlete('99', 'Sam Rider')]);

    await pickContactFor(user, 'Sam Rider');
    await links[0].fail();

    expect(picker()).toBeEnabled();
  });

  it('keeps the dialog open while a link is saving', async () => {
    const user = renderBadge([athlete('99', 'Sam Rider')]);
    await pickContactFor(user, 'Sam Rider');

    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
    await user.keyboard('{Escape}');

    expect(
      screen.getByRole('dialog', { name: 'Link Strava Athlete' })
    ).toBeInTheDocument();
  });
});
