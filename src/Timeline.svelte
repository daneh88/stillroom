<script lang="ts">
  import { onDestroy, onMount, tick } from 'svelte';
  import {
    call,
    countLabel,
    dayLabel,
    explain,
    media,
    type Inspect,
    type Photo,
    type Warn,
  } from './api';
  import {
    emptyRule,
    layout,
    monthLabel,
    readGrid,
    rowAt,
    ruleCount,
    saveGrid,
    type GridPrefs,
    type GridRow,
    type TimelineIndex,
    type TimelineRule,
  } from './timeline';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Segmented from './Segmented.svelte';
  import LocationPicker from './LocationPicker.svelte';
  import MemoryStrip from './MemoryStrip.svelte';
  import MemoryViewer from './MemoryViewer.svelte';
  import { throttle, today, type MemoriesResult, type MemoryCard } from './api';
  import TimelineFilters from './TimelineFilters.svelte';

  export let query = '',
    order: 'oldest' | 'newest' = 'newest',
    revision = 0,
    emptyTitle = 'No photos found',
    emptyText = '';
  export let inspect: Inspect;
  export let warn: Warn;
  type Item = Photo & { favourite: boolean; archived: boolean };
  type Collection = 'library' | 'favourites' | 'archive';
  let collection: Collection = 'library',
    rule = emptyRule(),
    prefs = readGrid(),
    filters = false,
    display = false;
  let index: TimelineIndex = { days: [], stacks: {}, total: 0 },
    first = true,
    error = '',
    notice = '';
  let grid: HTMLElement,
    rail: HTMLElement,
    width = 800,
    viewport = 720,
    relativeY = 0,
    railHeight = 0;
  let serial = 0,
    generation = 0,
    lastKey = '',
    timer: ReturnType<typeof setTimeout>,
    frame = 0,
    alive = true;
  let cache = new Map<number, Item>(),
    fetching = new Set<number>(),
    fresh = new Set<number>();
  let selecting = false,
    selected = new Set<number>(),
    dateEditor = false,
    date = '',
    editing = false,
    stack: Item[] = [];
  let jumpMonth = '',
    jumpY = -1;
  $: view = layout(index.days, Math.max(1, width), prefs);
  $: firstRow = rowAt(view.rows, relativeY);
  $: rendered = view.rows.slice(
    Math.max(0, firstRow - 8),
    Math.min(view.rows.length, rowAt(view.rows, relativeY + viewport) + 10),
  );
  $: activeMonth = jumpMonth
    ? Math.max(
        0,
        view.months.findIndex((m) => m.key === jumpMonth),
      )
    : rowAt(view.months, relativeY);
  $: watch(query, order, collection, rule, prefs.stacks, revision);
  $: hydrate(rendered, generation);

  function measure() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!alive || !grid) return;
      viewport = window.innerHeight;
      railHeight = rail?.getBoundingClientRect().height || 0;
      relativeY = Math.max(0, railHeight - grid.getBoundingClientRect().top);
      if (jumpMonth && Math.abs(window.scrollY - jumpY) > 2) jumpMonth = '';
    });
  }
  function jump(which: number) {
    const month = view.months[which];
    if (!month || !grid) return;
    const dest = window.scrollY + grid.getBoundingClientRect().top + month.top - railHeight;
    jumpMonth = month.key;
    jumpY = Math.max(0, Math.min(dest, document.documentElement.scrollHeight - innerHeight));
    window.scrollTo({ top: jumpY, behavior: 'instant' });
    measure();
  }
  function watch(
    q: string,
    sort: string,
    c: Collection,
    r: TimelineRule,
    s: boolean,
    _revision: number,
  ) {
    const key = JSON.stringify([q, sort, c, r, s]),
      reset = key !== lastKey;
    lastKey = key;
    if (reset) {
      selected = new Set();
      jumpMonth = '';
      notice = '';
      if (!first) window.scrollTo({ top: 0, behavior: 'instant' });
    }
    clearTimeout(timer);
    const request = ++serial;
    timer = setTimeout(
      async () => {
        try {
          const result = await call<TimelineIndex>('timeline_index', {
            query: q,
            order: sort,
            collection: c,
            stacks: s,
            ...r,
          });
          if (!alive || request !== serial) return;
          // Existing cards stay visible while a live scan refreshes their metadata.
          index = result;
          fetching = new Set();
          fresh = new Set();
          generation++;
          error = '';
          if (selected.size) {
            const remaining = new Set(result.days.flatMap((day) => day.ids));
            selected = new Set([...selected].filter((id) => remaining.has(id)));
          }
        } catch (e) {
          if (alive && request === serial) {
            error = explain(e);
            warn(e);
          }
        } finally {
          if (alive && request === serial) {
            first = false;
            await tick();
            measure();
          }
        }
      },
      reset && q ? 150 : 0,
    );
  }
  async function hydrate(rows: GridRow[], epoch: number) {
    const needed = rows.flatMap((r) => r.ids).filter((id) => !fresh.has(id) && !fetching.has(id));
    if (!needed.length) return;
    for (const id of needed) fetching.add(id);
    try {
      const next = await call<Item[]>('timeline_items', { photoIds: needed });
      if (alive && generation === epoch) {
        // Keep the rendered window and a bounded set of recently scrolled photos.
        if (cache.size > 900) {
          const keep = new Set(rendered.flatMap((r) => r.ids));
          cache = new Map([...cache].filter(([id]) => keep.has(id)));
          fresh = new Set([...fresh].filter((id) => keep.has(id)));
        }
        for (const p of next) {
          cache.set(p.id, p);
          fresh.add(p.id);
        }
        cache = cache;
      }
    } catch (e) {
      if (alive && generation === epoch) {
        error = explain(e);
        warn(e);
      }
    } finally {
      if (generation === epoch) for (const id of needed) fetching.delete(id);
    }
  }
  function setPrefs(change: Partial<GridPrefs>) {
    prefs = { ...prefs, ...change };
    saveGrid(prefs);
    void tick().then(measure);
  }
  function select(id: number) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selected = next;
  }
  function toggleSelect() {
    selecting = !selecting;
    selected = new Set();
    display = false;
    notice = '';
  }
  async function open(p: Item) {
    if (selecting) {
      select(p.id);
      return;
    }
    if (index.stacks[p.id]) {
      try {
        stack = await call<Item[]>('timeline_items', { photoIds: index.stacks[p.id] });
      } catch (e) {
        warn(e);
      }
    } else {
      inspect(
        p.id,
        index.days.flatMap((day) => day.ids.map((id) => ({ id }))),
      );
    }
  }
  async function flag(photoIds: number[], field: 'favourite' | 'archived', value: boolean) {
    if (editing || !photoIds.length) return;
    editing = true;
    try {
      await call('set_photo_flag', { photoIds, field, value });
      for (const id of photoIds) {
        const old = cache.get(id);
        if (old) cache.set(id, { ...old, [field]: value });
      }
      cache = cache;
      if (selecting) {
        selected = new Set();
        selecting = false;
      }
      notice =
        countLabel(photoIds.length, 'photo') +
        (field === 'favourite'
          ? value
            ? ' added to favourites.'
            : ' removed from favourites.'
          : value
            ? ' archived.'
            : ' returned to the timeline.');
    } catch (e) {
      warn(e);
    } finally {
      editing = false;
    }
  }
  async function correct() {
    if (editing || !date || !selected.size) return;
    editing = true;
    try {
      await call('correct_photo_dates', { photoIds: [...selected], date });
      notice = 'Capture date updated.';
      selected = new Set();
      selecting = false;
      dateEditor = false;
    } catch (e) {
      warn(e);
    } finally {
      editing = false;
    }
  }
  async function pick(id: number) {
    editing = true;
    try {
      await call('set_stack_pick', { photoIds: [id] });
      stack = [];
      notice = 'Stack cover updated.';
    } catch (e) {
      warn(e);
    } finally {
      editing = false;
    }
  }
  let locating = false;
  // Memories lead the full library view, as in a family album opened at today's date.
  let memoryCards: MemoryCard[] = [],
    playing: MemoryCard | undefined,
    memoryVersion = 0;
  async function loadMemories() {
    try {
      memoryCards = (await call<MemoriesResult>('memories', { today: today() })).strip;
    } catch {
      memoryCards = [];
    }
  }
  // Memories score the whole library, so a stream of changes during an import refreshes the strip
  // at most every 15 s; hiding a memory refreshes it at once.
  const memoryLoad = throttle(loadMemories, 15000);
  const requestMemories = (_: number, now = false) => memoryLoad.request(now);
  $: requestMemories(revision);
  $: requestMemories(memoryVersion, true);
  $: showMemories =
    collection === 'library' && !query && !ruleCount(rule) && memoryCards.length > 0;
  // The strip changes where the grid starts, so measure again once it is drawn.
  $: if (showMemories !== undefined) tick().then(measure);
  function located(message: string) {
    locating = false;
    notice = message;
    selected = new Set();
    selecting = false;
  }
  // Thumbnails fade in once decoded instead of popping in.
  function loaded(event: Event) {
    (event.currentTarget as HTMLImageElement).classList.add('loaded');
  }
  onMount(() => {
    measure();
  });
  onDestroy(() => {
    alive = false;
    serial++;
    clearTimeout(timer);
    cancelAnimationFrame(frame);
    memoryLoad.cancel();
  });
