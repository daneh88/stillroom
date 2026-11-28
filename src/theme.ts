import { invoke } from '@tauri-apps/api/core';
export type Theme = 'system' | 'light' | 'dark';
const media = window.matchMedia('(prefers-color-scheme: dark)');
export function preference(): Theme {
  const value = localStorage.getItem('stillroom.appearance');
  return value === 'dark' || value === 'light' ? value : 'system';
}
function apply() {
  const choice = preference();
  const theme = choice === 'system' ? (media.matches ? 'dark' : 'light') : choice;
  document.documentElement.dataset.theme = theme;
  material(theme === 'dark');
}
// Windows 11 draws its Mica material behind the sidebar when the host supports it.
async function material(dark: boolean) {
  if (!('__TAURI_INTERNALS__' in window)) return;
  try {
    const result = await invoke<string>('window_material', { dark });
    if (result) document.documentElement.dataset.material = result;
    else delete document.documentElement.dataset.material;
  } catch {
    delete document.documentElement.dataset.material;
  }
}
export function setTheme(theme: Theme) {
  localStorage.setItem('stillroom.appearance', theme);
  apply();
}
export function initialiseTheme() {
  apply();
  media.addEventListener('change', apply);
}
