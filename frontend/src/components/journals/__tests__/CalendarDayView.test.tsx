/**
 * @jest-environment <rootDir>/jest.timezone-environment.cjs
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CalendarDayView } from '../CalendarDayView';
import { CalendarEvent } from '@/lib/calendarEventHelpers';
import { zonedDateTime } from '@/lib/date-utils';
import { useUserTimezone } from '@/lib/api/settings';

jest.mock('@/lib/api/settings', () => ({
  useUserTimezone: jest.fn(),
}));

const SYDNEY = 'Australia/Sydney';
const NEW_YORK = 'America/New_York';
/** Wednesday 15 April 2026; the week runs Monday 13 to Sunday 19. */
const ANCHOR = new Date(2026, 3, 15);
const DAY = '2026-04-15';

const at = (day: string, time: string) =>
  zonedDateTime(day, time, SYDNEY).toISOString();

function makeEvent(
  id: string,
  title: string,
  startAt: string,
  endAt: string,
  overrides: Partial<CalendarEvent> = {}
): CalendarEvent {
  return {
    id,
    title,
    date: startAt.slice(0, 10),
    endDate: endAt.slice(0, 10),
    isMultiDay: false,
    startTime: '00:00',
    endTime: '00:00',
    isAllDay: false,
    startAt,
    endAt,
    timeZone: null,
    calendarColor: '#3b82f6',
    calendarName: 'Work',
    isCancelled: false,
    journalTypes: [],
    hasPendingReviews: false,
    isSyncedToGoogle: false,
    ...overrides,
  };
}

function allDay(
  id: string,
  title: string,
  firstDay: string,
  lastDay: string,
  overrides: Partial<CalendarEvent> = {}
) {
  return makeEvent(id, title, at(firstDay, '00:00'), at(lastDay, '00:00'), {
    isAllDay: true,
    startTime: null,
    endTime: null,
    ...overrides,
  });
}

function renderDay(
  events: CalendarEvent[],
  props: Partial<React.ComponentProps<typeof CalendarDayView>> = {}
) {
  const handlers = { onDayChange: jest.fn(), onSlotClick: jest.fn() };
  const view = render(
    <CalendarDayView
      anchorDate={ANCHOR}
      events={events}
      {...handlers}
      {...props}
    />
  );
  return { ...view, ...handlers };
}

const pickedDays = (onDayChange: jest.Mock) =>
  onDayChange.mock.calls.map(([date]: [Date]) => date.getDate());

const section = (name: string) => screen.getByRole('region', { name });

