/**
 * @jest-environment <rootDir>/jest.timezone-environment.cjs
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CalendarWeekView } from '../CalendarWeekView';
import { CalendarEvent } from '@/lib/calendarEventHelpers';
import { zonedDateTime } from '@/lib/date-utils';
import { useUserTimezone } from '@/lib/api/settings';
import { makeCalendarEvent } from '@/test-utils/calendar-event';

jest.mock('@/lib/api/settings', () => ({
  useUserTimezone: jest.fn(),
}));

const SYDNEY = 'Australia/Sydney';
const NEW_YORK = 'America/New_York';
/** Wednesday 15 April 2026; the week runs Monday 13 to Sunday 19. */
const ANCHOR = new Date(2026, 3, 15);

const at = (day: string, time: string) =>
  zonedDateTime(day, time, SYDNEY).toISOString();

function makeEvent(
  id: string,
  title: string,
  startAt: string,
  endAt: string,
  overrides: Partial<CalendarEvent> = {}
): CalendarEvent {
  return makeCalendarEvent({
    id,
    title,
    date: startAt.slice(0, 10),
    endDate: endAt.slice(0, 10),
    startTime: '00:00',
    endTime: '00:00',
    startAt,
    endAt,
    ...overrides,
  });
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

function renderWeek(
  events: CalendarEvent[],
  props: Partial<React.ComponentProps<typeof CalendarWeekView>> = {}
) {
  const handlers = {
    onWeekChange: jest.fn(),
    onSlotClick: jest.fn(),
    onOpenDay: jest.fn(),
  };
  const view = render(
    <CalendarWeekView
      anchorDate={ANCHOR}
      events={events}
      {...handlers}
      {...props}
    />
  );
  return { ...view, ...handlers };
}

const dayColumn = (name: RegExp) => screen.getByRole('group', { name });

describe('CalendarWeekView', () => {
  beforeEach(() => {
    jest.mocked(useUserTimezone).mockReturnValue(SYDNEY);
  });

  it('shows all seven days as columns keyed by date', () => {
    renderWeek([]);

    const columns = screen.getAllByRole('group', { name: /2026/ });
    expect(columns.map(column => column.dataset.testid)).toEqual([
      'day-col-2026-04-13',
      'day-col-2026-04-14',
      'day-col-2026-04-15',
      'day-col-2026-04-16',
      'day-col-2026-04-17',
      'day-col-2026-04-18',
      'day-col-2026-04-19',
    ]);
  });

  it('places a timed event in its day column at its time', () => {
    renderWeek([
      makeEvent(
        'standup',
        'Standup',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '10:30')
      ),
    ]);

    const link = within(dayColumn(/^Wednesday, April 15/)).getByRole('link', {
      name: 'Standup, 09:00 to 10:30',
    });
    expect(link).toHaveAttribute('href', '/journals/standup');
    expect(link.style.top).toBe('37.5%');
    expect(link.style.height).toBe('6.25%');
  });

  it('names the end the clock reads across the hour the clocks repeat', () => {
    // Sydney goes back from 03:00 to 02:00 on Sunday 5 April 2026.
    renderWeek(
      [
        makeEvent(
          'repeat',
          'Repeat',
          '2026-04-04T15:45:00.000Z',
          '2026-04-04T16:15:00.000Z'
        ),
      ],
      { anchorDate: new Date(2026, 3, 1) }
    );

    expect(
      screen.getByRole('link', { name: 'Repeat, 02:45 to 02:15' })
    ).toBeInTheDocument();
  });

  it('puts overlapping events side by side', () => {
    renderWeek([
      makeEvent(
        'a',
        'First',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '11:00')
      ),
      makeEvent(
        'b',
        'Second',
        at('2026-04-15', '10:00'),
        at('2026-04-15', '12:00')
      ),
    ]);

    const first = screen.getByRole('link', { name: /^First/ });
    const second = screen.getByRole('link', { name: /^Second/ });
    expect([first.style.left, first.style.width]).toEqual(['0%', '50%']);
    expect([second.style.left, second.style.width]).toEqual(['50%', '50%']);
  });

  it('marks events that need review, in sight and in their names', () => {
    renderWeek([
      makeEvent(
        'a',
        'Standup',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '10:00'),
        { hasPendingReviews: true }
      ),
      allDay('b', 'Trip', '2026-04-15', '2026-04-15', {
        hasPendingReviews: true,
      }),
    ]);

    expect(
      screen.getByRole('link', {
        name: 'Standup, 09:00 to 10:00, needs review',
      })
    ).toBeVisible();
    expect(
      screen.getByRole('link', { name: 'Trip, needs review' })
    ).toBeVisible();
    expect(screen.getAllByTestId('needs-review-badge')).toHaveLength(2);
  });

  it('names cancelled events as cancelled', () => {
    renderWeek([
      makeEvent(
        'a',
        'Standup',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '10:00'),
        { isCancelled: true }
      ),
      allDay('b', 'Trip', '2026-04-15', '2026-04-15', { isCancelled: true }),
    ]);

    expect(
      screen.getByRole('link', { name: 'Standup, 09:00 to 10:00, cancelled' })
    ).toBeVisible();
    expect(screen.getByRole('link', { name: 'Trip, cancelled' })).toBeVisible();
  });

  it('lists a day’s events in time order, so tabbing follows the clock', () => {
    renderWeek([
      makeEvent(
        'late',
        'Late',
        at('2026-04-15', '15:00'),
        at('2026-04-15', '16:00')
      ),
      makeEvent(
        'early',
        'Early',
        at('2026-04-15', '08:00'),
        at('2026-04-15', '09:00')
      ),
    ]);

    const links = within(dayColumn(/^Wednesday, April 15/)).getAllByRole(
      'link'
    );
    expect(links.map(link => link.textContent)).toEqual(['Early', 'Late']);
  });

  it('places events in the user’s timezone and follows a change to it', () => {
    // 09:00 Wednesday in Sydney is 19:00 Tuesday in New York.
    const events = [
      makeEvent(
        'call',
        'Call',
        '2026-04-14T23:00:00.000Z',
        '2026-04-15T00:00:00.000Z'
      ),
    ];
    const { rerender, onWeekChange, onSlotClick, onOpenDay } =
      renderWeek(events);
    expect(
      within(dayColumn(/^Wednesday, April 15/)).getByRole('link', {
        name: 'Call, 09:00 to 10:00',
      })
    ).toBeVisible();

    jest.mocked(useUserTimezone).mockReturnValue(NEW_YORK);
    rerender(
      <CalendarWeekView
        anchorDate={ANCHOR}
        events={events}
        onWeekChange={onWeekChange}
        onSlotClick={onSlotClick}
        onOpenDay={onOpenDay}
      />
    );

    expect(
      within(dayColumn(/^Tuesday, April 14/)).getByRole('link', {
        name: 'Call, 19:00 to 20:00',
      })
    ).toBeVisible();
  });

  it('counts each day’s events in its column name', () => {
    renderWeek([
      makeEvent(
        'a',
        'Standup',
        at('2026-04-15', '09:00'),
        at('2026-04-15', '10:00')
      ),
      allDay('b', 'Trip', '2026-04-15', '2026-04-16'),
    ]);

    expect(dayColumn(/^Wednesday, April 15, 2026, 2 events$/)).toBeVisible();
    expect(dayColumn(/^Thursday, April 16, 2026, 1 event$/)).toBeVisible();
  });

  describe('all-day row', () => {
    it('spans an all-day event across its days', () => {
      renderWeek([allDay('trip', 'Trip', '2026-04-14', '2026-04-16')]);

      const row = screen.getByTestId('week-all-day-row');
      const link = within(row).getByRole('link', { name: 'Trip' });
      expect(link.style.left).toBe(`${100 / 7}%`);
      expect(link.style.width).toBe(`${300 / 7}%`);
    });

    it('offers the hidden events of a crowded day in Day view', async () => {
      const user = userEvent.setup();
      const { onOpenDay } = renderWeek([
        allDay('a', 'One', '2026-04-15', '2026-04-15'),
        allDay('b', 'Two', '2026-04-15', '2026-04-15'),
        allDay('c', 'Three', '2026-04-15', '2026-04-15'),
      ]);

      await user.click(
        screen.getByRole('button', {
          name: '+1 more all-day event on Wednesday, April 15',
        })
      );

      expect(onOpenDay).toHaveBeenCalledWith('2026-04-15');
    });

    it('shows the hidden count as text when there is no Day view to open', () => {
      renderWeek(
        [
          allDay('a', 'One', '2026-04-15', '2026-04-15'),
          allDay('b', 'Two', '2026-04-15', '2026-04-15'),
          allDay('c', 'Three', '2026-04-15', '2026-04-15'),
        ],
        { onOpenDay: undefined }
      );

      expect(screen.getByText('+1')).toBeVisible();
      expect(
        screen.queryByRole('button', { name: /more all-day event/ })
      ).not.toBeInTheDocument();
    });
  });

  describe('creating an event', () => {
    const addButton = () =>
      screen.getByRole('button', { name: 'Add event on Friday, April 17' });

    it('calls onSlotClick with the day when its empty space is clicked', async () => {
      const user = userEvent.setup();
      const { onSlotClick } = renderWeek([]);

      await user.click(addButton());

      expect(onSlotClick).toHaveBeenCalledWith('2026-04-17');
    });

    it('keys the add button by date, for quick create to return focus to', () => {
      renderWeek([]);

      expect(addButton()).toHaveAttribute('data-date-key', '2026-04-17');
    });

    it('calls onSlotClick from the keyboard', async () => {
      const user = userEvent.setup();
      const { onSlotClick } = renderWeek([]);

      addButton().focus();
      await user.keyboard('{Enter}');

      expect(onSlotClick).toHaveBeenCalledWith('2026-04-17');
    });

    it('does not create an event when an event is clicked', () => {
      const { onSlotClick } = renderWeek([
        makeEvent(
          'a',
          'Standup',
          at('2026-04-15', '09:00'),
          at('2026-04-15', '10:00')
        ),
      ]);

      fireEvent.click(screen.getByRole('link', { name: /^Standup/ }));

      expect(onSlotClick).not.toHaveBeenCalled();
    });
  });

  describe('initial scroll', () => {
    let scrolledTo: number[];

    beforeEach(() => {
      scrolledTo = [];
      jest
        .spyOn(HTMLElement.prototype, 'scrollHeight', 'get')
        .mockReturnValue(1440);
      jest
        .spyOn(HTMLElement.prototype, 'scrollTop', 'set')
        .mockImplementation(value => {
          scrolledTo.push(value);
        });
    });

    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('opens with 07:00 just below the top', () => {
      renderWeek([
        makeEvent(
          'a',
          'Lunch',
          at('2026-04-15', '12:00'),
          at('2026-04-15', '13:00')
        ),
      ]);

      expect(scrolledTo[scrolledTo.length - 1]).toBe(7 * 60 - 8);
    });

    it('opens at the earliest event’s hour when it is before 07:00', () => {
      renderWeek([
        makeEvent(
          'a',
          'Run',
          at('2026-04-16', '05:30'),
          at('2026-04-16', '06:30')
        ),
      ]);

      expect(scrolledTo[scrolledTo.length - 1]).toBe(5 * 60 - 8);
    });

    it('keeps the reader’s place when events refresh within the week', () => {
      const lunch = makeEvent(
        'a',
        'Lunch',
        at('2026-04-15', '12:00'),
        at('2026-04-15', '13:00')
      );
      const { rerender } = renderWeek([lunch]);
      const scrolls = scrolledTo.length;

      rerender(
        <CalendarWeekView
          anchorDate={ANCHOR}
          events={[
            lunch,
            makeEvent(
              'b',
              'Run',
              at('2026-04-16', '05:30'),
              at('2026-04-16', '06:30')
            ),
          ]}
          onWeekChange={jest.fn()}
        />
      );

      expect(scrolledTo).toHaveLength(scrolls);
    });

    it('scrolls a week again when it comes back after loading', () => {
      const { rerender } = renderWeek([]);
      const week = (isLoading: boolean) => (
        <CalendarWeekView
          anchorDate={ANCHOR}
          events={[]}
          onWeekChange={jest.fn()}
          isLoading={isLoading}
        />
      );
      rerender(week(true));
      scrolledTo = [];

      rerender(week(false));

      expect(scrolledTo).toEqual([7 * 60 - 8]);
    });

    it('opens the next week at its own first hour', () => {
      const { rerender } = renderWeek([]);

      rerender(
        <CalendarWeekView
          anchorDate={new Date(2026, 3, 22)}
          events={[
            makeEvent(
              'b',
              'Run',
              at('2026-04-23', '05:30'),
              at('2026-04-23', '06:30')
            ),
          ]}
          onWeekChange={jest.fn()}
        />
      );

      expect(scrolledTo[scrolledTo.length - 1]).toBe(5 * 60 - 8);
    });
  });

  describe('today', () => {
    /** 09:30 on Thursday 16 April in Sydney, still the 15th in UTC. */
    const SYDNEY_THURSDAY_0930 = new Date('2026-04-15T23:30:00Z');

    beforeEach(() => {
      jest.useFakeTimers({ now: SYDNEY_THURSDAY_0930 });
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it('goes back to the week holding the user’s today', () => {
      const { onWeekChange } = renderWeek([], {
        anchorDate: new Date(2026, 4, 20),
      });

      fireEvent.click(screen.getByRole('button', { name: 'Today' }));

      const [date] = onWeekChange.mock.calls[0];
      expect([date.getFullYear(), date.getMonth(), date.getDate()]).toEqual([
        2026, 3, 16,
      ]);
    });

    it('draws the current time on today’s column and moves it each minute', () => {
      renderWeek([]);

      const line = screen.getByTestId('week-now-line');
      expect(line.style.left).toBe(`${(3 * 100) / 7}%`);
      expect(line.style.top).toBe(`${(570 * 100) / 1440}%`);

      act(() => {
        jest.advanceTimersByTime(60_000);
      });

      expect(line.style.top).toBe(`${(571 * 100) / 1440}%`);
    });

    it('moves today, and the current time with it, at midnight', () => {
      renderWeek([]);
      const friday = screen.getByRole('button', { name: /^Fri 17,/ });
      expect(screen.getByRole('button', { name: /^Thu 16,/ })).toHaveAttribute(
        'data-today',
        'true'
      );
      expect(friday).not.toHaveAttribute('data-today');

      act(() => {
        jest.advanceTimersByTime(14.5 * 60 * 60_000);
      });

      expect(friday).toHaveAttribute('data-today', 'true');
      expect(friday).toHaveAttribute('aria-current', 'date');
      const line = screen.getByTestId('week-now-line');
      expect(line.style.left).toBe(`${(4 * 100) / 7}%`);
      expect(line.style.top).toBe('0%');
    });

    it('draws no current time on a week without today', () => {
      renderWeek([], { anchorDate: new Date(2026, 4, 20) });

      expect(screen.queryByTestId('week-now-line')).not.toBeInTheDocument();
    });
  });

  describe('day headers', () => {
    it('open the day in Day view', async () => {
      const user = userEvent.setup();
      const { onOpenDay } = renderWeek([]);

      await user.click(
        screen.getByRole('button', {
          name: 'Thu 16, open Thursday, April 16 in Day view',
        })
      );

      expect(onOpenDay).toHaveBeenCalledWith('2026-04-16');
    });

    it('are plain text when there is no Day view to open', () => {
      renderWeek([], { onOpenDay: undefined });

      expect(
        screen.queryByRole('button', { name: /in Day view$/ })
      ).not.toBeInTheDocument();
      expect(screen.getByText('Thu')).toBeInTheDocument();
    });
  });

  it('names the week compactly on phones and in full on wider screens', () => {
    renderWeek([], { anchorDate: new Date(2026, 3, 29) });

    expect(screen.getByText('27 Apr – 3 May 2026')).toHaveClass('md:hidden');
    expect(screen.getByText('Apr 27, 2026 - May 3, 2026')).toHaveClass(
      'hidden',
      'md:inline'
    );
  });

  it('names a week that crosses the new year with only its last year on phones', () => {
    renderWeek([], { anchorDate: new Date(2026, 11, 30) });

    expect(screen.getByText('28 Dec – 3 Jan 2027')).toHaveClass('md:hidden');
    expect(screen.getByText('Dec 28, 2026 - Jan 3, 2027')).toHaveClass(
      'hidden',
      'md:inline'
    );
  });

  it('moves a week at a time', async () => {
    const user = userEvent.setup();
    const { onWeekChange } = renderWeek([]);

    await user.click(screen.getByRole('button', { name: 'Next week' }));
    await user.click(screen.getByRole('button', { name: 'Previous week' }));

    expect(onWeekChange.mock.calls.map(([date]) => date.getDate())).toEqual([
      22, 8,
    ]);
  });
});
