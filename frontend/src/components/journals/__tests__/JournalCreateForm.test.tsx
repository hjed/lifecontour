/**
 * Tests for JournalCreateForm component.
 *
 * Tests form rendering, validation, submission, and type selection.
 */

import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { JournalCreateForm, TYPE_LABELS } from '../JournalCreateForm';
import { JournalType } from '@/types/journals';

// Types the create form intentionally does NOT offer. PHOTO_ALBUM journals are
// created by Immich album sync, not manually (see CreateAlbumButton).
const NON_CREATABLE_TYPES: ReadonlySet<JournalType> = new Set([
  JournalType.PHOTO_ALBUM,
]);

const CREATABLE_TYPES = Object.values(JournalType).filter(
  type => !NON_CREATABLE_TYPES.has(type)
);

const createTestQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  });

const renderWithClient = (ui: React.ReactElement) => {
  const testQueryClient = createTestQueryClient();
  return render(
    <QueryClientProvider client={testQueryClient}>{ui}</QueryClientProvider>
  );
};

// Mock the useCreateJournal hook
const mockMutateAsync = jest.fn();
jest.mock('@/lib/api/journals', () => ({
  useCreateJournal: () => ({
    mutateAsync: mockMutateAsync,
    isPending: false,
  }),
  useJournal: () => ({
    data: undefined,
    isLoading: false,
    error: null,
  }),
  useJournalSearch: () => ({
    journals: [],
    searchedFor: '',
    hasQuery: false,
    isLoading: false,
    isError: false,
  }),
  useCalendars: () => ({
    data: {
      data: [
        {
          id: 'calendar-uuid-123',
          attributes: { name: 'Test Calendar', color: '#ff0000' },
        },
      ],
    },
    isLoading: false,
    error: null,
  }),
}));

// A configured zone that is neither the ambient one nor any zone the tests
// type in, so "which zone was used" is always answerable from the value alone.
jest.mock('@/lib/api/settings', () => ({
  ...jest.requireActual('@/lib/api/settings'),
  useUserTimezone: () => 'Pacific/Auckland',
}));

// Mock next/navigation
const mockPush = jest.fn();
jest.mock('next/navigation', () => ({
  useRouter: () => ({
    push: mockPush,
  }),
}));

// Mock the template selector so the consolidated-write test can select a
// template deterministically without exercising the templates query/combobox.
// The selector accepts one or several template types; the mock keys its test
// ids off the primary (first) type.
jest.mock('@/components/journals/type-editors/TemplateSelector', () => ({
  TemplateSelector: ({
    onSelect,
    templateType,
  }: {
    onSelect: (template: {
      id: string;
      type: string;
      attributes: Record<string, unknown>;
    }) => void;
    templateType: string | string[];
  }) => {
    const primaryType = Array.isArray(templateType)
      ? templateType[0]
      : templateType;
    return (
      <>
        <button
          type='button'
          data-testid={`mock-template-selector-${primaryType}`}
          onClick={() =>
            onSelect({
              id: 'tpl-consolidated-1',
              type: 'activity-templates',
              attributes: {
                name: 'Test Canyon Template',
                template_type: primaryType,
                french_grade: 'v4a3IV',
                pitches: [
                  {
                    pitch_number: 1,
                    height: 30,
                    notes: 'Wet start, keep left',
                  },
                  { pitch_number: 2, height: 15 },
                  { pitch_number: 3, height: 5, pitch_type: 'jump' },
                ],
              },
            })
          }
        >
          Select Template
        </button>
        <button
          type='button'
          data-testid={`mock-template-selector-nopitch-${primaryType}`}
          onClick={() =>
            onSelect({
              id: 'tpl-nopitch-1',
              type: 'activity-templates',
              attributes: {
                name: 'Pitchless Template',
                template_type: primaryType,
              },
            })
          }
        >
          Select Pitchless Template
        </button>
      </>
    );
  },
}));

// Ensure tests don't timeout during full test suite runs, as this component
// renders many child components and can be slow in JSDOM.
jest.setTimeout(15000);

