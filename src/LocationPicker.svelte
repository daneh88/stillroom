<script lang="ts">
  // Choose where selected photos were taken: search for a town or click the map.
  import { onDestroy } from 'svelte';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  import WorldMap from './WorldMap.svelte';
  import { call, countLabel, explain, type Focus, type PlaceHit } from './api';
  export let photoIds: number[];
  export let close: () => void;
  export let saved: (message: string) => void;

  let text = '',
    results: PlaceHit[] = [],
    chosen: { lat: number; lon: number; label: string } | undefined,
    focus: Focus | undefined;
  let busy = false,
    error = '',
    timer: ReturnType<typeof setTimeout> | undefined,
    serial = 0,
    cities: [string, number, number, number][] = [];
  call<{ cities: [string, number, number, number][] }>('map_labels')
    .then((r) => (cities = r.cities))
    .catch(() => {});
  function search() {
    clearTimeout(timer);
    const mine = ++serial;
    if (text.trim().length < 2) {
      results = [];
      return;
    }
    timer = setTimeout(async () => {
      try {
        const r = await call<{ library: PlaceHit[]; world: PlaceHit[] }>('place_search', { text });
        if (mine === serial) results = [...r.library, ...r.world].slice(0, 8);
      } catch (e) {
        error = explain(e);
      }
    }, 180);
  }
  function choose(hit: PlaceHit) {
    chosen = { lat: hit.lat, lon: hit.lon, label: hit.label };
    focus = { lat: hit.lat, lon: hit.lon, zoom: 10 };
    results = [];
    text = hit.label;
  }
  function pick(lat: number, lon: number) {
    chosen = { lat, lon, label: lat.toFixed(4) + ', ' + lon.toFixed(4) };
  }
  async function save(clear = false) {
    if (busy || (!clear && !chosen)) return;
    busy = true;
    error = '';
    try {
      await call(
        'set_location',
        clear ? { photoIds, clear: true } : { photoIds, lat: chosen!.lat, lon: chosen!.lon },
      );
      saved(
        clear
          ? 'Location removed from ' + countLabel(photoIds.length, 'photo') + '.'
          : countLabel(photoIds.length, 'photo') + ' placed at ' + chosen!.label + '.',
      );
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
  onDestroy(() => clearTimeout(timer));
</script>

<Modal
  title="Set location"
  wide
  close={() => {
    if (!busy) close();
  }}
>
  <div class="modal-body location-picker">
    <header class="modal-heading"
      ><h2>Set location</h2><button
        class="circle-btn"
        aria-label="Close"
        disabled={busy}
        on:click={close}><Icon name="close" size={17} /></button
      ></header
    >
    <p class="help"
      >Search for a town or click the map to place {countLabel(photoIds.length, 'photo')}. Your
      choice replaces any location stored in the files, inside Stillroom only.</p
    >
    <div class="picker-search">
      <label class="search-box"
        ><Icon name="search" size={15} /><input
          bind:value={text}
          on:input={search}
          placeholder="Find a town or city"
          aria-label="Find a town or city"
          type="search"
        /></label
      >
      {#if results.length}<div class="picker-results" role="listbox" aria-label="Matching places"
          >{#each results as hit (hit.label + hit.lat)}<button
              role="option"
              aria-selected="false"
              on:click={() => choose(hit)}><Icon name="pin" size={15} />{hit.label}</button
            >{/each}</div
        >{/if}
    </div>
    <div class="picker-map"
      ><WorldMap
        points={[]}
        {cities}
        {focus}
        {pick}
        marker={chosen}
        label="Click to choose where these photos were taken"
      /></div
    >
    {#if error}<p class="form-error" role="alert">{error}</p>{/if}
    <div class="modal-actions">
      <span class="picked-place"
        >{#if chosen}<Icon name="pin" size={15} />{chosen.label}{:else}No place chosen{/if}</span
      >
      <button class="soft-btn" disabled={busy} on:click={() => save(true)}>Remove location</button>
      <button class="primary-btn" disabled={busy || !chosen} on:click={() => save()}
        >{busy ? 'Saving…' : 'Save location'}</button
      >
    </div>
  </div>
</Modal>

<style>
  .picker-search {
    position: relative;
    margin: 14px 0 12px;
  }
  .picker-search .search-box {
    width: 100%;
  }
  .picker-results {
    position: absolute;
    z-index: 5;
    left: 0;
    right: 0;
    top: 44px;
    display: grid;
    padding: 6px;
    border: 1px solid var(--line);
    border-radius: var(--r-md);
    background: var(--raised);
    box-shadow: var(--shadow-3);
  }
  .picker-results button {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px;
    border: 0;
    border-radius: var(--r-sm);
    background: none;
    text-align: left;
    color: var(--ink);
  }
  .picker-results button:hover {
    background: var(--hover);
  }
  .picker-map {
    height: min(52vh, 460px);
  }
  .picked-place {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-right: auto;
    color: var(--muted);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
