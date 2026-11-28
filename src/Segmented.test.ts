import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Segmented from './Segmented.svelte';

const options = [
  { value: 'small', label: 'Small' },
  { value: 'medium', label: 'Medium' },
  { value: 'large', label: 'Large' },
];
let component: ReturnType<typeof mount> | undefined;

function render(value: string, disabled = false) {
  const change = vi.fn();
  component = mount(Segmented, {
    target: document.body,
    props: { label: 'Grid size', value, options, change, disabled },
  });
  flushSync();
  const buttons = [...document.querySelectorAll<HTMLButtonElement>('[role=radio]')];
  return { change, buttons };
}

function press(button: HTMLButtonElement, key: string) {
  button.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
}

afterEach(() => {
  if (component) unmount(component);
  component = undefined;
  document.body.innerHTML = '';
});

describe('Segmented', () => {
  it('is a labelled radio group with only the chosen option in the tab order', () => {
    const { buttons } = render('medium');
    expect(document.querySelector('[role=radiogroup]')?.getAttribute('aria-label')).toBe(
      'Grid size',
    );
    expect(buttons.map((b) => b.getAttribute('aria-checked'))).toEqual(['false', 'true', 'false']);
    expect(buttons.map((b) => b.tabIndex)).toEqual([-1, 0, -1]);
  });

  it('reports a click', () => {
    const { change, buttons } = render('medium');
    buttons[2].click();
    expect(change).toHaveBeenCalledWith('large');
  });

  it('moves with the arrow keys and wraps at both ends', () => {
    const { change, buttons } = render('large');
    press(buttons[2], 'ArrowRight');
    press(buttons[0], 'ArrowLeft');
    press(buttons[1], 'ArrowDown');
    expect(change.mock.calls.map((c) => c[0])).toEqual(['small', 'large', 'large']);
  });

  it('ignores other keys so Tab still leaves the group', () => {
    const { change, buttons } = render('small');
    press(buttons[0], 'Tab');
    expect(change).not.toHaveBeenCalled();
  });

  it('can be locked while work is running', () => {
    const { buttons } = render('small', true);
    expect(buttons.every((b) => b.disabled)).toBe(true);
  });
});
