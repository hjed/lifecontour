import { userInitials } from '../user-initials';

describe('userInitials', () => {
  it('takes the first letter of the first two names', () => {
    expect(userInitials({ name: 'ada mary lovelace', email: 'a@b.c' })).toBe(
      'AM'
    );
  });

  it('falls back to the start of the email without a name', () => {
    expect(userInitials({ name: '', email: 'grace@example.com' })).toBe('GR');
  });

  it('falls back to U with neither', () => {
    expect(userInitials({ name: '', email: '' })).toBe('U');
  });
});
