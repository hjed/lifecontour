/**
 * @jest-environment jsdom
 */

import { isTextEntryElement } from '../text-entry';

function input(type: string, attributes: Record<string, string> = {}) {
  const element = document.createElement('input');
  element.type = type;
  for (const [name, value] of Object.entries(attributes)) {
    element.setAttribute(name, value);
  }
  return element;
}

function editable(value: string) {
  const element = document.createElement('div');
  element.setAttribute('contenteditable', value);
  return element;
}

describe('isTextEntryElement', () => {
  it.each(['text', 'search', 'email', 'tel', 'url', 'password', 'number'])(
    'is true for an <input type="%s">',
    type => {
      expect(isTextEntryElement(input(type))).toBe(true);
    }
  );

  it.each([
    'checkbox',
    'radio',
    'button',
    'submit',
    'range',
    'date',
    'file',
    'color',
  ])('is false for an <input type="%s">', type => {
    expect(isTextEntryElement(input(type))).toBe(false);
  });

  it('is false for a read-only text input', () => {
    expect(isTextEntryElement(input('text', { readonly: '' }))).toBe(false);
  });

  it('is true for a textarea', () => {
    expect(isTextEntryElement(document.createElement('textarea'))).toBe(true);
  });

  it('is false for a read-only textarea', () => {
    const textarea = document.createElement('textarea');
    textarea.readOnly = true;
    expect(isTextEntryElement(textarea)).toBe(false);
  });

  it.each(['', 'true', 'plaintext-only'])(
    'is true for contenteditable="%s"',
    value => {
      expect(isTextEntryElement(editable(value))).toBe(true);
    }
  );

  it('is true for an element inside an editable region', () => {
    const paragraph = document.createElement('p');
    editable('true').appendChild(paragraph);
    expect(isTextEntryElement(paragraph)).toBe(true);
  });

  it('is false for a region that is not editable (a read-only editor)', () => {
    expect(isTextEntryElement(editable('false'))).toBe(false);
  });

  it('is false for a select, the body and nothing at all', () => {
    expect(isTextEntryElement(document.createElement('select'))).toBe(false);
    expect(isTextEntryElement(document.body)).toBe(false);
    expect(isTextEntryElement(null)).toBe(false);
  });
});
