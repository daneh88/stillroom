<script lang="ts">
  import { onDestroy } from 'svelte';
  import { call, explain, matchLabel, countLabel, media, type Inspect } from './api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  export let revision: number, inspect: Inspect, back: () => void;
  interface Batch {
    id: number;
    name: string;
    created: string;
    count: number;
    active: number;
  }
  interface Item {
    faceId: number;
    photoId: number;
    name: string;
    available: boolean;
    state: 'active' | 'changed' | 'undone';
  }
  let batches: Batch[] = [],
    items: Item[] = [],
    selected = 0,
    before: number | null = null,
    after = 0;
  let pages: (number | null)[] = [],
    facePages: number[] = [],
    more = false,
    moreFaces = false;
  let busy = false,
    error = '',
    message = '',
    loading = true,
    loadingFaces = false,
    version = 0,
    faceVersion = 0;
  let confirm: Batch | undefined;
  async function load(cursor: number | null, r: number) {
    const v = ++version;
    loading = true;
    try {
      const page = await call<{ items: Batch[]; more: boolean }>('recently_accepted', {
        before: cursor,
      });
      if (v === version) {
        batches = page.items;
        more = page.more;
      }
    } catch (e) {
      if (v === version) error = explain(e);
    } finally {
      if (v === version) loading = false;
    }
  }
  async function loadFaces(id: number, cursor: number, r: number) {
    const v = ++faceVersion;
    if (!id) {
      items = [];
      loadingFaces = false;
      return;
    }
    loadingFaces = true;
    try {
      const page = await call<{ items: Item[]; more: boolean }>('accepted_batch_items', {
        id,
        after: cursor,
      });
      if (v === faceVersion) {
        items = page.items;
        moreFaces = page.more;
      }
    } catch (e) {
      if (v === faceVersion) error = explain(e);
    } finally {
      if (v === faceVersion) loadingFaces = false;
    }
  }
  $: load(before, revision);
  $: loadFaces(selected, after, revision);
  function expand(id: number) {
    selected = selected === id ? 0 : id;
    after = 0;
    facePages = [];
    items = [];
  }
  async function undo(id: number, faceId?: number) {
    if (busy) return;
    busy = true;
    error = '';
    message = '';
    try {
      const result = await call<{ undone: number }>('undo_face_acceptance', { id, faceId });
      message = result.undone
        ? 'Undid ' + matchLabel(result.undone) + '.'
        : 'These matches have already changed.';
      await Promise.all([load(before, revision), loadFaces(selected, after, revision)]);
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
      confirm = undefined;
    }
  }
  function when(iso: string) {
    return new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short' }).format(
      new Date(iso),
    );
  }
  onDestroy(() => {
    version++;
    faceVersion++;
  });
</script>

