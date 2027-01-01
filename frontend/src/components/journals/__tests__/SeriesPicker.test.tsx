/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SeriesPicker } from '../SeriesPicker';
import { useJournalSeries } from '@/lib/api/journals';
import type { JournalSeriesListItem } from '@/types/journals';

jest.mock('@/lib/api/journals', () => ({
  useJournalSeries: jest.fn(),
}));

const mockUseJournalSeries = useJournalSeries as jest.Mock;

const TITLE = 'Choose a series';

function series(
  id: string,
  name: string,
  is_active: boolean
): JournalSeriesListItem {
  return { id, name, is_active };
}

const clubNight = series('1', 'Club night', false);
const familyDinner = series('2', 'Family dinner', true);
const kneePhysio = series('3', 'Knee physio', false);
const shoulderPhysio = series('4', 'Shoulder physio', true);

function listed(...all: JournalSeriesListItem[]) {
  mockUseJournalSeries.mockReturnValue({ data: { data: all }, isError: false });
}

function renderPicker(
  props: Partial<React.ComponentProps<typeof SeriesPicker>> = {}
) {
  const onSelect = jest.fn().mockResolvedValue(undefined);
  render(
    <SeriesPicker
      title={TITLE}
      triggerLabel='Add to series'
      triggerContent='Add to Series'
      testId='series-picker'
      excludeSeriesIds={[]}
      excludedMessage='Already in this series'
      onSelect={onSelect}
      {...props}
    />
  );
  return { onSelect };
}

async function open(triggerTestId = 'series-picker-trigger') {
  const user = userEvent.setup();
  await user.click(screen.getByTestId(triggerTestId));
  const search = await screen.findByRole('combobox', { name: TITLE });
  return { user, search };
}

function optionNames() {
  return screen.getAllByRole('option').map(option => option.textContent);
}

beforeEach(() => {
  jest.clearAllMocks();
  listed(clubNight, familyDinner, kneePhysio, shoulderPhysio);
});

it('does not load the series until it is opened', async () => {
  renderPicker();
  expect(mockUseJournalSeries).not.toHaveBeenCalled();

  await open();

  expect(mockUseJournalSeries).toHaveBeenCalled();
});

describe('the list', () => {
  it('puts active series first, each group in the order it was listed', async () => {
    renderPicker();
    await open();

    expect(optionNames()).toEqual([
      'Family dinnerActive',
      'Shoulder physioActive',
      'Club nightInactive',
      'Knee physioInactive',
    ]);
    const active = screen.getByRole('group', { name: 'Active' });
    expect(within(active).getAllByRole('option')).toHaveLength(2);
    const inactive = screen.getByRole('group', { name: 'Inactive' });
    expect(within(inactive).getAllByRole('option')).toHaveLength(2);
  });

  it('shows a different icon for active and inactive series', async () => {
    renderPicker();
    await open();

    const iconOf = (name: RegExp) =>
      screen.getByRole('option', { name }).querySelector('svg');
    expect(iconOf(/Family dinner/)).toHaveClass('lucide-calendar-clock');
    expect(iconOf(/Club night/)).toHaveClass('lucide-calendar-off');
  });

  it('leaves out a group with nothing in it', async () => {
    listed(familyDinner);
    renderPicker();
    await open();

    expect(
      screen.queryByRole('group', { name: 'Inactive' })
    ).not.toBeInTheDocument();
  });

  it('leaves out the excluded series', async () => {
    renderPicker({ excludeSeriesIds: [familyDinner.id, clubNight.id] });
    await open();

    expect(optionNames()).toEqual([
      'Shoulder physioActive',
      'Knee physioInactive',
    ]);
  });
});

describe('searching', () => {
  it('ignores case and keeps active series first', async () => {
    renderPicker();
    const { user, search } = await open();

    await user.type(search, 'PHYSIO');

    expect(optionNames()).toEqual([
      'Shoulder physioActive',
      'Knee physioInactive',
    ]);
  });

  it('needs every typed word, in any order', async () => {
    renderPicker();
    const { user, search } = await open();

    await user.type(search, 'phys knee');

    expect(optionNames()).toEqual(['Knee physioInactive']);
  });

  it('says when nothing matches', async () => {
    renderPicker();
    const { user, search } = await open();

    await user.type(search, 'zzz');

    expect(screen.getByText('No series match “zzz”.')).toBeInTheDocument();
  });
});