</script>

<svelte:window on:scroll={measure} on:resize={measure} />
{#if showMemories}<section class="timeline-memories" aria-label="Memories"
    ><MemoryStrip cards={memoryCards} open={(c) => (playing = c)} /></section
  >{/if}
<div class="timeline-tools">
  <Segmented
    label="Timeline collection"
    value={collection}
    change={(v) => (collection = v as typeof collection)}
    options={[
      { value: 'library', label: 'All photos' },
      { value: 'favourites', label: 'Favourites' },
      { value: 'archive', label: 'Archive' },
    ]}
  />
  <div class="tool-actions">
    <button
      class="soft-btn"
      on:click={() => {
        filters = true;
        display = false;
      }}
      ><Icon name="search" size={15} />Filters{ruleCount(rule)
        ? ' · ' + ruleCount(rule)
        : ''}</button
    >
    <button class="soft-btn" aria-expanded={display} on:click={() => (display = !display)}
      ><Icon name="timeline" size={16} />Layout</button
    >
    <button class="soft-btn" aria-pressed={selecting} on:click={toggleSelect}
      >{selecting ? 'Done' : 'Select'}</button
    >
  </div>
</div>
{#if display}
  <section class="layout-settings" aria-label="Timeline layout">
    <div class="setting"
      ><span>Grid size</span><Segmented
        label="Grid size"
        value={prefs.size}
        change={(v) => setPrefs({ size: v as GridPrefs['size'] })}
        options={[
          { value: 'small', label: 'Small' },
          { value: 'medium', label: 'Medium' },
          { value: 'large', label: 'Large' },
        ]}
      /></div
    >
    <div class="setting"
      ><span>Layout</span><Segmented
        label="Grid layout"
        value={prefs.grouped ? 'days' : 'flow'}
        change={(v) => setPrefs({ grouped: v === 'days' })}
        options={[
          { value: 'flow', label: 'Continuous' },
          { value: 'days', label: 'Group by day' },
        ]}
      /></div
    >
    <label class="switch-label"
      ><input
        class="switch"
        type="checkbox"
        checked={prefs.stacks}
        on:change={(e) => setPrefs({ stacks: e.currentTarget.checked })}
      /> Stack similar shots</label
    >
  </section>
{/if}
{#if selecting}
  <div class="selection-bar"
    ><strong>{selected.size} selected</strong>
    <button
      class="soft-btn"
      disabled={!selected.size || editing}
      on:click={() => flag([...selected], 'favourite', collection !== 'favourites')}
      >{collection === 'favourites' ? 'Remove from favourites' : 'Favourite'}</button
    >
    <button
      class="soft-btn"
      disabled={!selected.size || editing}
      on:click={() => flag([...selected], 'archived', collection !== 'archive')}
      >{collection === 'archive' ? 'Unarchive' : 'Archive'}</button
    >
    <button
      class="soft-btn"
      disabled={!selected.size || editing}
      on:click={() => {
        date = '';
        dateEditor = true;
      }}>Change date</button
    >
    <button class="soft-btn" disabled={!selected.size || editing} on:click={() => (locating = true)}
      ><Icon name="pin" size={15} />Set location</button
    >
  </div>
{/if}
{#if query && !first}<p class="results-count">{countLabel(index.total, 'result')}</p>{/if}
{#if notice}<p class="timeline-notice" role="status">{notice}</p>{/if}
{#if first}<p class="loading" role="status">Loading timeline…</p>
{:else if error}<p class="form-error" role="alert"
    >{error}
    <button
      class="text-btn"
      on:click={() => watch(query, order, collection, rule, prefs.stacks, revision)}>Retry</button
    ></p
  >
{:else if !index.total}
  <div class="empty-small"
    ><Icon name={query ? 'search' : 'photo'} size={25} /><h2
      >{collection === 'archive'
        ? 'Your archive is empty'
        : collection === 'favourites'
          ? 'No favourites yet'
          : ruleCount(rule)
            ? 'No photos match these filters'
            : emptyTitle}</h2
    >
    <p
      >{collection === 'archive'
        ? 'Archived photos stay available in albums and search.'
        : collection === 'favourites'
          ? 'Star a photo on the timeline to find it here.'
          : ruleCount(rule)
            ? 'Try a different combination of people, dates or tags.'
            : emptyText}</p
    ></div
  >
{:else}
  <div class="date-rail" bind:this={rail} data-date-rail>
    <Icon name="calendar" size={16} /><select
      aria-label="Jump to month"
      value={activeMonth}
      on:change={(e) => jump(Number(e.currentTarget.value))}
    >
      {#each view.months as month, i}<option value={i}>{monthLabel(month.key)}</option>{/each}
    </select>
    <input
      type="range"
      aria-label="Timeline date"
      aria-valuetext={monthLabel(view.months[activeMonth]?.key || '')}
      min="0"
      max={Math.max(0, view.months.length - 1)}
      step="1"
      value={activeMonth}
      disabled={view.months.length < 2}
      on:input={(e) => jump(Number(e.currentTarget.value))}
    />
  </div>
  <div
    class="timeline-grid"
    data-timeline-grid={prefs.size}
    bind:this={grid}
    bind:clientWidth={width}
    style:height={view.height + 'px'}
    style:--cols={view.columns}
  >
    {#each rendered as row (row.top)}
      {#if row.heading}<h2 class="day-title" style:top={row.top + 'px'}
          >{dayLabel(row.date, {
            weekday: 'long',
            day: 'numeric',
            month: 'long',
            year: 'numeric',
          })}</h2
        >
      {:else}
        <div class="timeline-row" style:top={row.top + 'px'} style:height={view.side + 'px'}>
          {#each row.ids as id (id)}
            {@const p = cache.get(id)}
            <div class="timeline-cell" class:chosen={selecting && selected.has(id)}>
              {#if !p}<span class="skeleton" aria-hidden="true"></span>{:else}
                <button
                  class="photo-tile"
                  data-timeline-photo={id}
                  title={p.name}
                  aria-label={(selecting ? 'Select ' : 'Open ') + p.name}
                  aria-pressed={selecting ? selected.has(id) : undefined}
                  on:click={() => open(p)}
                >
                  <img
                    src={media('thumb', id)}
                    alt={p.name}
                    decoding="async"
                    on:load={loaded}
                    on:error={loaded}
                  />
                  {#if index.stacks[id]}<span class="tile-badge"
                      ><Icon name="duplicates" size={13} />{index.stacks[id].length} shots</span
                    >
                  {:else if /^(mp4|mov|m4v|webm)$/i.test(p.format)}<span class="tile-badge"
                      ><Icon name="play" size={13} />Video</span
                    >{/if}
                </button>
                {#if selecting}<span class="selection-tick" class:yes={selected.has(id)}
                    >{#if selected.has(id)}<Icon name="check" size={14} />{/if}</span
                  >
                {:else}<button
                    class="star"
                    class:starred={p.favourite}
                    aria-label={(p.favourite ? 'Remove favourite ' : 'Favourite ') + p.name}
                    aria-pressed={p.favourite}
                    disabled={editing}
                    on:click={() => flag([id], 'favourite', !p.favourite)}
                    >{p.favourite ? '★' : '☆'}</button
                  >{/if}
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    {/each}
  </div>
{/if}
{#if filters}<TimelineFilters
    {rule}
    apply={(v) => (rule = v)}
    close={() => (filters = false)}
  />{/if}
{#if dateEditor}
  <Modal
    title="Change capture date"
    close={() => {
      if (!editing) dateEditor = false;
    }}
  >
    <form class="modal-body" on:submit|preventDefault={correct}
      ><h2>Change capture date</h2>
      <p
        >Set a catalogue date for {countLabel(selected.size, 'photo')}. Each photo keeps its time of
        day and its original file.</p
      >
      <label class="form-field">Capture date<input type="date" bind:value={date} required /></label>
      <div class="modal-actions"
        ><button
          class="soft-btn"
          type="button"
          disabled={editing}
          on:click={() => (dateEditor = false)}>Cancel</button
        ><button class="primary-btn" disabled={editing || !date}>Save date</button></div
      >
    </form>
  </Modal>
{/if}
{#if stack.length}
  <Modal title="Photo stack" close={() => (stack = [])}>
    <div class="modal-body"
      ><header class="modal-heading"
        ><h2>Photo stack</h2><button
          class="circle-btn"
          aria-label="Close stack"
          on:click={() => (stack = [])}><Icon name="close" size={16} /></button
        ></header
      >
      <div class="stack-photos"
        >{#each stack as p}<div
            ><button
              class="stack-preview"
              title={p.name}
              on:click={() => {
                const all = stack;
                stack = [];
                inspect(p.id, all);
              }}><img src={media('thumb', p.id)} alt={p.name} /></button
            ><small>{p.name}</small>
            <button
              class="text-btn"
              aria-label={'Use ' + p.name + ' as top pick'}
              disabled={editing || !!index.stacks[p.id]}
              on:click={() => pick(p.id)}
              >{index.stacks[p.id] ? 'Top pick' : 'Set as top pick'}</button
            ></div
          >{/each}</div
      >
    </div>
  </Modal>
{/if}
{#if locating}<LocationPicker
    photoIds={[...selected]}
    close={() => (locating = false)}
    saved={located}
  />{/if}

{#if playing}<MemoryViewer
    memory={playing}
    {inspect}
    close={() => (playing = undefined)}
    hidden={() => memoryVersion++}
  />{/if}

<style>
  .timeline-tools,
  .tool-actions,
  .layout-settings,
  .selection-bar,
  .date-rail {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .timeline-memories {
    margin: -6px 0 26px;
  }
  .timeline-tools {
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 12px;
  }
  .layout-settings,
  .selection-bar {
    padding: 12px 14px;
    background: var(--raised);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-2);
    margin-bottom: 14px;
    gap: 12px 22px;
    animation: drop var(--t-med) var(--ease-out);
  }
  @keyframes drop {
    from {
      opacity: 0;
      transform: translateY(-4px);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }
  .layout-settings .setting {
    display: flex;
    align-items: center;
    gap: 10px;
    color: var(--muted);
    font-size: var(--fs-body);
  }
  .layout-settings .switch-label {
    color: var(--ink-2);
    font-size: var(--fs-body);
  }
  .selection-bar strong {
    margin-right: auto;
  }
  .selection-bar .soft-btn {
    min-height: 30px;
    padding: 4px 8px;
  }
  .timeline-notice {
    color: var(--accent-ink);
    margin: 6px 0;
    font-size: var(--fs-body);
  }
  .date-rail {
    position: sticky;
    top: 0;
    z-index: 3;
    background: var(--translucent);
    backdrop-filter: saturate(1.4) blur(14px);
    color: var(--muted);
    padding: 10px 0;
    margin: 4px 0 10px;
    flex-wrap: nowrap;
    gap: 12px;
  }
  .date-rail select {
    max-width: 48%;
    min-height: 32px;
    padding-top: 5px;
    padding-bottom: 5px;
    font-weight: 600;
  }
  .date-rail input {
    flex: 1;
    min-width: 40px;
  }
  .timeline-grid {
    position: relative;
    overflow-anchor: none;
  }
  .timeline-row,
  .day-title {
    position: absolute;
    left: 0;
    right: 0;
  }
  .day-title {
    font: 620 var(--fs-lg) / 1.2 var(--sans);
    letter-spacing: -0.018em;
    color: var(--ink);
    padding-top: 18px;
  }
  .timeline-row {
    display: grid;
    grid-template-columns: repeat(var(--cols), minmax(0, 1fr));
    gap: 3px;
  }
  .timeline-cell {
    height: 100%;
    overflow: hidden;
    position: relative;
    background: var(--media);
    border-radius: var(--r-xs);
  }
  .timeline-cell .photo-tile {
    width: 100%;
    height: 100%;
    max-width: none;
  }
  .photo-tile img {
    height: 100%;
    width: 100%;
    object-fit: cover;
    display: block;
    opacity: 0;
    transition:
      opacity var(--t-slow) var(--ease),
      filter var(--t-med) var(--ease);
  }
  .photo-tile img:global(.loaded) {
    opacity: 1;
  }
  .timeline-cell::after {
    content: '';
    position: absolute;
    inset: 0;
    pointer-events: none;
    background: linear-gradient(180deg, rgba(0, 0, 0, 0.28), transparent 32%);
    opacity: 0;
    transition: opacity var(--t-med) var(--ease);
  }
  .timeline-cell:hover::after,
  .timeline-cell:focus-within::after {
    opacity: 1;
  }
  .photo-tile:focus-visible {
    outline-offset: -3px;
  }
  .tile-badge,
  .star,
  .selection-tick {
    position: absolute;
    z-index: 1;
    color: #fff;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: rgba(14, 20, 17, 0.62);
    backdrop-filter: blur(8px);
  }
  .tile-badge {
    left: 7px;
    bottom: 7px;
    padding: 3px 8px;
    border-radius: var(--r-pill);
    gap: 4px;
    font-size: var(--fs-xs);
    font-weight: 600;
  }
  .star,
  .selection-tick {
    width: 30px;
    height: 30px;
    right: 7px;
    top: 7px;
    border: 0;
    border-radius: 50%;
    font-size: 18px;
    transition:
      opacity var(--t-fast) var(--ease),
      transform var(--t-fast) var(--ease);
  }
  .star:hover {
    transform: scale(1.1);
  }
  .star.starred {
    color: #ffd36b;
  }
  .star:not(.starred) {
    opacity: 0;
  }
  .timeline-cell:hover .star,
  .timeline-cell:focus-within .star {
    opacity: 1;
  }
  .selection-tick {
    pointer-events: none;
    border: 1.5px solid rgba(255, 255, 255, 0.92);
    width: 24px;
    height: 24px;
  }
  .selection-tick.yes {
    background: var(--accent);
  }
  .chosen {
    box-shadow: inset 0 0 0 3px var(--accent-line);
  }
  .chosen img {
    transform: scale(0.9);
    border-radius: var(--r-sm);
  }
  .stack-photos {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
    gap: 13px;
    max-height: 60vh;
    overflow: auto;
    margin-top: 12px;
  }
  .stack-photos > div {
    min-width: 0;
  }
  .stack-photos small {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .stack-preview {
    display: block;
    width: 100%;
    padding: 0;
    border: 0;
    background: none;
  }
  .stack-preview img {
    width: 100%;
    height: 100px;
    object-fit: cover;
    border-radius: 5px;
  }
  @media (hover: none) {
    .star:not(.starred) {
      opacity: 1;
    }
  }
</style>
