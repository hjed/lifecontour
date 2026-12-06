import { contactTestUtils } from './index';

export const currentContact = contactTestUtils.createMockContact({
  id: '1',
  attributes: { first_name: 'Current', last_name: 'Person' },
});

// `mock`-prefixed so jest.mock factories may reference it lazily.
export const mockOtherContact = contactTestUtils.createMockContact({
  id: '2',
  attributes: { first_name: 'Other', last_name: 'Duplicate' },
});