<section class="history" data-accepted-history>
  <button class="back-link" on:click={back}><Icon name="back" size={15} />All people</button>
  <header class="page-head"
    ><div><h1>Recently accepted</h1><p>Review confirmed faces or undo an acceptance.</p></div
    ></header
  >
  {#if error}<p class="form-error" role="alert">{error}</p>{/if}
  {#if message}<p role="status">{message}</p>{/if}
  {#if loading && !batches.length}<p>Loading acceptances…</p>
  {:else if !batches.length}<div class="empty-small"
      ><h2>No recorded acceptances yet</h2><p>New confirmations will appear here.</p></div
    >{/if}
  {#each batches as batch (batch.id)}
    <article
      ><div class="receipt">
        <button
          class="receipt-title"
          aria-expanded={selected === batch.id}
          on:click={() => expand(batch.id)}
        >
          <strong>{batch.name}</strong><span>{matchLabel(batch.count)} · {when(batch.created)}</span
          >
        </button>
        {#if batch.active}<button
            class="soft-btn"
            disabled={busy}
            on:click={() => {
              error = '';
              confirm = batch;
            }}>Undo {batch.active === 1 ? 'match' : 'batch'}</button
          >
        {:else}<small>No remaining changes to undo</small>{/if}
      </div>
      {#if selected === batch.id}
        {#if loadingFaces && !items.length}<p>Loading faces…</p>{/if}
        <div class="history-items"
          >{#each items as item (item.faceId)}
            <div class="history-item"
              ><button
                class="photo"
                disabled={!item.available}
                on:click={() => inspect(item.photoId)}
              >
                {#if item.available}<img
                    src={media('thumb', item.photoId)}
                    alt=""
                    loading="lazy"
                  />{/if}<span>{item.name}</span></button
              >
              {#if item.state === 'active'}<button
                  class="text-btn"
                  disabled={busy}
                  on:click={() => undo(batch.id, item.faceId)}>Undo face</button
                >
              {:else}<small>{item.state === 'undone' ? 'Undone' : 'Changed since acceptance'}</small
                >{/if}
            </div>{/each}</div
        >
        {#if facePages.length || moreFaces}<div class="pages">
            <button
              class="soft-btn"
              disabled={!facePages.length || loadingFaces}
              on:click={() => {
                after = facePages.at(-1) ?? 0;
                facePages = facePages.slice(0, -1);
              }}>Previous faces</button
            >
            <button
              class="soft-btn"
              disabled={!moreFaces || loadingFaces}
              on:click={() => {
                facePages = [...facePages, after];
                after = items[items.length - 1].faceId;
              }}>Next faces</button
            >
          </div>{/if}
      {/if}</article
    >
  {/each}
  {#if pages.length || more}<div class="pages">
      <button
        class="soft-btn"
        disabled={!pages.length || loading}
        on:click={() => {
          before = pages.at(-1) ?? null;
          pages = pages.slice(0, -1);
          selected = 0;
        }}>Newer acceptances</button
      >
      <button
        class="soft-btn"
        disabled={!more || loading}
        on:click={() => {
          pages = [...pages, before];
          before = batches[batches.length - 1].id;
          selected = 0;
        }}>Older acceptances</button
      >
    </div>{/if}
</section>
{#if confirm}
  <Modal
    title="Undo accepted matches"
    close={() => {
      if (!busy) confirm = undefined;
    }}
  >
    <div class="modal-body"
      ><header class="modal-heading"><h2>Undo {matchLabel(confirm.active)}?</h2></header>
      <p
        >Return {countLabel(confirm.active, 'face')} from this acceptance for
        <strong>{confirm.name}</strong> to unnamed groups. Your later corrections are kept.</p
      >
      <div class="modal-actions"
        ><button class="soft-btn" disabled={busy} on:click={() => (confirm = undefined)}
          >Cancel</button
        >
        <button class="primary-btn" disabled={busy} on:click={() => confirm && undo(confirm.id)}
          >Undo {matchLabel(confirm.active)}</button
        ></div
      >
    </div>
  </Modal>
{/if}

<style>
  .history article {
    border-bottom: 1px solid var(--line);
    padding: 12px 0;
  }
  .receipt,
  .pages {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .receipt-title,
  .photo {
    background: transparent;
    color: var(--ink);
    border: 0;
    text-align: left;
    padding: 0;
  }
  .receipt-title strong,
  .receipt-title span {
    display: block;
  }
  .receipt-title strong {
    font-size: var(--fs-md);
  }
  .receipt-title span {
    color: var(--muted);
    margin-top: 3px;
  }
  .history-items {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(158px, 1fr));
    gap: 12px;
    padding: 16px 0;
  }
  .history-item {
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 8px;
    display: grid;
    gap: 6px;
    min-width: 0;
  }
  .photo {
    display: grid;
    gap: 4px;
    max-width: 100%;
  }
  .photo img {
    width: 100%;
    height: 80px;
    object-fit: contain;
    background: var(--soft);
  }
  .photo span {
    overflow-wrap: anywhere;
  }
  .history-item .text-btn {
    justify-self: start;
  }
  .pages {
    justify-content: flex-start;
    margin: 12px 0;
  }
</style>
