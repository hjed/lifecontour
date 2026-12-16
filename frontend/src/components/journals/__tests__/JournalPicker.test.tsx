/**
 * @jest-environment jsdom
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { JournalPicker } from '../JournalPicker';
import { useJournalSearch } from '@/lib/api/journals';
import { PreconditionFailedError } from '@/lib/api/conditional-request';
import type { JournalResource } from '@/types/journals';

jest.mock('@/lib/api/journals', () => ({
  useJournalSearch: jest.fn(),
}));

const mockUseJournalSearch = useJournalSearch as jest.MockedFunction<
  typeof useJournalSearch
>;

function journal(id: string, title: string): JournalResource {
  return {
    id,
    type: 'journals',
    attributes: {
      title,
      event_date_range: { start: '2026-12-12T00:00:00Z' },
    },
  } as JournalResource;
}

const blueMountains = journal('7', 'Blue Mountains trip 2026');
const clubCommittee = journal('8', 'Club committee 2026');
const houseProjects = journal('9', 'House projects');

function searchAnswers(journals: JournalResource[]) {
  mockUseJournalSearch.mockImplementation((query, options) => {
    const searchedFor = query.trim();
    const recent = options?.recentWhenBlank ? [houseProjects] : [];
    return {
      journals: searchedFor ? journals : recent,
      searchedFor,
      hasQuery: searchedFor.length > 0,
      isLoading: false,
      isError: false,
    };
  });
}

function searching() {
  mockUseJournalSearch.mockReturnValue({
    journals: [],
    searchedFor: '',
    hasQuery: true,
    isLoading: true,
    isError: false,
  });
}

function renderPicker(onSelect = jest.fn().mockResolvedValue(undefined)) {
  render(
    <JournalPicker
      title='Choose parent journal'
      triggerLabel='Set parent journal'
      triggerContent='Set Parent'
      excludeJournalId='10'
      testId='parent-picker'
      onSelect={onSelect}
    />
  );
  return onSelect;
}

describe('JournalPicker', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    searchAnswers([blueMountains, clubCommittee]);
  });

  it('renders a trigger for each width, both named by the trigger label', () => {
    renderPicker();

    expect(screen.getByTestId('parent-picker-trigger')).toHaveAccessibleName(
      'Set parent journal'
    );
    expect(
      screen.getByTestId('parent-picker-sheet-trigger')
    ).toHaveAccessibleName('Set parent journal');
  });

  describe.each([
    ['popover', 'parent-picker-trigger'],
    ['sheet', 'parent-picker-sheet-trigger'],
  ])('opened as a %s', (_surface, triggerTestId) => {
    it('puts the cursor in the search box, named by the title', async () => {
      const user = userEvent.setup();
      renderPicker();

      await user.click(screen.getByTestId(triggerTestId));

      const search = await screen.findByRole('combobox', {
        name: 'Choose parent journal',
      });
      expect(search).toHaveFocus();
    });

    it('searches without the excluded journal and lists every result', async () => {
      const user = userEvent.setup();
      renderPicker();

      await user.click(screen.getByTestId(triggerTestId));
      await user.type(
        await screen.findByRole('combobox', { name: 'Choose parent journal' }),
        '2026'
      );

      expect(mockUseJournalSearch).toHaveBeenLastCalledWith('2026', {
        excludeJournalId: '10',
        recentWhenBlank: true,
      });
      expect(
        screen.getByRole('option', { name: /Blue Mountains trip 2026/ })
      ).toBeInTheDocument();
      expect(
        screen.getByRole('option', { name: /Club committee 2026/ })
      ).toBeInTheDocument();
    });

    it('chooses a journal, closes, and returns focus to its trigger', async () => {
      const user = userEvent.setup();
      const onSelect = renderPicker();

      await user.click(screen.getByTestId(triggerTestId));
      await user.type(
        await screen.findByRole('combobox', { name: 'Choose parent journal' }),
        'club'
      );
      await user.click(
        screen.getByRole('option', { name: /Club committee 2026/ })
      );

      expect(onSelect).toHaveBeenCalledWith(clubCommittee);
      await waitFor(() =>
        expect(
          screen.queryByRole('combobox', { name: 'Choose parent journal' })
        ).not.toBeInTheDocument()
      );
      await waitFor(() =>
        expect(screen.getByTestId(triggerTestId)).toHaveFocus()
      );
    });
  });

  it('chooses the highlighted result with the keyboard', async () => {
    const user = userEvent.setup();
    const onSelect = renderPicker();

    await user.click(screen.getByTestId('parent-picker-trigger'));
    await user.type(
      await screen.findByRole('combobox', { name: 'Choose parent journal' }),
      '2026'
    );
    await user.keyboard('{ArrowDown}{Enter}');

    expect(onSelect).toHaveBeenCalledWith(clubCommittee);
  });

  it('stays open when the choice is refused, so it can be retried', async () => {
    const user = userEvent.setup();
    const onSelect = renderPicker(
      jest.fn().mockRejectedValue(new Error('refused'))
    );

    await user.click(screen.getByTestId('parent-picker-trigger'));
    await user.type(
      await screen.findByRole('combobox', { name: 'Choose parent journal' }),
      'blue'
    );
    await user.click(
      screen.getByRole('option', { name: /Blue Mountains trip 2026/ })
    );

    await waitFor(() =>
      expect(screen.getByTestId('parent-picker-trigger')).toBeEnabled()
    );
    expect(onSelect).toHaveBeenCalled();
    expect(
      screen.getByRole('combobox', { name: 'Choose parent journal' })
    ).toBeInTheDocument();
  });

  it('closes when the save meets a conflict, which the conflict dialog now holds', async () => {
    const user = userEvent.setup();
    renderPicker(
      jest
        .fn()
        .mockRejectedValue(
          new PreconditionFailedError('moved on', 'PRECONDITION_FAILED', {})
        )
    );

    await user.click(screen.getByTestId('parent-picker-trigger'));
    await user.type(
      await screen.findByRole('combobox', { name: 'Choose parent journal' }),
      'blue'
    );
    await user.click(
      screen.getByRole('option', { name: /Blue Mountains trip 2026/ })
    );

    await waitFor(() =>
      expect(
        screen.queryByRole('combobox', { name: 'Choose parent journal' })
      ).not.toBeInTheDocument()
    );
  });

  it('holds every row while a choice saves', async () => {
    const user = userEvent.setup();
    renderPicker(jest.fn().mockReturnValue(new Promise(() => {})));

    await user.click(screen.getByTestId('parent-picker-trigger'));
    await user.type(
      await screen.findByRole('combobox', { name: 'Choose parent journal' }),
      '2026'
    );
    await user.click(
      screen.getByRole('option', { name: /Blue Mountains trip 2026/ })
    );

    expect(
      screen.getByRole('option', { name: /Club committee 2026/ })
    ).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByTestId('parent-picker-trigger')).toBeDisabled();
  });

  it('names the desktop popover by its title', async () => {
    const user = userEvent.setup();
    renderPicker();

    await user.click(screen.getByTestId('parent-picker-trigger'));

    expect(
      await screen.findByRole('dialog', { name: 'Choose parent journal' })
    ).toBeInTheDocument();
  });

  it('offers recent journals before a search is typed', async () => {
    const user = userEvent.setup();
    renderPicker();

    await user.click(screen.getByTestId('parent-picker-trigger'));

    expect(
      await screen.findByRole('group', { name: 'Recent journals' })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('option', { name: /House projects/ })
    ).toBeInTheDocument();
  });

  it('says a search is under way', async () => {
    const user = userEvent.setup();
    searching();
    renderPicker();

    await user.click(screen.getByTestId('parent-picker-trigger'));

    expect(await screen.findByText('Searching…')).toBeInTheDocument();
  });

  it('says when nothing matches', async () => {
    const user = userEvent.setup();
    searchAnswers([]);
    renderPicker();

    await user.click(screen.getByTestId('parent-picker-trigger'));
    await user.type(
      await screen.findByRole('combobox', { name: 'Choose parent journal' }),
      'zzz'
    );

    expect(screen.getByText('No journals match “zzz”.')).toBeInTheDocument();
  });

  it('says when the search failed', async () => {
    const user = userEvent.setup();
    mockUseJournalSearch.mockReturnValue({
      journals: [],
      searchedFor: 'blue',
      hasQuery: true,
      isLoading: false,
      isError: true,
    });
    renderPicker();

    await user.click(screen.getByTestId('parent-picker-trigger'));

    expect(
      await screen.findByText('Could not search journals. Try again.')
    ).toBeInTheDocument();
  });
});
