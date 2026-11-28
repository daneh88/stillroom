<script lang="ts">
  import { onDestroy } from 'svelte';
  import { call, countLabel, type Tag, type Inspect, type Warn } from './api';
  import Gallery from './Gallery.svelte';
  import Icon from './Icon.svelte';
  export let selected = '';
  export let revision: number;
  export let inspect: Inspect;
  export let warn: Warn;
  let tags: Tag[] = [],
    query = '',
    loaded = false,
    serial = 0;
  async function refresh(r: number) {
    const request = ++serial;
    try {
      const result = await call<Tag[]>('tags');
      if (request === serial) tags = result;
    } catch (e) {
      if (request === serial) warn(e);
    } finally {
      if (request === serial) loaded = true;
    }
  }
  $: refresh(revision);
  $: filtered = tags.filter((t) => t.name.toLowerCase().includes(query.trim().toLowerCase()));
  onDestroy(() => ++serial);
</script>

{#if selected}
  <button class="back-link" on:click={() => (selected = '')}
    ><Icon name="back" size={16} />All tags</button
  >
  <header class="page-head"
    ><div
      ><h1>{selected}</h1><p
        >{tags.find((t) => t.name === selected)?.inferred
          ? 'Suggested from visual clues'
          : 'Automatically tagged photos'}</p
      ></div
    ></header
  >
  <Gallery tag={selected} {revision} {inspect} {warn} emptyTitle="No photos with this tag" />
{:else}
  <header class="page-head"
    ><div><h1>Tags</h1><p>Browse subjects recognised on this PC.</p></div></header
  >
  {#if !loaded}<p class="loading">Loading tags…</p>
  {:else if !tags.length}<div class="empty-small"
      ><span class="empty-icon"><Icon name="tags" size={27} /></span><h2>No automatic tags yet</h2
      ><p>Tags appear as Stillroom analyses the photos in your library.</p></div
    >
  {:else}<div class="folder-controls"
      ><h2>{countLabel(tags.length, 'tag')}</h2><label class="inline-find"
        ><Icon name="search" size={15} /><input
          aria-label="Filter tags"
          placeholder="Filter tags"
          bind:value={query}
        /></label
      ></div
    >
    <div class="tag-grid"
      >{#each filtered as tag (tag.name)}<button
          class="tag-card"
          on:click={() => (selected = tag.name)}
          ><span class="tag-symbol"><Icon name="tags" /></span><span
            ><strong>{tag.name}</strong><small
              >{countLabel(tag.count, 'photo')}{tag.inferred ? ' · Suggested' : ''}</small
            ></span
          ><Icon name="next" size={14} /></button
        >{/each}</div
    >
    {#if !filtered.length}<p class="loading">No tags match this search.</p>{/if}
  {/if}
{/if}