describe('CalendarDayView', () => {
  beforeEach(() => {
    jest.mocked(useUserTimezone).mockReturnValue(SYDNEY);
  });

  it('titles the day with a button that jumps to a date', () => {
    renderDay([]);

    expect(screen.getByTestId('day-jump-date')).toHaveAccessibleName(
      'Wednesday 15 April, jump to date'
    );
  });

  it('moves a day at a time', async () => {
    const user = userEvent.setup();
    const { onDayChange } = renderDay([]);

    await user.click(screen.getByRole('button', { name: 'Next day' }));
    await user.click(screen.getByRole('button', { name: 'Previous day' }));

    expect(pickedDays(onDayChange)).toEqual([16, 14]);
  });

  describe('week strip', () => {
    const strip = () => screen.getByRole('group', { name: 'Week of 13 April' });

    it('shows the week with the day shown pressed', () => {
      renderDay([]);

      const days = within(strip()).getAllByRole('button');
      expect(days.map(day => day.textContent)).toEqual([
        'Mon13',
        'Tue14',
        'Wed15',
        'Thu16',
        'Fri17',
        'Sat18',
        'Sun19',
      ]);
      expect(days.map(day => day.getAttribute('aria-pressed'))).toEqual([
        'false',
        'false',
        'true',
        'false',
        'false',
        'false',
        'false',
      ]);
    });

    it('marks the days that have events', () => {
      renderDay([
        makeEvent(
          'a',
          'Standup',
          at('2026-04-16', '09:00'),
          at('2026-04-16', '09:30')
        ),
        allDay('b', 'Trip', '2026-04-18', '2026-04-19'),
      ]);

      const marked = within(strip())
        .getAllByRole('button')
        .filter(day => day.querySelector('[data-testid="day-has-events"]'));
      expect(marked.map(day => day.getAttribute('aria-label'))).toEqual([
        'Thursday 16 April, 1 event',
        'Saturday 18 April, 1 event',
        'Sunday 19 April, 1 event',
      ]);
    });

    it('opens a day of the week', async () => {
      const user = userEvent.setup();
      const { onDayChange } = renderDay([]);

      await user.click(
        within(strip()).getByRole('button', { name: /^Friday 17 April/ })
      );

      expect(pickedDays(onDayChange)).toEqual([17]);
    });
  });

  describe('sections', () => {
    it('lists the day’s all-day events and timed events by the clock', () => {
      renderDay([
        makeEvent('late', 'Trip planning', at(DAY, '18:00'), at(DAY, '19:00'), {
          calendarName: 'Main',
        }),
        makeEvent(
          'early',
          'Committee standup',
          at(DAY, '10:15'),
          at(DAY, '10:45')
        ),
        allDay('trip', 'Canyoning weekend', '2026-04-14', '2026-04-16'),
        makeEvent(
          'other',
          'Another day',
          at('2026-04-16', '09:00'),
          at('2026-04-16', '10:00')
        ),
      ]);

      expect(
        within(section('All day'))
          .getAllByRole('link')
          .map(link => link.getAttribute('aria-label'))
      ).toEqual(['Canyoning weekend, all day, Work']);
      expect(
        within(section('Timed'))
          .getAllByRole('link')
          .map(link => link.getAttribute('aria-label'))
      ).toEqual([
        'Committee standup, 10:15 to 10:45, Work',
        'Trip planning, 18:00 to 19:00, Main',
      ]);
      expect(
        within(section('Timed')).getByRole('link', { name: /^Committee/ })
      ).toHaveAttribute('href', '/journals/early');
    });

    it('names cancelled events and those needing review', () => {
      renderDay([
        allDay('agm', 'Club AGM', DAY, DAY, {
          isCancelled: true,
          hasPendingReviews: true,
        }),
      ]);

      const link = within(section('All day')).getByRole('link');
      expect(link).toHaveAccessibleName(
        'Club AGM, all day, Work, cancelled, needs review'
      );
      expect(within(link).getByText('Club AGM')).toHaveClass('line-through');
    });

    it('shows and names events that sync to Google Calendar', () => {
      renderDay([
        allDay('agm', 'Club AGM', DAY, DAY, { isSyncedToGoogle: true }),
      ]);

      const link = within(section('All day')).getByRole('link');
      expect(link).toHaveAccessibleName(
        'Club AGM, all day, Work, synced to Google Calendar'
      );
      expect(within(link).getByTestId('sync-indicator')).toBeInTheDocument();
    });

    it('shows no sync mark on events that stay local', () => {
      renderDay([allDay('agm', 'Club AGM', DAY, DAY)]);

      expect(screen.queryByTestId('sync-indicator')).not.toBeInTheDocument();
    });

    it('places events in the user’s timezone', () => {
      jest.mocked(useUserTimezone).mockReturnValue(NEW_YORK);
      renderDay([
        makeEvent(
          'm',
          'Sydney morning',
          at('2026-04-16', '08:00'),
          at('2026-04-16', '09:00')
        ),
      ]);

      expect(
        within(section('Timed')).getByRole('link', {
          name: 'Sydney morning, 18:00 to 19:00, Work',
        })
      ).toBeInTheDocument();
    });

    it('shows the end the clock reads across the hour the clocks repeat', () => {
      // Sydney goes back from 03:00 to 02:00 on Sunday 5 April 2026.
      renderDay(
        [
          makeEvent(
            'repeat',
            'Repeat',
            '2026-04-04T15:45:00.000Z',
            '2026-04-04T16:15:00.000Z'
          ),
        ],
        { anchorDate: new Date(2026, 3, 5) }
      );

      const link = within(section('Timed')).getByRole('link', {
        name: 'Repeat, 02:45 to 02:15, Work',
      });
      expect(link).toHaveTextContent('02:15');
    });

    it('says when the day has no events', () => {
      renderDay([]);

      expect(screen.getByText('No events on this day')).toBeInTheDocument();
      expect(screen.queryByRole('region', { name: 'Timed' })).toBeNull();
    });
  });

  describe('creating an event', () => {
    it('adds an event on the day shown, keyed for quick create to return focus', async () => {
      const user = userEvent.setup();
      const { onSlotClick } = renderDay([]);

      const add = screen.getByRole('button', { name: 'Add event on 15 April' });
      expect(add).toHaveAttribute('data-date-key', DAY);
      await user.click(add);

      expect(onSlotClick).toHaveBeenCalledWith(DAY);
    });

    it('offers no add button without quick create', () => {
      renderDay([], { onSlotClick: undefined });

      expect(
        screen.queryByRole('button', { name: /^Add event/ })
      ).not.toBeInTheDocument();
    });
  });

  it('focuses its title when opened from another view', () => {
    renderDay([], { autoFocusTitle: true });

    expect(screen.getByTestId('day-jump-date')).toHaveFocus();
  });

  it('leaves focus alone otherwise', () => {
    renderDay([]);

    expect(document.body).toHaveFocus();
  });
});
