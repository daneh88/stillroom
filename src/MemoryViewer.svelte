<script lang="ts">
  // A full-screen story: one photo at a time with a slow zoom, progress segments and auto-advance.
  import { onDestroy, onMount } from 'svelte';
  import Icon from './Icon.svelte';
  import { call, dayLabel, explain, media, type Inspect, type MemoryCard, type Photo } from './api';
  export let memory: MemoryCard;
  export let close: () => void;
  export let inspect: Inspect;
  export let hidden: () => void = () => {};

  const SLIDE = 5000;
  let dialog: HTMLDialogElement,
    index = 0,
    paused = false,
    grid = false,
    elapsed = 0,
    last = 0,
    frame = 0,
    error = '';
  let ready = new Set<number>(),
    details = new Map<number, Photo>();
  $: id = memory.photoIds[index];
  $: detail = details.get(id);
  $: progress = Math.min(1, elapsed / SLIDE);

  // Ask the engine for the large preview of this and the next two photos.
  async function prepare(at: number) {
    for (const pid of memory.photoIds.slice(at, at + 3)) {
      if (details.has(pid)) continue;
      try {
        const photo = await call<Photo>('photo', { id: pid });
        details.set(pid, photo);
        details = details;
        ready.add(pid);
        ready = ready;
      } catch {
        ready.add(pid);
        ready = ready;
      }
    }
  }
  $: prepare(index);
  function go(step: number) {
    const next = index + step;
    if (next < 0) {
      elapsed = 0;
      return;
    }
    if (next >= memory.photoIds.length) {
      paused = true;
      grid = true;
      return;
    }
    index = next;
    elapsed = 0;
  }
  function tick(now: number) {
    if (!paused && !grid && ready.has(id)) elapsed += Math.min(100, now - (last || now));
    last = now;
    if (elapsed >= SLIDE) go(1);
    frame = requestAnimationFrame(tick);
  }
  function key(e: KeyboardEvent) {
    if (grid) return;
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      go(1);
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      go(-1);
    } else if (e.key === ' ') {
      e.preventDefault();
      paused = !paused;
    }
  }
  async function hide() {
    try {
      await call('hide_memory', { key: memory.key });
      hidden();
      close();
    } catch (e) {
      error = explain(e);
    }
  }
  onMount(() => {
    dialog.showModal();
    frame = requestAnimationFrame(tick);
  });
  onDestroy(() => {
    cancelAnimationFrame(frame);
    dialog?.close();
  });
</script>

<dialog
  class="memory-viewer"
  bind:this={dialog}
  aria-label={memory.title}
  on:cancel={(e) => {
    e.preventDefault();
    close();
  }}
  on:keydown={key}
