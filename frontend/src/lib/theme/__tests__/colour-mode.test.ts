/**
 * @jest-environment jsdom
 */

import { act, renderHook } from '@testing-library/react';

import { STORAGE_KEYS } from '@/lib/constants';
import { setDarkMode, toggleDarkMode, useDarkMode } from '../colour-mode';

const html = () => document.documentElement;

describe('colour mode', () => {
  beforeEach(() => {
    html().classList.remove('dark');
    html().removeAttribute('data-palette');
    localStorage.clear();
  });

  it('setDarkMode adds the dark class and saves the choice', () => {
    setDarkMode(true);

    expect(html()).toHaveClass('dark');
    expect(localStorage.getItem(STORAGE_KEYS.THEME)).toBe('dark');
  });

  it('setDarkMode clears the dark class and saves the choice', () => {
    html().classList.add('dark');

    setDarkMode(false);

    expect(html()).not.toHaveClass('dark');
    expect(localStorage.getItem(STORAGE_KEYS.THEME)).toBe('light');
  });

  it('toggleDarkMode flips the mode each time', () => {
    toggleDarkMode();
    expect(html()).toHaveClass('dark');

    toggleDarkMode();
    expect(html()).not.toHaveClass('dark');
    expect(localStorage.getItem(STORAGE_KEYS.THEME)).toBe('light');
  });

  it('useDarkMode reads the current mode', () => {
    html().classList.add('dark');

    const { result } = renderHook(() => useDarkMode());

    expect(result.current).toBe(true);
  });

  it('useDarkMode follows a class change made by someone else', async () => {
    const { result } = renderHook(() => useDarkMode());
    expect(result.current).toBe(false);

    await act(async () => {
      html().classList.add('dark');
    });

    expect(result.current).toBe(true);
  });

  it('useDarkMode does not re-render for a palette change', async () => {
    let renders = 0;
    renderHook(() => {
      renders += 1;
      return useDarkMode();
    });
    const rendersBefore = renders;

    await act(async () => {
      html().setAttribute('data-palette', 'emerald');
    });

    expect(renders).toBe(rendersBefore);
  });
});
