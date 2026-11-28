<script lang="ts">
  import { onDestroy } from 'svelte';
  import WorldMap from './WorldMap.svelte';
  import Icon from './Icon.svelte';
  import {
    call,
    countLabel,
    media,
    num,
    type Focus,
    type Inspect,
    type MapPoint,
    type PlaceHit,
    type PlacesSummary,
    type Warn,
  } from './api';
  export let revision: number;
  export let inspect: Inspect;
  export let warn: Warn;
  export let focus: Focus | undefined = undefined;

  let points: MapPoint[] = [],
    cities: [string, number, number, number][] = [],
    summary: PlacesSummary | undefined;
  let map: WorldMap,
    loaded = false;
  let panel: { title: string; subtitle: string; ids: number[]; total: number } | undefined,
    panelBusy = false;
  let text = '',
    results: { library: PlaceHit[]; world: PlaceHit[] } = { library: [], world: [] },
    timer: ReturnType<typeof setTimeout> | undefined,
    searchSerial = 0;
  let mapFocus: Focus | undefined = focus;
  $: countries = summary?.countries.length ?? 0;

  async function load(_: number) {
    try {
      const [p, s] = await Promise.all([
        call<{ points: MapPoint[] }>('map_points'),
        call<PlacesSummary>('places_summary'),
      ]);
      points = p.points;
      summary = s;
      loaded = true;
      if (!cities.length)
        cities = (await call<{ cities: [string, number, number, number][] }>('map_labels')).cities;
    } catch (e) {
      warn(e);
    }
  }
  $: load(revision);
  // Opening from a photo or a memory shows that place's photos straight away.
  $: if (focus?.place) showPlace(focus.place, focus.label || 'This place');

  async function showPhotos(title: string, params: Record<string, unknown>) {
    panelBusy = true;
    try {
      const page = await call<{ items: { id: number }[]; total: number }>('photos', {
        ...params,
        limit: 300,
      });
      panel = {
        title,
        subtitle: countLabel(page.total, 'photo'),
        ids: page.items.map((p) => p.id),
        total: page.total,
      };
    } catch (e) {
      warn(e);
    } finally {
      panelBusy = false;
    }
  }
  function showPlace(id: number, label: string) {
    showPhotos(label, { place: id });
  }
  function showCluster(ids: number[], ids_places: Set<number | null>) {
    const only =
      ids_places.size === 1 ? summary?.places.find((p) => p.id === [...ids_places][0]) : undefined;
    panel = {
      title: only
        ? only.town || only.region || only.country
        : countLabel(ids.length, 'photo') + ' nearby',
      subtitle: only
        ? [only.town ? only.region : '', only.country].filter(Boolean).join(', ') +
          ' · ' +
          countLabel(ids.length, 'photo')
        : 'Nearby on the map',
      ids,
      total: ids.length,
    };
  }
  function fly(hit: PlaceHit, zoom = 10) {
    mapFocus = { lat: hit.lat, lon: hit.lon, zoom };
  }
  function searchPlaces() {
    clearTimeout(timer);
    const serial = ++searchSerial;
    if (text.trim().length < 2) {
      results = { library: [], world: [] };
      return;
    }
    timer = setTimeout(async () => {
      try {
        const found = await call<{ library: PlaceHit[]; world: PlaceHit[] }>('place_search', {
          text,
        });
        if (serial === searchSerial) results = found;
      } catch (e) {
        warn(e);
      }
    }, 180);
  }
  onDestroy(() => clearTimeout(timer));
</script>