>
  {#if !grid}
    <div class="story" data-memory-viewer>
      {#key id}
        <img
          class="story-photo"
          class:moving={!paused}
          src={ready.has(id) && detail && !detail.videoId
            ? media('preview', id)
            : media('thumb', id)}
          alt=""
          draggable="false"
        />
      {/key}
      <div class="story-top">
        <div class="segments" aria-hidden="true"
          >{#each memory.photoIds as _, i}<span
              ><i style:width={(i < index ? 1 : i === index ? progress : 0) * 100 + '%'}></i></span
            >{/each}</div
        >
        <div class="story-head">
          <div
            ><strong>{memory.title}</strong><small
              >{detail ? dayLabel(detail.captured) : memory.subtitle}{detail?.location?.label
                ? ' · ' + detail.location.label
                : ''}</small
            ></div
          >
          <div class="story-actions">
            <button
              class="story-btn"
              aria-label={paused ? 'Play' : 'Pause'}
              data-memory-pause
              on:click={() => (paused = !paused)}
              ><Icon name={paused ? 'play' : 'pause'} size={18} /></button
            >
            <button
              class="story-btn"
              aria-label="View all photos in this memory"
              on:click={() => {
                grid = true;
                paused = true;
              }}><Icon name="timeline" size={18} /></button
            >
            <button class="story-btn" aria-label="Close memory" on:click={close}
              ><Icon name="close" size={18} /></button
            >
          </div>
        </div>
      </div>
      <button class="tap back" aria-label="Previous photo" on:click={() => go(-1)}></button>
      <button class="tap forward" aria-label="Next photo" on:click={() => go(1)}></button>
      {#if index === 0}<div class="story-title" aria-hidden="true"
          ><small>{memory.subtitle}</small><h2>{memory.title}</h2></div
        >{/if}
    </div>
  {:else}
    <div class="memory-grid-view">
      <header
        ><div><h2>{memory.title}</h2><p>{memory.subtitle} · {memory.count} photos</p></div>
        <div class="button-row"
          ><button
            class="soft-btn"
            on:click={() => {
              grid = false;
              index = 0;
              elapsed = 0;
              paused = false;
            }}><Icon name="play" size={15} />Play again</button
          >
          <button class="soft-btn" on:click={hide}>Hide this memory</button>
          <button class="circle-btn" aria-label="Close memory" on:click={close}
            ><Icon name="close" size={17} /></button
          ></div
        ></header
      >
      {#if error}<p class="form-error" role="alert">{error}</p>{/if}
      <div class="all-photos"
        >{#each memory.photoIds as pid (pid)}<button
            class="photo-tile"
            aria-label="Open photo"
            on:click={() =>
              inspect(
                pid,
                memory.photoIds.map((i) => ({ id: i })),
              )}><img src={media('thumb', pid)} alt="" loading="lazy" /></button
          >{/each}</div
      >
    </div>
  {/if}
</dialog>

<style>
  .memory-viewer {
    width: 100vw;
    height: 100vh;
    max-width: none;
    max-height: none;
    margin: 0;
    padding: 0;
    border: 0;
    border-radius: 0;
    background: #050706;
    color: #fff;
    overflow: hidden;
  }
  .memory-viewer::backdrop {
    background: #050706;
  }
  .story {
    position: relative;
    width: 100%;
    height: 100%;
    display: grid;
    place-items: center;
    overflow: hidden;
  }
  .story-photo {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: contain;
    animation: fade-in 420ms var(--ease) both;
  }
  .story-photo.moving {
    animation:
      fade-in 420ms var(--ease) both,
      drift 6s linear both;
  }
  @keyframes fade-in {
    from {
      opacity: 0;
    }
  }
  @keyframes drift {
    from {
      transform: scale(1);
    }
    to {
      transform: scale(1.06);
    }
  }
  .story-top {
    position: absolute;
    left: 0;
    right: 0;
    top: 0;
    z-index: 3;
    padding: 14px 20px 40px;
    background: linear-gradient(180deg, rgba(0, 0, 0, 0.55), transparent);
  }
  .segments {
    display: flex;
    gap: 4px;
  }
  .segments span {
    flex: 1;
    height: 3px;
    border-radius: 3px;
    background: rgba(255, 255, 255, 0.28);
    overflow: hidden;
  }
  .segments i {
    display: block;
    height: 100%;
    background: #fff;
  }
  .story-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-top: 12px;
  }
  .story-head strong,
  .story-head small {
    display: block;
  }
  .story-head small {
    color: rgba(255, 255, 255, 0.78);
    margin-top: 2px;
  }
  .story-actions {
    display: flex;
    gap: 6px;
  }
  .story-btn {
    display: grid;
    place-items: center;
    width: 40px;
    height: 40px;
    border: 0;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.14);
    color: #fff;
    backdrop-filter: blur(10px);
  }
  .story-btn:hover {
    background: rgba(255, 255, 255, 0.26);
  }
  .tap {
    position: absolute;
    top: 90px;
    bottom: 0;
    z-index: 2;
    width: 35%;
    border: 0;
    background: transparent;
    cursor: pointer;
  }
  .tap.back {
    left: 0;
  }
  .tap.forward {
    right: 0;
    width: 65%;
  }
  .tap:focus-visible {
    outline: 2px solid rgba(255, 255, 255, 0.7);
    outline-offset: -6px;
  }
  .story-title {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 2;
    padding: 80px 40px 46px;
    background: linear-gradient(0deg, rgba(0, 0, 0, 0.65), transparent);
    pointer-events: none;
    animation: fade-in 600ms var(--ease) both;
  }
  .story-title h2 {
    font: 400 clamp(40px, 5vw, 72px) / 1 var(--serif);
    letter-spacing: -0.02em;
  }
  .story-title small {
    color: rgba(255, 255, 255, 0.82);
    font-size: var(--fs-base);
  }
  .memory-grid-view {
    height: 100%;
    overflow: auto;
    padding: 28px clamp(20px, 4vw, 64px);
    background: var(--paper);
    color: var(--ink);
  }
  .memory-grid-view header {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 16px;
    margin-bottom: 20px;
    flex-wrap: wrap;
  }
  .memory-grid-view h2 {
    font: 400 var(--fs-display) / 1.02 var(--serif);
    letter-spacing: -0.02em;
  }
  .memory-grid-view p {
    color: var(--muted);
    margin-top: 6px;
  }
  .all-photos {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 3px;
  }
  .all-photos .photo-tile {
    aspect-ratio: 1;
    max-width: none;
    border-radius: var(--r-xs);
    overflow: hidden;
    background: var(--media);
  }
  .all-photos img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  @media (prefers-reduced-motion: reduce) {
    .story-photo.moving {
      animation: fade-in 1ms both;
    }
  }
</style>
