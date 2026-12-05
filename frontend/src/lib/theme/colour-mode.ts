import { useSyncExternalStore } from 'react';

import { STORAGE_KEYS } from '@/lib/constants';

const DARK_CLASS = 'dark';

function isDark(): boolean {
  return document.documentElement.classList.contains(DARK_CLASS);
}

export function setDarkMode(dark: boolean): void {
  document.documentElement.classList.toggle(DARK_CLASS, dark);
  localStorage.setItem(STORAGE_KEYS.THEME, dark ? 'dark' : 'light');
}

export function toggleDarkMode(): void {
  setDarkMode(!isDark());
}

function subscribeToModeClass(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['class'],
  });
  return () => observer.disconnect();
}

function isDarkOnServer(): boolean {
  return false;
}

export function useDarkMode(): boolean {
  return useSyncExternalStore(subscribeToModeClass, isDark, isDarkOnServer);
}
