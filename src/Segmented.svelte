<script lang="ts">
  // A compact single-choice control. Arrow keys move the choice, as in a radio group.
  export let label: string;
  export let value: string;
  export let options: { value: string; label: string }[];
  export let change: (value: string) => void;
  export let disabled = false;
  let group: HTMLDivElement;
  function key(event: KeyboardEvent, index: number) {
    const step =
      event.key === 'ArrowRight' || event.key === 'ArrowDown'
        ? 1
        : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
          ? -1
          : 0;
    if (!step) return;
    event.preventDefault();
    const next = options[(index + step + options.length) % options.length];
    change(next.value);
    queueMicrotask(() => group?.querySelector<HTMLButtonElement>('[aria-checked=true]')?.focus());
  }
</script>

<div class="segmented" role="radiogroup" aria-label={label} bind:this={group}>
  {#each options as option, i (option.value)}
    <button
      type="button"
      role="radio"
      data-value={option.value}
      aria-checked={value === option.value}
      tabindex={value === option.value ? 0 : -1}
      {disabled}
      on:click={() => change(option.value)}
      on:keydown={(e) => key(e, i)}>{option.label}</button
    >
  {/each}
</div>
