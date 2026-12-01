/**
 * Whether focusing `element` brings up a phone's on-screen keyboard: a text
 * field, a textarea or an editable region (the journal editor), unless it is
 * read-only.
 */

const TEXT_INPUT_TYPES: ReadonlySet<string> = new Set([
  'text',
  'search',
  'email',
  'tel',
  'url',
  'password',
  'number',
]);

function isEditableRegion(element: Element): boolean {
  const region = element.closest('[contenteditable]');
  return region !== null && region.getAttribute('contenteditable') !== 'false';
}

export function isTextEntryElement(element: Element | null): boolean {
  if (element instanceof HTMLInputElement) {
    return TEXT_INPUT_TYPES.has(element.type) && !element.readOnly;
  }
  if (element instanceof HTMLTextAreaElement) return !element.readOnly;
  return element !== null && isEditableRegion(element);
}