describe('before there is a list to choose from', () => {
  it('says the series are loading', async () => {
    mockUseJournalSeries.mockReturnValue({ data: undefined, isError: false });
    renderPicker();
    await open();

    expect(screen.getByText('Loading series…')).toBeInTheDocument();
  });

  it('says when the series could not be loaded', async () => {
    mockUseJournalSeries.mockReturnValue({ data: undefined, isError: true });
    renderPicker();
    await open();

    expect(
      screen.getByText('Could not load your series. Try again.')
    ).toBeInTheDocument();
  });

  it('keeps the loaded series when a refresh fails', async () => {
    mockUseJournalSeries.mockReturnValue({
      data: { data: [familyDinner] },
      isError: true,
    });
    renderPicker();
    await open();

    expect(optionNames()).toEqual(['Family dinnerActive']);
  });

  it('says when there are no series', async () => {
    listed();
    renderPicker();
    await open();

    expect(screen.getByText('You have no series yet.')).toBeInTheDocument();
  });

  it('says when every series is excluded', async () => {
    listed(familyDinner);
    renderPicker({ excludeSeriesIds: [familyDinner.id] });
    await open();

    expect(screen.getByText('No other series to choose.')).toBeInTheDocument();
  });
});

describe.each(['series-picker-trigger', 'series-picker-sheet-trigger'])(
  'choosing, opened from %s',
  triggerTestId => {
    it('starts in the search box, hands back the series, and returns focus', async () => {
      const { onSelect } = renderPicker();
      const { user, search } = await open(triggerTestId);
      expect(search).toHaveFocus();

      await user.click(screen.getByRole('option', { name: /Knee physio/ }));

      expect(onSelect).toHaveBeenCalledWith(kneePhysio);
      await waitFor(() => expect(search).not.toBeInTheDocument());
      await waitFor(() =>
        expect(screen.getByTestId(triggerTestId)).toHaveFocus()
      );
    });
  }
);

it('chooses the highlighted series with the keyboard', async () => {
  const { onSelect } = renderPicker();
  const { user, search } = await open();

  await user.type(search, 'physio{ArrowDown}{Enter}');

  expect(onSelect).toHaveBeenCalledWith(kneePhysio);
});

describe('creating a series', () => {
  const createRow = () => screen.queryByRole('option', { name: /^Create/ });

  it('offers the typed name, trimmed, after the matches', async () => {
    const onCreate = jest.fn().mockResolvedValue(undefined);
    renderPicker({ onCreate });
    const { user, search } = await open();

    await user.type(search, ' physio ');
    expect(optionNames()).toEqual([
      'Shoulder physioActive',
      'Knee physioInactive',
      'Create “physio”',
    ]);
    await user.click(screen.getByRole('option', { name: 'Create “physio”' }));

    expect(onCreate).toHaveBeenCalledWith('physio');
    await waitFor(() => expect(search).not.toBeInTheDocument());
  });

  it('creates on Enter when nothing matches', async () => {
    const onCreate = jest.fn().mockResolvedValue(undefined);
    const { onSelect } = renderPicker({ onCreate });
    const { user, search } = await open();

    await user.type(search, 'Book club{Enter}');

    expect(onCreate).toHaveBeenCalledWith('Book club');
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('is not offered until something is typed', async () => {
    renderPicker({ onCreate: jest.fn() });
    const { user, search } = await open();
    expect(createRow()).not.toBeInTheDocument();

    await user.type(search, '  ');

    expect(createRow()).not.toBeInTheDocument();
  });

  it('is not offered where the caller cannot create', async () => {
    renderPicker();
    const { user, search } = await open();

    await user.type(search, 'Book club');

    expect(createRow()).not.toBeInTheDocument();
  });

  it.each([
    ['loading', false],
    ['failed', true],
  ])(
    'is not offered while the list is %s, as a duplicate would go unseen',
    async (_state, isError) => {
      mockUseJournalSeries.mockReturnValue({ data: undefined, isError });
      renderPicker({ onCreate: jest.fn() });
      const { user, search } = await open();

      await user.type(search, 'Book club');

      expect(createRow()).not.toBeInTheDocument();
    }
  );

  it('is not offered for a name already in the list', async () => {
    renderPicker({ onCreate: jest.fn() });
    const { user, search } = await open();

    await user.type(search, 'knee PHYSIO');

    expect(optionNames()).toEqual(['Knee physioInactive']);
  });

  it("gives the caller's reason when the name is an excluded series", async () => {
    renderPicker({ onCreate: jest.fn(), excludeSeriesIds: [kneePhysio.id] });
    const { user, search } = await open();

    await user.type(search, 'knee physio');

    expect(screen.getByText('Already in this series')).toBeInTheDocument();
    expect(screen.queryByRole('option')).not.toBeInTheDocument();
  });

  it('says nothing of an excluded series when another has the same name', async () => {
    const olderPhysio = series('5', 'Knee physio', false);
    listed(kneePhysio, olderPhysio);
    renderPicker({ excludeSeriesIds: [kneePhysio.id] });
    const { user, search } = await open();

    await user.type(search, 'knee physio');

    expect(optionNames()).toEqual(['Knee physioInactive']);
    expect(
      screen.queryByText('Already in this series')
    ).not.toBeInTheDocument();
  });

  it('stops the name at the longest the API accepts', async () => {
    renderPicker({ onCreate: jest.fn() });
    const { search } = await open();

    expect(search).toHaveAttribute('maxlength', '500');
  });
});
