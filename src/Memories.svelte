<script lang="ts">
  import MemoryStrip from './MemoryStrip.svelte';
  import MemoryViewer from './MemoryViewer.svelte';
  import Icon from './Icon.svelte';
  import { onDestroy } from 'svelte';
  import {
    call,
    throttle,
    today,
    type Inspect,
    type MemoriesResult,
    type MemoryCard,
    type Warn,
  } from './api';
  export let revision: number;
  export let inspect: Inspect;
  export let warn: Warn;
  let result: MemoriesResult | undefined,
    playing: MemoryCard | undefined,
    local = 0;
  async function load() {
    try {
      result = await call<MemoriesResult>('memories', { today: today() });
    } catch (e) {
      warn(e);
    }
  }
  // As on the Timeline: library changes refresh at most every 15 s, hiding refreshes at once.
  const loader = throttle(load, 15000);
  const request = (_: number, now = false) => loader.request(now);
  $: request(revision);
  $: request(local, true);
  onDestroy(loader.cancel);
  $: groups = result?.groups.filter((g) => g.cards.length) ?? [];
</script>

<header class="page-head"
  ><div
    ><h1>Memories</h1><p
      ><Icon name="memories" size={16} />Moments from your library, chosen on this PC</p
    ></div
  ></header
>
{#if !result}<p class="loading">Gathering memories…</p>
{:else if !groups.length}
  <div class="empty-small"
    ><span class="empty-icon"><Icon name="memories" size={24} /></span><h2>No memories yet</h2><p
      >Memories appear once your library spans more than a year, includes trips away from home, or
      names people photographed in different years.</p
    ></div
  >
{:else}
  {#each groups as group (group.title)}
    <section class="memory-group"
      ><h2 class="group-title">{group.title}</h2><MemoryStrip
        cards={group.cards}
        layout="grid"
        open={(c) => (playing = c)}
      /></section
    >
  {/each}
{/if}
{#if playing}<MemoryViewer
    memory={playing}
    {inspect}
    close={() => (playing = undefined)}
    hidden={() => local++}
  />{/if}

<style>
  .memory-group + .memory-group {
    margin-top: 36px;
  }
  .group-title {
    font: 620 var(--fs-lg) / 1.2 var(--sans);
    letter-spacing: -0.018em;
    margin-bottom: 14px;
  }
</style>