describe('JournalCreateForm', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  describe('Rendering', () => {
    it('renders all required form fields', () => {
      renderWithClient(<JournalCreateForm />);

      expect(screen.getByLabelText(/title/i)).toBeInTheDocument();
      expect(screen.getAllByText(/start date/i)[0]).toBeInTheDocument();
      expect(screen.getAllByText(/end date/i)[0]).toBeInTheDocument();
      expect(screen.getByLabelText(/content/i)).toBeInTheDocument();
      expect(
        screen.getByRole('button', { name: /create journal/i })
      ).toBeInTheDocument();
    });

    it('labels its own date inputs when two forms are on screen', () => {
      // The New dialog can open over /journals/new, mounting a second form.
      renderWithClient(
        <>
          <div data-testid='page-form'>
            <JournalCreateForm />
          </div>
          <div data-testid='dialog-form'>
            <JournalCreateForm />
          </div>
        </>
      );

      for (const testId of ['page-form', 'dialog-form']) {
        const container = screen.getByTestId(testId);
        for (const text of ['Start Date', 'End Date']) {
          const label = within(container)
            .getByText(text)
            .closest('label') as HTMLLabelElement;
          expect(label.control).not.toBeNull();
          expect(container).toContainElement(label.control as HTMLElement);
        }
      }
    });

    it('reports a save as pending from submit until it settles', async () => {
      const user = userEvent.setup();
      let resolveCreate: (value: { data: { id: string } }) => void = () => {};
      mockMutateAsync.mockImplementation(
        () =>
          new Promise(resolve => {
            resolveCreate = resolve;
          })
      );
      const onPendingChange = jest.fn();
      renderWithClient(
        <JournalCreateForm
          onSuccess={jest.fn()}
          onPendingChange={onPendingChange}
        />
      );
      expect(onPendingChange).toHaveBeenLastCalledWith(false);

      await user.type(screen.getByLabelText(/^title$/i), 'Pending');
      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() =>
        expect(onPendingChange).toHaveBeenLastCalledWith(true)
      );
      await act(async () => resolveCreate({ data: { id: 'j-9' } }));
      await waitFor(() =>
        expect(onPendingChange).toHaveBeenLastCalledWith(false)
      );
    });

    it('renders type selector checkboxes', () => {
      renderWithClient(<JournalCreateForm />);

      expect(screen.getByLabelText(/note/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/event/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/mood rating/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/^plan$/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/travel/i)).toBeInTheDocument();
    });

    it('does not offer PHOTO_ALBUM as a user-creatable type', () => {
      // PHOTO_ALBUM journals are created by Immich album sync, not manually.
      renderWithClient(<JournalCreateForm />);

      expect(screen.queryByLabelText(/photo album/i)).not.toBeInTheDocument();
    });

    it('renders cancel button', () => {
      renderWithClient(<JournalCreateForm />);

      expect(
        screen.getByRole('button', { name: /cancel/i })
      ).toBeInTheDocument();
    });
  });

  describe('Validation', () => {
    it('shows error when title is empty', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const submitButton = screen.getByRole('button', {
        name: /create journal/i,
      });
      await user.click(submitButton);

      await waitFor(() => {
        expect(screen.getByText(/title is required/i)).toBeInTheDocument();
      });
    });

    it('allows submission with valid title and date range', async () => {
      const user = userEvent.setup();

      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '1', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      expect(screen.getAllByText(/start date/i)[0]).toBeInTheDocument();
      expect(screen.getAllByText(/end date/i)[0]).toBeInTheDocument();

      const titleInput = screen.getByLabelText(/title/i);
      await user.type(titleInput, 'Test Journal');

      const submitButton = screen.getByRole('button', {
        name: /create journal/i,
      });
      await user.click(submitButton);

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalled();
      });
    });

    it('prevents submission when EVENT is selected but calendar ID is missing', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Event Journal');
      await user.click(screen.getByLabelText(/^event$/i));

      // Do NOT fill in calendar ID

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(
          screen.getByText(/Event requires a valid Calendar ID/i)
        ).toBeInTheDocument();
        expect(mockMutateAsync).not.toHaveBeenCalled();
      });
    });
  });

  describe('Type Selection', () => {
    it('allows selecting multiple types', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const noteCheckbox = screen.getByLabelText(/^note$/i);
      const eventCheckbox = screen.getByLabelText(/^event$/i);

      await user.click(noteCheckbox);
      await user.click(eventCheckbox);

      expect(noteCheckbox).toBeChecked();
      expect(eventCheckbox).toBeChecked();
    });

    it('allows deselecting types', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const noteCheckbox = screen.getByLabelText(/^note$/i);

      await user.click(noteCheckbox);
      expect(noteCheckbox).toBeChecked();

      await user.click(noteCheckbox);
      expect(noteCheckbox).not.toBeChecked();
    });
  });

  describe('All Journal Type Options', () => {
    // Guard against a journal type being added to the JournalType enum but
    // forgotten in the create form's checkbox list (the OUTDOOR_TRAINING bug).
    // Derives the expected list from the enum so new types fail this test until
    // they are wired into the form.
    it.each(CREATABLE_TYPES)(
      'offers a checkbox for the %s journal type',
      type => {
        renderWithClient(<JournalCreateForm />);

        const label = TYPE_LABELS[type];
        expect(screen.getByLabelText(label)).toBeInTheDocument();
      }
    );

    it('offers exactly the creatable journal types as checkboxes', () => {
      renderWithClient(<JournalCreateForm />);

      const renderedTypeLabels = CREATABLE_TYPES.map(type => TYPE_LABELS[type])
        .filter(label => screen.queryByLabelText(label) !== null)
        .sort();
      const expectedLabels = CREATABLE_TYPES.map(type => TYPE_LABELS[type])
        .slice()
        .sort();

      expect(renderedTypeLabels).toEqual(expectedLabels);
    });
  });

  describe('Inline Editors in Create Mode', () => {
    it('shows event type editor when EVENT is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const eventCheckbox = screen.getByLabelText(/^event$/i);
      await user.click(eventCheckbox);

      expect(screen.getByTestId('event-type-editor')).toBeInTheDocument();
    });

    it('shows outdoor training type editor when OUTDOOR_TRAINING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const outdoorTrainingCheckbox =
        screen.getByLabelText(/^outdoor training$/i);
      await user.click(outdoorTrainingCheckbox);

      expect(
        screen.getByTestId('outdoor-training-type-editor')
      ).toBeInTheDocument();
    });

    it('shows mood rating type editor when MOOD_RATING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const moodCheckbox = screen.getByLabelText(/^mood rating$/i);
      await user.click(moodCheckbox);

      expect(screen.getByTestId('mood-rating-type-editor')).toBeInTheDocument();
    });

    it('shows plan type editor when PLAN is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const planCheckbox = screen.getByLabelText(/^plan$/i);
      await user.click(planCheckbox);

      expect(screen.getByTestId('plan-type-editor')).toBeInTheDocument();
    });

    it('shows travel type editor when TRAVEL is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const travelCheckbox = screen.getByLabelText(/^travel$/i);
      await user.click(travelCheckbox);

      expect(screen.getByTestId('travel-type-editor')).toBeInTheDocument();
    });

    it('shows abseiling type editor when ABSEILING_TRIP is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.click(screen.getByLabelText(/^abseiling trip$/i));

      expect(
        screen.getByTestId('abseiling-trip-type-editor')
      ).toBeInTheDocument();
    });

    it('shows canyoning type editor when CANYONING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.click(screen.getByLabelText(/^canyoning$/i));

      expect(screen.getByTestId('canyoning-type-editor')).toBeInTheDocument();
    });

    it('shows climbing type editor when CLIMBING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.click(screen.getByLabelText(/^climbing$/i));

      expect(screen.getByTestId('climbing-type-editor')).toBeInTheDocument();
    });

    it('shows kayaking type editor when KAYAKING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.click(screen.getByLabelText(/^kayaking$/i));

      expect(screen.getByTestId('kayaking-type-editor')).toBeInTheDocument();
    });

    it('shows cross-country skiing type editor when CROSS_COUNTRY_SKIING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.click(screen.getByLabelText(/^cross-country skiing$/i));

      expect(
        screen.getByTestId('cross-country-skiing-type-editor')
      ).toBeInTheDocument();
    });

    it('hides editor when type is deselected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const eventCheckbox = screen.getByLabelText(/^event$/i);
      await user.click(eventCheckbox);
      expect(screen.getByTestId('event-type-editor')).toBeInTheDocument();

      await user.click(eventCheckbox);
      expect(screen.queryByTestId('event-type-editor')).not.toBeInTheDocument();
    });

    it('editor inputs are enabled in create mode (no Edit button required)', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const eventCheckbox = screen.getByLabelText(/^event$/i);
      await user.click(eventCheckbox);

      const editorContainer = screen.getByTestId('event-type-editor');

      // In create mode, the calendar ID select trigger should be enabled
      const calendarIdInput = within(editorContainer).getByRole('combobox');
      expect(calendarIdInput).not.toBeDisabled();

      // In create mode, the Edit button should NOT be present
      expect(
        within(editorContainer).queryByRole('button', { name: /edit/i })
      ).not.toBeInTheDocument();
    });

    it('mood rating editor initialises with default values in create mode', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const moodCheckbox = screen.getByLabelText(/^mood rating$/i);
      await user.click(moodCheckbox);

      const moodEditor = screen.getByTestId('mood-rating-type-editor');

      // In create mode, sliders should be initialised to 5 (default value)
      const moodValueDisplay =
        within(moodEditor).getByTestId('mood-value-display');
      expect(moodValueDisplay).toHaveTextContent('5');
    });
  });

  describe('Type Dependency Information', () => {
    it('renders selected type details inside a structured panel with dependency badges', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const canyoningCheckbox = screen.getByLabelText(/^canyoning$/i);
      await user.click(canyoningCheckbox);

      const panel = screen.getByTestId('selected-type-panel-CANYONING');

      expect(
        within(panel).getByRole('heading', { name: 'Canyoning' })
      ).toBeInTheDocument();
      expect(
        within(panel).getByText(/automatically adds/i)
      ).toBeInTheDocument();
      expect(
        within(panel).getByTestId('selected-type-dependency-CANYONING-FITNESS')
      ).toHaveTextContent('Fitness');
      expect(
        within(panel).getByTestId(
          'selected-type-dependency-CANYONING-OUTDOOR_ACTIVITY'
        )
      ).toHaveTextContent('Outdoor Activity');
    });

    it('shows dependency info when CANYONING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const canyoningCheckbox = screen.getByLabelText(/^canyoning$/i);
      await user.click(canyoningCheckbox);

      expect(screen.getAllByText(/automatically adds/i).length).toBeGreaterThan(
        0
      );
    });

    it('shows dependency info when BUSHWALKING is selected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const bushwalkingCheckbox = screen.getByLabelText(/^bushwalking$/i);
      await user.click(bushwalkingCheckbox);

      expect(screen.getAllByText(/automatically adds/i).length).toBeGreaterThan(
        0
      );
    });

    it('does not show dependency info for NOTE which has no dependencies', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const noteCheckbox = screen.getByLabelText(/^note$/i);
      await user.click(noteCheckbox);

      expect(screen.queryByText(/automatically adds/i)).not.toBeInTheDocument();
    });

    it('hides dependency info when type is deselected', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      const canyoningCheckbox = screen.getByLabelText(/^canyoning$/i);
      await user.click(canyoningCheckbox);

      expect(
        screen.getByTestId('selected-type-panel-CANYONING')
      ).toBeInTheDocument();

      await user.click(canyoningCheckbox);
      expect(
        screen.queryByTestId('selected-type-panel-CANYONING')
      ).not.toBeInTheDocument();
    });
  });

  describe('Form Submission', () => {
    it('submits form with correct data', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '1', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      const titleInput = screen.getByLabelText(/title/i);
      const contentInput = screen.getByLabelText(/content/i);
      const noteCheckbox = screen.getByLabelText(/^note$/i);

      await user.type(titleInput, 'Test Journal');
      await user.type(contentInput, 'Test content');
      await user.click(noteCheckbox);

      const submitButton = screen.getByRole('button', {
        name: /create journal/i,
      });
      await user.click(submitButton);

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            title: 'Test Journal',
            content: 'Test content',
            types: [JournalType.NOTE],
          })
        );
      });
    });

    it('includes mood data in type_data when MOOD_RATING is selected', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '1', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Mood Journal');

      const moodCheckbox = screen.getByLabelText(/^mood rating$/i);
      await user.click(moodCheckbox);

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            types: [JournalType.MOOD_RATING],
            type_data: expect.objectContaining({
              [JournalType.MOOD_RATING]: expect.any(Object),
            }),
          })
        );
      });
    });

    it('includes event data in type_data when EVENT is selected', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '2', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Event Journal');

      const eventCheckbox = screen.getByLabelText(/^event$/i);
      await user.click(eventCheckbox);

      const selectTrigger = screen.getByTestId('calendar-id-input');
      await user.click(selectTrigger);
      await user.keyboard('[ArrowDown]');
      await user.keyboard('[Enter]');

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            types: [JournalType.EVENT],
            type_data: expect.objectContaining({
              [JournalType.EVENT]: expect.objectContaining({
                calendar_id: 'calendar-uuid-123',
              }),
            }),
          })
        );
      });
    });

    /**
     * `journal_calendar_info.timezone` is the zone the backend and the Google
     * sync read a journal's `event_date_range` bounds back through, so the
     * range and the event travelling in one create request have to agree about
     * it. They did not: the range was anchored on the user's own zone while the
     * event recorded its own, which put an event on the wrong calendar day for
     * everything that resolves those bounds (#1401).
     *
     * The expected instant does not depend on the ambient zone, which is the
     * point of the fix: the day comes from the picker and the anchor comes from
     * the event.
     */
    it('anchors the date range in the zone the event records', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '4', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Conference');
      await user.click(screen.getByLabelText(/^event$/i));

      const selectTrigger = screen.getByTestId('calendar-id-input');
      await user.click(selectTrigger);
      await user.keyboard('[ArrowDown]');
      await user.keyboard('[Enter]');

      const timezoneInput = screen.getByLabelText(/timezone/i);
      await user.clear(timezoneInput);
      await user.type(timezoneInput, 'America/Los_Angeles');

      // `fireEvent.change` rather than typing: a date input emits an onChange
      // per keystroke, and the partial values in between parse as invalid
      // dates that leave the field in an error state the form never leaves.
      const [startDate, endDate] = screen.getAllByLabelText(/date/i);
      fireEvent.change(startDate, { target: { value: '2025-01-15' } });
      fireEvent.change(endDate, { target: { value: '2025-01-15' } });

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            event_date_range: expect.objectContaining({
              // 15 January at Los Angeles midnight. The user's own zone would
              // have produced a different instant, read back as another day.
              start: '2025-01-15T08:00:00.000Z',
            }),
          })
        );
      });
    });

    /**
     * A new event has no zone of its own yet, so it takes the user's — and it
     * must be the *configured* one, because that is what the date range it is
     * submitted alongside will be anchored in. Seeding it from the browser
     * instead is what made the two disagree.
     */
    it('seeds a new event with the configured zone', async () => {
      const user = userEvent.setup();
      renderWithClient(<JournalCreateForm />);

      await user.click(screen.getByLabelText(/^event$/i));

      expect(await screen.findByLabelText(/timezone/i)).toHaveValue(
        'Pacific/Auckland'
      );
    });

    it('includes plan type_data key when PLAN is selected', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '3', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Plan Journal');

      const planCheckbox = screen.getByLabelText(/^plan$/i);
      await user.click(planCheckbox);

      // Verify the plan editor rendered (confirming type selection worked)
      expect(await screen.findByTestId('plan-type-editor')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            types: [JournalType.PLAN],
            type_data: expect.objectContaining({
              [JournalType.PLAN]: expect.objectContaining({
                // Initial empty state: the plan editor always emits documents: [] on mount
                documents: expect.any(Array),
              }),
            }),
          })
        );
      });
    });

    it('includes canyoning data in type_data when CANYONING is selected', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '4', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Canyon Journal');
      await user.click(screen.getByLabelText(/^canyoning$/i));

      await user.type(screen.getByTestId('french-grade-input'), 'v3a2iv**');
      await user.type(screen.getByTestId('water-gauge-name-input'), 'Kowmung');
      await user.type(screen.getByTestId('water-gauge-level-input'), '8');

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            types: expect.arrayContaining([JournalType.CANYONING]),
            type_data: expect.objectContaining({
              [JournalType.CANYONING]: expect.objectContaining({
                french_grade: 'v3a2IV**',
                water_guage_name: 'Kowmung',
                water_guage_level: 8,
              }),
            }),
          })
        );
      });
    });

    it('persists template_id onto the consolidated abseiling block when a template is selected for CANYONING', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '9', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Templated Canyon');
      await user.click(screen.getByLabelText(/^canyoning$/i));

      await user.click(screen.getByTestId('mock-template-selector-canyoning'));

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            type_data: expect.objectContaining({
              [JournalType.ABSEILING_TRIP]: expect.objectContaining({
                template_id: 'tpl-consolidated-1',
                // The jump pitch is not an abseil but still descends 5m.
                number_of_abseils: 2,
                total_length: 50,
                pitches: [
                  expect.objectContaining({
                    pitch_number: 1,
                    notes: 'Wet start, keep left',
                  }),
                  expect.objectContaining({ pitch_number: 2 }),
                  expect.objectContaining({
                    pitch_number: 3,
                    pitch_type: 'jump',
                  }),
                ],
              }),
            }),
          })
        );
      });

      // The consolidated abseiling block is the sole home for template_id; the
      // canyoning block must not carry its own template_id but does receive
      // the template's canyon-specific fields.
      const submitted = mockMutateAsync.mock.calls[0][0] as {
        type_data: Record<string, Record<string, unknown>>;
      };
      expect(
        submitted.type_data[JournalType.CANYONING]?.template_id
      ).toBeUndefined();
      expect(submitted.type_data[JournalType.CANYONING]?.french_grade).toBe(
        'v4a3IV'
      );
    });

    it('keeps user-entered subtype fields when the selected template has none', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '11', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Sticky Canyon Fields');
      await user.click(screen.getByLabelText(/^canyoning$/i));

      // User fills a canyoning field first…
      fireEvent.change(screen.getByTestId('french-grade-input'), {
        target: { value: 'v3a2IV' },
      });

      // …then selects a template that carries no canyon-specific fields. The
      // remounted canyoning editor must be reseeded with the user's values.
      await user.click(
        screen.getByTestId('mock-template-selector-nopitch-canyoning')
      );

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            type_data: expect.objectContaining({
              [JournalType.CANYONING]: expect.objectContaining({
                french_grade: 'v3a2IV',
              }),
            }),
          })
        );
      });
    });

    it('links a pitch-less template without clearing user-entered abseil data', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '10', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Manual Abseil');
      await user.click(screen.getByLabelText(/^abseiling trip$/i));

      // User enters their own abseil counts first.
      await user.type(screen.getByTestId('number-of-abseils-input'), '5');
      await user.type(screen.getByTestId('total-length-input'), '200');

      // Selecting a template that has no standard pitches should only link the
      // reference, not wipe the manually-entered data.
      await user.click(
        screen.getByTestId('mock-template-selector-nopitch-abseiling')
      );

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            type_data: expect.objectContaining({
              [JournalType.ABSEILING_TRIP]: expect.objectContaining({
                template_id: 'tpl-nopitch-1',
                number_of_abseils: 5,
                total_length: 200,
              }),
            }),
          })
        );
      });
    });

    it('includes abseiling data in type_data when ABSEILING_TRIP is selected', async () => {
      const user = userEvent.setup();
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '5', type: 'journals', attributes: {} },
      });

      renderWithClient(<JournalCreateForm />);

      await user.type(screen.getByLabelText(/title/i), 'Abseil Journal');
      await user.click(screen.getByLabelText(/^abseiling trip$/i));
      await user.type(screen.getByTestId('number-of-abseils-input'), '4');
      await user.type(screen.getByTestId('total-length-input'), '120');

      await user.click(screen.getByRole('button', { name: /create journal/i }));

      await waitFor(() => {
        expect(mockMutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            types: expect.arrayContaining([JournalType.ABSEILING_TRIP]),
            type_data: expect.objectContaining({
              [JournalType.ABSEILING_TRIP]: expect.objectContaining({
                number_of_abseils: 4,
                total_length: 120,
              }),
            }),
          })
        );
      });
    });

    it('submits the latest abseiling type_data after a same-tick edit and submit', async () => {
      const user = userEvent.setup();
      const consoleErrorSpy = jest
        .spyOn(console, 'error')
        .mockImplementation(() => undefined);
      mockMutateAsync.mockResolvedValueOnce({
        data: { id: '6', type: 'journals', attributes: {} },
      });

      try {
        renderWithClient(<JournalCreateForm />);

        await user.type(
          screen.getByLabelText(/title/i),
          'Immediate Abseil Journal'
        );
        await user.click(screen.getByLabelText(/^abseiling trip$/i));

        const numberOfAbseilsInput = screen.getByTestId(
          'number-of-abseils-input'
        );
        const totalLengthInput = screen.getByTestId('total-length-input');
        const submitButton = screen.getByRole('button', {
          name: /create journal/i,
        });

        await act(async () => {
          fireEvent.change(numberOfAbseilsInput, { target: { value: '7' } });
          fireEvent.change(totalLengthInput, { target: { value: '210' } });
          fireEvent.click(submitButton);
        });

        await waitFor(() => {
          expect(mockMutateAsync).toHaveBeenCalledWith(
            expect.objectContaining({
              types: expect.arrayContaining([JournalType.ABSEILING_TRIP]),
              type_data: expect.objectContaining({
                [JournalType.ABSEILING_TRIP]: expect.objectContaining({
                  number_of_abseils: 7,
                  total_length: 210,
                }),
              }),
            })
          );
        });

        expect(consoleErrorSpy).not.toHaveBeenCalled();
      } finally {
        consoleErrorSpy.mockRestore();
      }
    });
  });
});
