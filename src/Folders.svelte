<script lang="ts">
  import { onDestroy } from 'svelte';
  import {
    call,
    media,
    fileName,
    countLabel,
    type Folder,
    type Photo,
    type Page,
    type Root,
    type Inspect,
    type Warn,
  } from './api';
  import Icon from './Icon.svelte';
  import Gallery from './Gallery.svelte';
  export let revision: number;
  export let roots: Root[];
  export let inspect: Inspect;
  export let warn: Warn;
  export let add: () => void;
  let folders: Folder[] = [],
    selection = '',
    query = '',
    covers: Record<string, number> = {},
    limit = 18,
    version = 0,
    groupsReady = false;
  $: filtered = folders.filter((f) => f.path.toLowerCase().includes(query.toLowerCase()));
  $: shown = filtered.slice(0, limit);
  $: fillCovers(shown);
  const requests = new Set<string>();
  let alive = true;
  async function fillCovers(items: Folder[]) {
    for (const folder of items) {
      if (requests.has(folder.path)) continue;
      requests.add(folder.path);
      try {
        const found = await call<Page<Photo>>('photos', { folder: folder.path, limit: 1 });
        if (alive && found.items.length) covers = { ...covers, [folder.path]: found.items[0].id };
      } catch {
        requests.delete(folder.path);
      }
    }
  }
  async function load(r: number) {
    const read = ++version;
    try {
      const result = await call<Folder[]>('folders');
      if (read === version) {
        folders = result;
        if (selection && !result.some((f) => f.path === selection)) selection = '';
        groupsReady = true;
      }
    } catch (e) {
      if (read === version) {
        warn(e);
        groupsReady = true;
      }
    }
  }
  $: load(revision);
  onDestroy(() => {
    alive = false;
    ++version;
  });
</script>

<header class="page-head"
  ><div><h1>Folders</h1><p>Browse the folders and original files on this PC.</p></div><button
    class="soft-btn"
    on:click={add}><Icon name="plus" size={16} />Add folder</button
  ></header
>
{#if selection}
  <button class="back-link" on:click={() => (selection = '')}
    ><Icon name="back" size={15} />All folders</button
  >
  <section class="folder-detail"
    ><div class="section-title"
      ><div><h2>{fileName(selection)}</h2><code>{selection}</code></div><small
        >{countLabel(folders.find((f) => f.path === selection)?.count || 0, 'photo')}</small
      ></div
    >
    <Gallery
      folder={selection}
      dates={false}
      filenames={true}
      {revision}
      {inspect}
      {warn}
    /></section
  >
{:else if folders.length}
  <div class="folder-controls"
    ><h2>{countLabel(folders.length, 'folder')}</h2><label class="inline-find"
      ><Icon name="search" size={16} /><input
        placeholder="Filter by folder path"
        aria-label="Filter folders"
        bind:value={query}
      /></label
    ></div
  >
  <div class="folder-grid">
    {#each shown as folder (folder.path)}
      <button class="folder-card" on:click={() => (selection = folder.path)}>
        <span class="folder-cover"
          >{#if covers[folder.path]}<img
              src={media('thumb', covers[folder.path])}
              alt=""
              loading="lazy"
            />{:else}<Icon name="folders" size={32} />{/if}</span
        >
        <span class="folder-info"
          ><Icon name="folders" /><strong>{fileName(folder.path)}</strong><Icon
            name="next"
            size={15}
          /></span
        ><span class="folder-path" title={folder.path}>{folder.path}</span><span
          class="folder-count">{countLabel(folder.count, 'photo')}</span
        >
      </button>
    {/each}
  </div>
  {#if !filtered.length}<p class="loading">No folders match this path.</p>{/if}
  {#if filtered.length > limit}<div class="more"
      ><button class="soft-btn" on:click={() => (limit += 18)}>Show more folders</button></div
    >{/if}
{:else if groupsReady}
  <div class="empty-small"
    ><span class="empty-icon"><Icon name="folders" size={25} /></span><h2>No photo folders yet</h2
    ><p>Import a folder to see its photos here.</p></div
  >
{/if}
{#if roots.length && !selection}<details class="source-list"
    ><summary>Library sources · {roots.length}</summary>{#each roots as root}<div
        ><span>{root.mode === 'copy' ? 'Organised copy' : 'Indexed folder'}</span><code
          >{root.path}</code
        >{#if root.mode === 'copy'}<code>→ {root.destination}</code>{/if}</div
      >{/each}</details
  >{/if}