<header class="page-head">
  <div
    ><h1>Places</h1>
    <p
      >{#if summary}<Icon name="pin" size={16} />{countLabel(points.length, 'photo')} in {countLabel(
          countries,
          'country',
          'countries',
        )}{#if summary.missing}<span class="middle-dot">·</span>{num(summary.missing)} without a location{/if}{:else}Loading
        places…{/if}</p
    >
  </div>
</header>
{#if summary?.pending}<p class="notice" role="status"
    ><Icon name="refresh" size={15} />Reading locations from {countLabel(summary.pending, 'photo')} in
    the background.</p
  >{/if}
{#if summary?.unreadable}<p class="notice" role="status" data-unreadable
    ><Icon name="drive" size={15} />{countLabel(summary.unreadable, 'photo')} couldn’t be read for a
    location. Reconnect their drive or use Rescan folders in Local library, and Stillroom will try again
    next time it starts.</p
  >{/if}

<div class="places-layout">
  <div class="map-frame">
    <WorldMap bind:this={map} {points} {cities} focus={mapFocus} select={showCluster} />
    {#if loaded && !points.length}<div class="map-empty"
        ><Icon name="pin" size={22} /><strong>No photo locations yet</strong><span
          >Photos taken with location turned on appear here. You can also select photos on the
          Timeline and choose Set location.</span
        ></div
      >{/if}
  </div>
  <aside class="place-panel" aria-label="Places">
    {#if panel}
      <div class="panel-head"
        ><button class="back-link" on:click={() => (panel = undefined)}
          ><Icon name="back" size={15} />All places</button
        >
        <h2>{panel.title}</h2><small
          >{panel.subtitle}{panel.total > panel.ids.length
            ? ' · showing ' + panel.ids.length
            : ''}</small
        ></div
      >
      <div class="panel-grid" data-place-photos>
        {#each panel.ids as id (id)}<button
            class="photo-tile"
            aria-label="Open photo"
            on:click={() =>
              inspect(
                id,
                panel?.ids.map((i) => ({ id: i })),
              )}><img src={media('thumb', id)} alt="" loading="lazy" /></button
          >{/each}
      </div>
    {:else}
      <label class="place-search search-box"
        ><Icon name="search" size={15} /><input
          bind:value={text}
          on:input={searchPlaces}
          placeholder="Find a place"
          aria-label="Find a place"
          type="search"
        /></label
      >
      {#if text.trim().length >= 2}
        <div class="place-results">
          {#each results.library as hit (hit.id)}<button
              class="place-row"
              on:click={() => {
                fly(hit, 11);
                showPlace(hit.id ?? 0, hit.label);
              }}
              ><Icon name="pin" size={15} /><span>{hit.label}</span><small>{num(hit.n ?? 0)}</small
              ></button
            >{/each}
          {#each results.world as hit (hit.label + hit.lat)}<button
              class="place-row world"
              on:click={() => fly(hit)}
              ><Icon name="search" size={15} /><span>{hit.label}</span></button
            >{/each}
          {#if !results.library.length && !results.world.length}<p class="quiet"
              >No matching places.</p
            >{/if}
        </div>
      {:else if summary}
        {#if summary.countries.length}
          <h3>Countries</h3>
          <div class="country-list"
            >{#each summary.countries as c (c.country)}<button
                class="country"
                on:click={() => {
                  mapFocus = { lat: c.lat, lon: c.lon, zoom: 5 };
                  showPhotos(c.country, { country: c.country });
                }}
                ><img src={media('thumb', c.cover)} alt="" /><span
                  ><strong>{c.country}</strong><small>{countLabel(c.n, 'photo')}</small></span
                ></button
              >{/each}</div
          >
          <h3>Places</h3>
          <div class="town-list"
            >{#each summary.places.slice(0, 60) as p (p.id)}<button
                class="place-row"
                on:click={() => {
                  mapFocus = { lat: p.lat, lon: p.lon, zoom: 11 };
                  showPlace(p.id, p.label);
                }}
                ><img src={media('thumb', p.cover)} alt="" /><span
                  >{p.town || p.region || p.country}<small
                    >{p.town ? [p.region, p.country].filter(Boolean).join(', ') : p.country}</small
                  ></span
                ><small>{num(p.n)}</small></button
              >{/each}</div
          >
        {/if}
        {#if summary.missing}<button
            class="missing"
            disabled={panelBusy}
            on:click={() => showPhotos('Without a location', { located: false })}
            ><Icon name="warning" size={16} /><span
              ><strong>{countLabel(summary.missing, 'photo')} without a location</strong><small
                >Select them on the Timeline and choose Set location.</small
              ></span
            ></button
          >{/if}
      {/if}
    {/if}
  </aside>
</div>

<style>
  .places-layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 330px;
    gap: 18px;
    height: max(440px, calc(100vh - 250px));
  }
  .map-frame {
    position: relative;
    min-width: 0;
  }
  .map-empty {
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    display: grid;
    justify-items: center;
    gap: 6px;
    max-width: 340px;
    text-align: center;
    padding: 20px 22px;
    border-radius: var(--r-lg);
    background: var(--raised);
    box-shadow: var(--shadow-3);
    color: var(--muted);
  }
  .map-empty strong {
    color: var(--ink);
    font-size: var(--fs-md);
  }
  .place-panel {
    min-width: 0;
    overflow: auto;
    padding: 14px;
    border: 1px solid var(--line);
    border-radius: var(--r-lg);
    background: var(--raised);
    box-shadow: var(--shadow-1);
  }
  .place-search {
    width: 100%;
    margin-bottom: 6px;
  }
  h3 {
    font-size: var(--fs-xs);
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--faint);
    margin: 16px 2px 8px;
    font-weight: 650;
  }
  .country-list {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
  }
  .country {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 6px;
    border: 1px solid var(--line);
    border-radius: var(--r-md);
    background: var(--paper);
    text-align: left;
    min-width: 0;
    transition: border-color var(--t-fast) var(--ease);
  }
  .country:hover {
    border-color: var(--line-strong);
  }
  .country img {
    width: 38px;
    height: 38px;
    border-radius: var(--r-sm);
    object-fit: cover;
    flex: none;
  }
  .country span {
    min-width: 0;
  }
  .country strong,
  .country small {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .country strong {
    font-size: var(--fs-body);
  }
  .place-row {
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
    padding: 7px 6px;
    border: 0;
    border-radius: var(--r-md);
    background: none;
    text-align: left;
    color: var(--ink);
  }
  .place-row:hover {
    background: var(--hover);
  }
  .place-row img {
    width: 34px;
    height: 34px;
    border-radius: 50%;
    object-fit: cover;
    flex: none;
  }
  .place-row > span {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 560;
  }
  .place-row > span small {
    display: block;
    font-weight: 400;
  }
  .place-row.world {
    color: var(--muted);
  }
  .missing {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    width: 100%;
    margin-top: 16px;
    padding: 12px;
    border: 1px dashed var(--line-strong);
    border-radius: var(--r-md);
    background: var(--panel);
    text-align: left;
    color: var(--ink);
  }
  .missing small {
    display: block;
    margin-top: 2px;
  }
  .panel-head {
    margin-bottom: 12px;
  }
  .panel-head h2 {
    font: 400 var(--fs-xl) / 1.15 var(--serif);
    margin: 6px 0 2px;
  }
  .panel-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 3px;
  }
  .panel-grid .photo-tile {
    aspect-ratio: 1;
    max-width: none;
    border-radius: var(--r-xs);
    overflow: hidden;
    background: var(--media);
  }
  .panel-grid img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .quiet {
    color: var(--muted);
    padding: 8px 4px;
  }
  @media (max-width: 980px) {
    .places-layout {
      grid-template-columns: 1fr;
      height: auto;
    }
    .map-frame {
      height: 60vh;
    }
    .place-panel {
      max-height: none;
    }
  }
</style>
