import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { useState } from 'react';
import userEvent from '@testing-library/user-event';
import { CreateTemplateDialog } from '../CreateTemplateDialog';
import { ActivityTemplateType } from '@/types/journals';
import * as templatesApi from '@/lib/api/templates';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

jest.mock('@/lib/api/templates', () => ({
  createTemplate: jest.fn(),
  updateTemplate: jest.fn(),
}));

const existingTemplate = {
  type: 'activity-templates' as const,
  id: 'tpl-42',
  attributes: {
    name: 'Empress Canyon',
    template_type: ActivityTemplateType.CANYONING,
    region: 'Blue Mountains',
    description: 'Classic starter canyon',
    pitches: [
      {
        pitch_number: 1,
        height: 30,
        notes: 'Wet start',
        pitch_type: 'abseil',
      },
    ],
  },
};

describe('CreateTemplateDialog', () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    jest.clearAllMocks();
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  const renderComponent = (props = {}) => {
    return render(
      <QueryClientProvider client={queryClient}>
        <CreateTemplateDialog
          open={true}
          onOpenChange={jest.fn()}
          defaultTemplateType={ActivityTemplateType.CANYONING}
          onCreated={jest.fn()}
          {...props}
        />
      </QueryClientProvider>
    );
  };

  it('renders correctly', () => {
    renderComponent();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Create Template' })
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Template Name')).toBeInTheDocument();
    expect(screen.getByLabelText('Region')).toBeInTheDocument();
    expect(screen.getByLabelText(/Description/i)).toBeInTheDocument();
    expect(screen.getByText('Standard Pitches')).toBeInTheDocument();
  });

  it('submits the form successfully and calls onCreated', async () => {
    const mockResponse = { data: { id: '1', attributes: { name: 'Test' } } };
    (templatesApi.createTemplate as jest.Mock).mockResolvedValue(mockResponse);

    const handleCreated = jest.fn();
    const handleOpenChange = jest.fn();

    renderComponent({
      onCreated: handleCreated,
      onOpenChange: handleOpenChange,
    });

    await act(async () => {
      fireEvent.change(screen.getByLabelText('Template Name'), {
        target: { value: 'Test Template' },
      });
    });

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Create Template' }));
    });

    await waitFor(() => {
      expect(templatesApi.createTemplate).toHaveBeenCalledWith({
        data: {
          type: 'activity-templates',
          attributes: {
            name: 'Test Template',
            template_type: ActivityTemplateType.CANYONING,
            description: null,
            region: null,
            pitches: null,
          },
        },
      });
      expect(handleCreated).toHaveBeenCalledWith(mockResponse.data);
      expect(handleOpenChange).toHaveBeenCalledWith(false);
    });
  });

  it('includes pitch notes in the create payload', async () => {
    const mockResponse = { data: { id: '1', attributes: { name: 'Test' } } };
    (templatesApi.createTemplate as jest.Mock).mockResolvedValue(mockResponse);

    renderComponent({
      initialPitches: [
        {
          pitch_number: 1,
          height: 30,
          anchor_location: null,
          anchor_type: null,
          did_rescue: null,
          did_setup: null,
          notes: 'Awkward start over the chockstone',
        },
      ],
    });

    await act(async () => {
      fireEvent.change(screen.getByLabelText('Template Name'), {
        target: { value: 'Notes Template' },
      });
    });

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Create Template' }));
    });

    await waitFor(() => {
      expect(templatesApi.createTemplate).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            attributes: expect.objectContaining({
              pitches: [
                expect.objectContaining({
                  pitch_number: 1,
                  notes: 'Awkward start over the chockstone',
                }),
              ],
            }),
          }),
        })
      );
    });
  });

  it('shows validation error if name is empty', async () => {
    renderComponent();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Create Template' }));
    });

    await waitFor(() => {
      expect(screen.getByText('Name is required')).toBeInTheDocument();
    });
  });

  describe('edit mode', () => {
    it('prefills the form from the given template', () => {
      renderComponent({ template: existingTemplate });

      expect(
        screen.getByRole('heading', { name: 'Edit Template' })
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Template Name')).toHaveValue(
        'Empress Canyon'
      );
      expect(screen.getByLabelText('Region')).toHaveValue('Blue Mountains');
      expect(screen.getByLabelText(/Description/i)).toHaveValue(
        'Classic starter canyon'
      );
      // Pitches are seeded into the editor.
      expect(screen.getByLabelText('Notes for pitch 1')).toHaveValue(
        'Wet start'
      );
    });

    it('does not seed create-mode pitches when the template has none', () => {
      renderComponent({
        template: {
          ...existingTemplate,
          attributes: { ...existingTemplate.attributes, pitches: null },
        },
        initialPitches: [{ pitch_number: 1, height: 99 }],
      });

      // The edited template's (empty) pitches win over initialPitches.
      expect(screen.queryByTestId('pitch-row-0')).not.toBeInTheDocument();
    });

    it('sends explicit empty values so cleared fields are persisted', async () => {
      const mockResponse = {
        data: { id: 'tpl-42', attributes: { name: 'Empress Canyon' } },
      };
      (templatesApi.updateTemplate as jest.Mock).mockResolvedValue(
        mockResponse
      );

      renderComponent({ template: existingTemplate });

      await act(async () => {
        fireEvent.change(screen.getByLabelText('Region'), {
          target: { value: '' },
        });
        fireEvent.change(screen.getByLabelText(/Description/i), {
          target: { value: '' },
        });
      });
      await act(async () => {
        fireEvent.click(screen.getByTestId('remove-pitch-0'));
      });

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
      });

      await waitFor(() => {
        // The update endpoint ignores nulls, so clears must be explicit.
        expect(templatesApi.updateTemplate).toHaveBeenCalledWith('tpl-42', {
          data: {
            type: 'activity-templates',
            id: 'tpl-42',
            attributes: expect.objectContaining({
              description: '',
              region: '',
              pitches: [],
            }),
          },
        });
      });
    });

    it('submits changes via updateTemplate, not createTemplate', async () => {
      const mockResponse = {
        data: { id: 'tpl-42', attributes: { name: 'Renamed' } },
      };
      (templatesApi.updateTemplate as jest.Mock).mockResolvedValue(
        mockResponse
      );

      const handleCreated = jest.fn();
      renderComponent({ template: existingTemplate, onCreated: handleCreated });

      await act(async () => {
        fireEvent.change(screen.getByLabelText('Template Name'), {
          target: { value: 'Renamed Canyon' },
        });
      });

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
      });

      await waitFor(() => {
        expect(templatesApi.updateTemplate).toHaveBeenCalledWith('tpl-42', {
          data: {
            type: 'activity-templates',
            id: 'tpl-42',
            attributes: expect.objectContaining({
              name: 'Renamed Canyon',
              template_type: ActivityTemplateType.CANYONING,
              region: 'Blue Mountains',
              description: 'Classic starter canyon',
              pitches: [
                expect.objectContaining({ pitch_number: 1, height: 30 }),
              ],
            }),
          },
        });
        expect(templatesApi.createTemplate).not.toHaveBeenCalled();
        expect(handleCreated).toHaveBeenCalledWith(mockResponse.data);
      });
    });
  });

  describe('focus on close', () => {
    function Editor({ withOpener }: { readonly withOpener: boolean }) {
      const [open, setOpen] = useState(false);
      return (
        <QueryClientProvider client={queryClient}>
          {withOpener && (
            <button type='button' onClick={() => setOpen(true)}>
              Create new template
            </button>
          )}
          <input aria-label='Template' />
          <CreateTemplateDialog
            open={open}
            onOpenChange={setOpen}
            defaultTemplateType={ActivityTemplateType.CANYONING}
            onCreated={jest.fn()}
            returnFocusTo={() =>
              screen.getByRole('textbox', { name: 'Template', hidden: true })
            }
          />
        </QueryClientProvider>
      );
    }

    it('returns focus to the control that opened it', async () => {
      const user = userEvent.setup();
      render(<Editor withOpener />);
      const opener = screen.getByRole('button', {
        name: 'Create new template',
      });

      await user.click(opener);
      await screen.findByRole('dialog');
      await user.keyboard('{Escape}');

      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      await waitFor(() => expect(opener).toHaveFocus());
    });

    it('gives focus to the fallback when the opener has gone', async () => {
      const user = userEvent.setup();
      const { rerender } = render(<Editor withOpener />);

      await user.click(
        screen.getByRole('button', { name: 'Create new template' })
      );
      await screen.findByRole('dialog');
      rerender(<Editor withOpener={false} />);
      await user.keyboard('{Escape}');

      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      await waitFor(() =>
        expect(screen.getByRole('textbox', { name: 'Template' })).toHaveFocus()
      );
    });
  });
});
