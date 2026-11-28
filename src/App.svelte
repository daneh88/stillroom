<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { listen, type UnlistenFn } from '@tauri-apps/api/event';
  import Tags from './Tags.svelte';
  import Settings from './Settings.svelte';
  let showSettings = false,
    textRevision = 0;
  import Timeline from './Timeline.svelte';
  import Albums from './Albums.svelte';
  import {
    call,
    explain,
    num,
    countLabel,
    type View,
    type Focus,
    type PhotoRef,
    type Library,
    type Root,
    type SuggestionSummary,
  } from './api';
  import Icon from './Icon.svelte';
  import Gallery from './Gallery.svelte';
  import Import from './Import.svelte';
  import People from './People.svelte';
  import Folders from './Folders.svelte';
  import Duplicates from './Duplicates.svelte';
  import Lightbox from './Lightbox.svelte';
  import Modal from './Modal.svelte';
  import Places from './Places.svelte';
  import Memories from './Memories.svelte';
  const views: View[] = [
    'timeline',
    'memories',
    'albums',
    'people',
    'places',
    'tags',
    'folders',
    'duplicates',
  ];
  const title = (v: string) => v.charAt(0).toUpperCase() + v.slice(1);
  let view: View = 'timeline',
    library: Library | undefined,
    error = '',
    query = '',
    selectedTag = '',
    order: 'newest' | 'oldest' = 'newest',
    showImport = false,
    showLibrary = false,
    search: HTMLInputElement,
    preview = 0,
    items: PhotoRef[] = [],
    starting = true,
    jobBusy = false,
    refreshing = false,
    alive = true;
  const dataDomains = [
    'photos',
    'people',
    'tags',
    'folders',
    'duplicates',
    'albums',
    'timeline',
    'places',
    'memories',
  ] as const;
  type Domain = (typeof dataDomains)[number];
  let revisions: Record<Domain, number> = {
    photos: 0,
    people: 0,
    tags: 0,
    folders: 0,
    duplicates: 0,
    albums: 0,
    timeline: 0,
    places: 0,
    memories: 0,
  };
  let mapFocus: Focus | undefined;
  const dirty = new Set<string>();
  let eventTimer: ReturnType<typeof setTimeout> | undefined;
  let suggestions: SuggestionSummary = { totalNew: 0, totalPending: 0, people: [] };
  let summaryDirty = true,
    summaryLoaded = false;
  let removing: Root | undefined,
    sourceError = '',
    sourceBusy = false;
  $: job = library?.job;
  $: running = job?.state === 'running';
  $: paused = job?.state === 'paused';
  $: sourceCount = library?.roots.length || 0;
  function warn(e: unknown) {
    error = explain(e);
  }
  function requestChange(domains: readonly string[]) {
    if (!alive) return;
    domains.forEach((d) => dirty.add(d));
    dirty.add('status');
    if (!refreshing && eventTimer === undefined) eventTimer = setTimeout(flushChanges, 50);
  }
  async function flushChanges() {
    eventTimer = undefined;
    if (refreshing || !alive) return;
    const batch = new Set(dirty);
    dirty.clear();
    refreshing = true;
    try {
      const next = await call<Library>('status');
      if (!alive) return;
      library = next;
      starting = false;
      for (const key of dataDomains) if (batch.has(key)) revisions[key]++;
      if (batch.has('person_covers')) revisions.people++;
      if (batch.has('text_index')) {
        textRevision++;
        if (query) revisions.photos++;
      }
      if (batch.has('people') || batch.has('photos') || batch.has('match_notice'))
        summaryDirty = true;
      // Face analysis emits progress for each chunk. Count once it settles.
      if (
        summaryDirty &&
        (!summaryLoaded || next.job.state !== 'running' || batch.has('match_notice'))
      ) {
        summaryDirty = false;
        await tick();
        if (!alive) return;
        const nextSummary = await call<SuggestionSummary>('match_suggestion_summary');
        if (alive) {
          suggestions = nextSummary;
          summaryLoaded = true;
        }
      }
    } catch (e) {
      if (alive) warn(e);
    } finally {
      refreshing = false;
      if (alive) {
        starting = false;
        if (dirty.size) requestChange([]);
      }
    }
  }
  function status(force = false) {
    requestChange(force ? dataDomains : []);
  }
  function openImport() {
    showLibrary = false;
    showImport = true;
  }
  function imported() {
    showImport = false;
    query = '';
    if (view !== 'albums') go('timeline');
  }
  function inspect(id: number, photos: PhotoRef[] = []) {
    preview = id;
    items = photos;
  }
  function fromHash() {
    const v = location.hash.slice(1) as View;
    view = views.includes(v) ? v : 'timeline';
  }
  function go(v: View) {
    selectedTag = '';
    mapFocus = undefined;
    if (v !== view || query) {
      query = '';
      view = v;
      location.hash = v;
    }
    window.scrollTo(0, 0);
  }
  function browseTag(tag: string) {
    preview = 0;
    go('tags');
    selectedTag = tag;
  }
  function showOnMap(focus: Focus) {
    preview = 0;
    go('places');
    mapFocus = focus;
  }
  function searchTyping() {
    if (query && view !== 'timeline') {
      view = 'timeline';
      location.hash = 'timeline';
    }
  }
  async function jobAction(method: string) {
    if (jobBusy) return;
    jobBusy = true;
    try {
      await call(method);
    } catch (e) {
      warn(e);
    } finally {
      jobBusy = false;
    }
  }
  function libraryPanel() {
    removing = undefined;
    sourceError = '';
    showLibrary = true;
  }
  async function removeSource() {
    if (sourceBusy || !removing) return;
    sourceBusy = true;
    sourceError = '';
    try {
      await call('remove_root', { id: removing.id });
      removing = undefined;
    } catch (e) {
      sourceError = explain(e);
    } finally {
      sourceBusy = false;
    }
  }
  function shortcut(e: KeyboardEvent) {
    if (document.querySelector('dialog[open]')) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      search.focus();
      search.select();
    } else if (e.key === 'Escape' && query) {
      query = '';
      search.blur();
    }
  }
  onMount(() => {
    fromHash();
    let unlisten: UnlistenFn | undefined;
    listen<{ revision: number; domains: string[] }>('library-changed', (e) =>
      requestChange(e.payload?.domains || dataDomains),
    )
      .then((stop) => {
        if (alive) unlisten = stop;
        else stop();
      })
      .catch((e) => {
        if (alive) warn(e);
      })
      .finally(() => {
        if (alive) status();
      });
    return () => {
      alive = false;
      clearTimeout(eventTimer);
      unlisten?.();
    };
  });
