<script lang="ts">
  // A row (or grid) of memory cards: a tall cover photo with its title over a soft gradient.
  import Icon from './Icon.svelte';
  import { media, type MemoryCard } from './api';
  export let cards: MemoryCard[];
  export let open: (card: MemoryCard) => void;
  export let layout: 'row' | 'grid' = 'row';
  let rail: HTMLDivElement,
    canBack = false,
    canForward = false;
  function update() {
    if (!rail) return;
    canBack = rail.scrollLeft > 4;
    canForward = rail.scrollLeft + rail.clientWidth < rail.scrollWidth - 4;
  }
  function scroll(direction: number) {
    rail.scrollBy({ left: direction * rail.clientWidth * 0.8, behavior: 'smooth' });
  }
  $: if (cards && rail) requestAnimationFrame(update);
  const icon = (kind: MemoryCard['kind']) =>
    kind === 'trip'
      ? 'pin'
      : kind === 'people'
        ? 'person'
        : kind === 'year'
          ? 'memories'
          : 'calendar';
</script>

<div class="memory-strip {layout}">
  {#if layout === 'row' && canBack}<button
      class="rail-btn back"
      aria-label="Earlier memories"
      on:click={() => scroll(-1)}><Icon name="prev" size={18} /></button
    >{/if}
  <div class="memory-rail" bind:this={rail} on:scroll={update}>
    {#each cards as card (card.key)}
      <button
        class="memory-card"
        data-memory={card.kind}
        aria-label={card.title + ', ' + card.subtitle}
        on:click={() => open(card)}
      >
        <img src={media('thumb', card.coverId)} alt="" loading="lazy" draggable="false" />
        <span class="memory-shade"></span>
        <span class="memory-text"
          ><small><Icon name={icon(card.kind)} size={13} />{card.subtitle}</small><strong
            >{card.title}</strong
          ></span
        >
      </button>
    {/each}
  </div>
  {#if layout === 'row' && canForward}<button
      class="rail-btn forward"
      aria-label="More memories"
      on:click={() => scroll(1)}><Icon name="next" size={18} /></button
    >{/if}
</div>

<style>
  .memory-strip {
    position: relative;
  }
  .memory-rail {
    display: flex;
    gap: 12px;
    overflow-x: auto;
    scroll-snap-type: x proximity;
    scrollbar-width: none;
    padding: 2px 2px 8px;
  }
  .memory-rail::-webkit-scrollbar {
    display: none;
  }
  .grid .memory-rail {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(178px, 1fr));
    overflow: visible;
    gap: 16px;
  }
  .memory-card {
    position: relative;
    flex: none;
    width: clamp(150px, 14vw, 190px);
    aspect-ratio: 3/4;
    padding: 0;
    border: 0;
    border-radius: var(--r-lg);
    overflow: hidden;
    background: var(--media);
    scroll-snap-align: start;
    box-shadow: var(--shadow-2);
    transition:
      transform var(--t-med) var(--ease),
      box-shadow var(--t-med) var(--ease);
  }
  .grid .memory-card {
    width: auto;
  }
  .memory-card:hover {
    transform: translateY(-3px);
    box-shadow: var(--shadow-3);
  }
  .memory-card img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    transition: transform var(--t-slow) var(--ease-out);
  }
  .memory-card:hover img {
    transform: scale(1.04);
  }
  .memory-shade {
    position: absolute;
    inset: 0;
    background: linear-gradient(180deg, transparent 42%, rgba(8, 12, 10, 0.78));
  }
  .memory-text {
    position: absolute;
    left: 12px;
    right: 12px;
    bottom: 12px;
    display: grid;
    gap: 3px;
    text-align: left;
    color: #fff;
  }
  .memory-text strong {
    font: 400 22px/1.08 var(--serif);
    letter-spacing: -0.01em;
    text-shadow: 0 1px 8px rgba(0, 0, 0, 0.35);
  }
  .memory-text small {
    display: flex;
    align-items: center;
    gap: 5px;
    color: rgba(255, 255, 255, 0.85);
    font-size: var(--fs-xs);
    font-weight: 600;
  }
  .rail-btn {
    position: absolute;
    top: calc(50% - 22px);
    z-index: 2;
    display: grid;
    place-items: center;
    width: 38px;
    height: 38px;
    border: 0;
    border-radius: 50%;
    background: var(--raised);
    color: var(--ink);
    box-shadow: var(--shadow-3);
  }
  .rail-btn.back {
    left: -14px;
  }
  .rail-btn.forward {
    right: -14px;
  }
</style>