</script>

<svelte:window on:keydown={shortcut} on:hashchange={fromHash} />
<svelte:head><title>{title(view)} · Stillroom</title></svelte:head>
<div class="app-shell">
  <aside class="sidebar"
    ><button class="wordmark" aria-label="Stillroom home" on:click={() => go('timeline')}
      ><img class="mark-light" src="/brand/symbol-light.svg" alt="" /><img
        class="mark-dark"
        src="/brand/symbol-dark.svg"
        alt=""
      /><span>Stillroom</span></button
    >
    <div class="nav-label">Library</div><nav aria-label="Library"
      >{#each views as v}{#if v === 'duplicates'}<hr />{/if}<button
          data-nav={v}
          class:current={view === v}
          aria-current={view === v ? 'page' : undefined}
          aria-label={v === 'people' && suggestions.totalNew
            ? 'People, ' + countLabel(suggestions.totalNew, 'new suggestion')
            : title(v)}
          title={v === 'people' && suggestions.totalNew
            ? countLabel(suggestions.totalNew, 'new suggestion')
            : title(v)}
          on:click={() => go(v)}
          ><Icon name={v} /><span>{title(v)}</span
          >{#if v === 'people' && suggestions.totalNew}<small class="match-badge" data-match-badge
              >{num(suggestions.totalNew)}</small
            >{/if}</button
        >{/each}</nav
    >
    <button class="library-button" on:click={libraryPanel} title="Library activity and sources"
      ><span class="disk-icon"><Icon name="drive" /></span><span
        ><strong>Local library</strong><small
          >{running
            ? 'Scanning library…'
            : paused
              ? 'Scan paused'
              : library
                ? countLabel(library.total, 'photo')
                : 'Connecting…'}</small
        ></span
      ></button
    ></aside
  >
  <div class="workspace"
    ><header class="utility"
      ><label class="search-box"
        ><Icon name="search" size={16} /><input
          bind:this={search}
          bind:value={query}
          on:input={(e) => {
            query = e.currentTarget.value;
            searchTyping();
          }}
          aria-label="Search your library"
          placeholder="Search your library"
          type="search"
        /><kbd>Ctrl K</kbd></label
      >
      <button
        class="circle-btn settings-launch"
        aria-label="Settings"
        title="Settings"
        on:click={() => (showSettings = true)}><Icon name="settings" /></button
      >
      <button class="primary-btn" data-import="open" on:click={openImport}
        ><Icon name="plus" size={15} />Import photos</button
      ></header
    >
    {#if error}<div class="error-bar" role="alert"
        ><Icon name="warning" size={17} /><span>{error}</span><button
          on:click={() => {
            error = '';
            status(true);
          }}>Retry</button
        ><button class="bare" aria-label="Dismiss error" on:click={() => (error = '')}
          ><Icon name="close" size={15} /></button
        ></div
      >{/if}
    {#if job && (running || paused || job.state === 'error' || job.errors > 0)}<div
        class="job-bar"
        aria-live="polite"
        ><span class="status-dot" class:paused></span><strong
          >{paused
            ? 'Scan paused'
            : job.state === 'error'
              ? 'Scan interrupted'
              : running
                ? job.phase
                : 'Scan complete'}</strong
        ><span>{job.total > 0 ? num(job.done) + ' / ' + num(job.total) : ''}</span
        >{#if job.errors > 0}<span>{countLabel(job.errors, 'issue')}</span>{/if}<button
          on:click={libraryPanel}>View activity <Icon name="next" size={13} /></button
        ></div
      >{/if}
    <main class="page" id="content" aria-label={title(view)}>
      {#if starting}<p class="loading">Opening your library…</p>
      {:else if !library}<div class="empty-small"
          ><span class="empty-icon"><Icon name="drive" size={26} /></span><h1
            >Library unavailable</h1
          ><button class="soft-btn" on:click={() => status(true)}>Try again</button></div
        >
      {:else if view === 'timeline'}
        <header class="page-head"
          ><div
            ><h1>{query ? 'Search results' : 'Timeline'}</h1><p
              >{#if query}Photos matching “{query}”{:else}<Icon
                  name="calendar"
                  size={16}
                />{countLabel(library.total, 'photo')}{/if}</p
            ></div
          >{#if library.total > 0}<button
              class="soft-btn"
              on:click={() => (order = order === 'newest' ? 'oldest' : 'newest')}
              ><Icon name="sort" size={15} />{order === 'newest'
                ? 'Newest first'
                : 'Oldest first'}</button
            >{/if}</header
        >
        {#if !library.total && !sourceCount && !query}
          <section class="welcome"
            ><div class="welcome-copy"
              ><h2>Bring your photos<br />into Stillroom.</h2><p
                >Choose a folder on your PC to start your timeline. Keep your files where they are,
                or organise copies by date.</p
              ><button class="primary-btn" on:click={openImport}
                ><Icon name="folders" size={16} />Choose a folder</button
              ></div
            >
            <div class="prints" aria-hidden="true"
              ><div class="print back"><img src="/welcome/fern.webp" alt="" /></div><div
                class="print middle"><img src="/welcome/sailing.webp" alt="" /></div
              ><div class="print front"><img src="/welcome/coast.webp" alt="" /></div></div
            ></section
          >
        {:else}<Timeline
            {query}
            {order}
            revision={revisions.photos +
              revisions.tags +
              revisions.people +
              revisions.timeline +
              revisions.memories +
              revisions.places}
            {inspect}
            {warn}
            emptyTitle={query
              ? 'No matching photos'
              : running
                ? 'Indexing your photos'
                : 'No photos found'}
            emptyText={query
              ? 'Try a filename, folder path, tag or person’s name.'
              : running
                ? 'Photos appear as the scan progresses.'
                : 'Add a folder containing supported images, or rescan your sources.'}
          />{/if}
      {:else if view === 'albums'}<Albums
          revision={revisions.albums + revisions.people + revisions.photos + revisions.tags}
          peopleRevision={revisions.people}
          {inspect}
          {warn}
        />
      {:else if view === 'people'}<People
          revision={revisions.people + revisions.photos}
          {suggestions}
          {inspect}
          {warn}
        />
      {:else if view === 'memories'}<Memories
          revision={revisions.memories +
            revisions.photos +
            revisions.people +
            revisions.timeline +
            revisions.places}
          {inspect}
          {warn}
        />
      {:else if view === 'places'}{#key mapFocus}<Places
            revision={revisions.places + revisions.photos + revisions.timeline}
            focus={mapFocus}
            {inspect}
            {warn}
          />{/key}
      {:else if view === 'tags'}<Tags
          bind:selected={selectedTag}
          revision={revisions.tags + revisions.photos}
          {inspect}
          {warn}
        />
      {:else if view === 'folders'}<Folders
          revision={revisions.folders + revisions.photos}
          roots={library.roots}
          {inspect}
          {warn}
          add={openImport}
        />
      {:else}<Duplicates
          revision={revisions.duplicates}
          exact={library.exact}
          similar={library.similar}
          {warn}
        />{/if}
    </main></div
  >
</div>
{#if showImport}<Import close={() => (showImport = false)} complete={imported} />{/if}
{#if showSettings}<Settings
    revision={textRevision}
    close={() => (showSettings = false)}
    restored={() => {
      showSettings = false;
      go('timeline');
      status(true);
    }}
  />{/if}
{#if preview}<Lightbox
    id={preview}
    {items}
    revision={revisions.photos + revisions.tags + revisions.people + revisions.places}
    {browseTag}
    {showOnMap}
    close={() => (preview = 0)}
  />{/if}
{#if showLibrary}
  <Modal title="Library activity" close={() => (showLibrary = false)}
    ><div class="modal-body"
      ><header class="modal-heading"
        ><h2>Library activity</h2><button
          class="circle-btn"
          aria-label="Close"
          on:click={() => (showLibrary = false)}><Icon name="close" size={17} /></button
        ></header
      >
      {#if library && job}<div class="activity-state"
          ><span class="disk-icon"><Icon name="drive" /></span><div
            ><strong
              >{paused
                ? 'Scan paused'
                : running
                  ? job.phase
                  : job.state === 'error'
                    ? 'Scan interrupted'
                    : 'Library ready'}</strong
            ><small>{countLabel(library.total, 'photo')} in your catalogue</small></div
          ></div
        >
        {#if running || paused}<progress
            value={job.total ? job.done : undefined}
            max={job.total || 1}
          ></progress><small>{num(job.done)} / {num(job.total)}</small>{/if}
        {#if job.message}<p class="job-message">{job.message}</p>{/if}{#if job.errors > 0}<p
            class="form-error">{countLabel(job.errors, 'issue')} reported during this scan.</p
          >{/if}
        <div class="section-label">Sources <span>{sourceCount}</span></div><div class="sources"
          >{#each library.roots as root}<div
              ><Icon name="folders" size={16} /><span
                ><code>{root.path}</code><small
                  >{root.mode === 'copy'
                    ? 'Copies organised in ' + root.destination
                    : 'Indexed in place'}</small
                >{#if root.lastError}<small class="source-error">{root.lastError}</small>{/if}</span
              ><button
                class="remove-link text-btn"
                on:click={() => {
                  removing = root;
                  sourceError = '';
                }}>Remove</button
              ></div
            >{:else}<p>No folders added yet.</p>{/each}</div
        >
        {#if removing}<div class="remove-confirm"
            ><strong>Remove this source from Stillroom?</strong><code>{removing.path}</code><p
              >Its photos stay on disk. Files available only through this source will disappear from
              the library.</p
            >{#if sourceError}<p class="form-error" role="alert">{sourceError}</p>{/if}<div
              class="button-row"
              ><button
                class="soft-btn"
                disabled={sourceBusy}
                on:click={() => (removing = undefined)}>Cancel</button
              ><button class="danger-btn" disabled={sourceBusy} on:click={removeSource}
                >Remove source</button
              ></div
            ></div
          >{/if}
        <div class="modal-actions"
          >{#if paused}<button
              class="soft-btn"
              disabled={jobBusy}
              on:click={() => jobAction('resume')}><Icon name="play" size={14} />Resume scan</button
            >{:else if running}<button
              class="soft-btn"
              disabled={jobBusy}
              on:click={() => jobAction('pause')}><Icon name="pause" size={14} />Pause scan</button
            >{:else if sourceCount}<button
              class="soft-btn"
              disabled={jobBusy}
              on:click={() => jobAction('rescan')}
              ><Icon name="refresh" size={14} />Rescan folders</button
            >{/if}<button class="primary-btn" on:click={openImport}>Add folder</button></div
        >
      {:else}<p>Connecting to your catalogue…</p>{/if}</div
    ></Modal
  >
{/if}

<style>
  nav button {
    position: relative;
  }
  .match-badge {
    margin-left: auto;
    border-radius: 20px;
    background: var(--accent);
    color: var(--on-accent);
    padding: 2px 7px;
    font-size: var(--fs-xs);
    font-weight: 650;
    line-height: 1.4;
  }
  @media (max-width: 800px) {
    .match-badge {
      position: absolute;
      right: 6px;
      top: 5px;
      width: 8px;
      height: 8px;
      padding: 0;
      overflow: hidden;
      font-size: 0;
    }
  }
</style>
