<script lang="ts">
  import { onDestroy } from 'svelte';
  import {
    call,
    media,
    formatBytes,
    countLabel,
    type Pair,
    type Page,
    type Photo,
    type Warn,
  } from './api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import BulkCopies from './BulkCopies.svelte';
  export let revision: number;
  export let exact: number;
  export let similar: number;
  export let warn: Warn;
  let kind: 'exact' | 'similar' = 'exact',
    index = 0,
    keep = -1,
    total = 0,
    pair: Pair | undefined,
    pending = false,
    wait = false,
    confirm: { kept: Photo; other: Photo; key: string } | undefined,
    version = 0,
    message = '',
    feedback = '',
    lastPair = '',
    hasLoaded = false;
  let bulk = false;
  async function load(type: 'exact' | 'similar', offset: number, r: number) {
    const read = ++version;
    pending = true;
    try {
      const response = await call<Page<Pair>>('duplicates', { kind: type, offset, limit: 1 });
      if (read !== version) return;
      total = response.total;
      if (offset >= total && offset > 0) {
        keep = -1;
        confirm = undefined;
        pair = undefined;
        index = Math.max(0, total - 1);
        return;
      }
      const p = response.items[0];
      const key = p ? type + '-' + p.a.id + '-' + p.b.id : '';
      if (key !== lastPair) {
        keep = -1;
        lastPair = key;
        confirm = undefined;
      }
      pair = p;
      hasLoaded = true;
    } catch (e) {
      if (read === version) {
        pair = undefined;
        confirm = undefined;
        keep = -1;
        warn(e);
      }
    } finally {
      if (read === version) pending = false;
    }
  }
  $: load(kind, index, revision);
  function tab(k: 'exact' | 'similar') {
    if (wait || k === kind) return;
    kind = k;
    index = 0;
    feedback = '';
    pair = undefined;
    keep = -1;
    confirm = undefined;
  }
  function details(p: Photo) {
    return (
      p.width + ' × ' + p.height + '  ·  ' + formatBytes(p.bytes) + '  ·  ' + p.format.toUpperCase()
    );
  }
  function ask() {
    if (!pair || keep < 0 || wait || pending) return;
    message = '';
    confirm = {
      kept: keep === 0 ? pair.a : pair.b,
      other: keep === 0 ? pair.b : pair.a,
      key: lastPair,
    };
  }
  async function decide(action: 'keep_both' | 'recycle') {
    const p = pair,
      choice = confirm;
    if (!p || wait || pending || (action === 'recycle' && (!choice || choice.key !== lastPair)))
      return;
    wait = true;
    message = '';
    try {
      if (action === 'keep_both') await call('keep_both', { a: p.a.id, b: p.b.id });
      else if (choice) await call('recycle', { id: choice.other.id, keepId: choice.kept.id });
      confirm = undefined;
      feedback =
        action === 'keep_both'
          ? 'Both copies kept.'
          : choice!.other.name + ' was sent to the Recycle Bin.';
      keep = -1;
      if (pair === p) {
        pair = undefined;
        hasLoaded = false;
      }
    } catch (e) {
      message = String(e);
      if (!confirm) warn(e);
    } finally {
      wait = false;
    }
  }
  onDestroy(() => ++version);
</script>

<header class="page-head"
  ><div><h1>Duplicates</h1><p>Compare matching photos across your folders.</p></div
  >{#if kind === 'exact' && exact > 0}<button
      class="soft-btn"
      disabled={wait}
      on:click={() => (bulk = true)}
      ><Icon name="duplicates" size={15} />Review all exact copies</button
    >{/if}</header
>
<div class="tabs"
  ><button
    class:active={kind === 'exact'}
    aria-pressed={kind === 'exact'}
    on:click={() => tab('exact')}>Exact copies <span>{exact}</span></button
  ><button
    class:active={kind === 'similar'}
    aria-pressed={kind === 'similar'}
    on:click={() => tab('similar')}>Similar photos <span>{similar}</span></button
  ></div
>
{#if feedback}<div class="notice" role="status"
    ><Icon name="check" size={16} />{feedback}<button
      aria-label="Dismiss notice"
      on:click={() => (feedback = '')}><Icon name="close" size={14} /></button
    ></div
  >{/if}
{#if pair}
  <div class="section-title pair-heading"
    ><div
      ><h2>{kind === 'exact' ? 'Identical file contents' : 'Visually similar photos'}</h2><p
        >{kind === 'exact'
          ? 'Choose which file to keep.'
          : 'Compare both photos before choosing which to keep.'}</p
      ></div
    >
    <div class="pager"
      ><small>Pair {index + 1} of {total}</small><button
        class="square-btn"
        aria-label="Previous pair"
        disabled={wait || pending || index <= 0}
        on:click={() => {
          index--;
          feedback = '';
        }}><Icon name="prev" size={15} /></button
      ><button
        class="square-btn"
        aria-label="Next pair"
        disabled={wait || pending || index + 1 >= total}
        on:click={() => {
          index++;
          feedback = '';
        }}><Icon name="next" size={15} /></button
      ></div
    ></div
  >
  <div class="compare-grid"
    >{#each [pair.a, pair.b] as photo, i (photo.id)}
      <button
        class="compare-card"
        class:chosen={keep === i}
        aria-pressed={keep === i}
        aria-label={'Keep ' + photo.path}
        on:click={() => (keep = i)}
        disabled={wait}
      >
        <img src={media('thumb', photo.id)} alt={photo.name} />
        <span class="compare-info"
          ><span class="card-title"
            ><strong>{photo.name}</strong><span class="choice"
              ><i
                >{#if keep === i}<Icon name="check" size={11} />{/if}</i
              >{keep === i ? 'Keeping' : 'Keep this'}</span
            ></span
          ><code><Icon name="folders" size={15} />{photo.folder}</code><span class="dimensions"
            >{details(photo)}</span
          ></span
        >
      </button>{/each}</div
  >
  <div class="review-actions"
    ><small><Icon name="trash" size={15} />Removed files go to the Recycle Bin.</small><div
      class="button-row"
      ><button class="soft-btn" disabled={wait || pending} on:click={() => decide('keep_both')}
        >Keep both</button
      ><button class="primary-btn" disabled={wait || pending || keep < 0} on:click={ask}
        ><Icon name="trash" size={15} />Recycle other copy</button
      ></div
    ></div
  >
{:else if hasLoaded}<div class="empty-small"
    ><span class="empty-icon"><Icon name="check" size={25} /></span><h2
      >{kind === 'exact' ? 'No exact copies to review' : 'No similar photos to review'}</h2
    ><p
      >{kind === 'exact'
        ? 'Files with identical contents appear here after a scan.'
        : 'Resized or recompressed versions can appear here after a scan.'}</p
    ></div
  >
{:else}<p class="loading">Checking for matches…</p>{/if}
{#if confirm && pair}
  <Modal
    title="Recycle photo"
    close={() => {
      if (!wait) confirm = undefined;
    }}
  >
    <div class="modal-body"
      ><header class="modal-heading"
        ><h2>Recycle this copy?</h2><button
          class="circle-btn"
          aria-label="Close"
          disabled={wait}
          on:click={() => (confirm = undefined)}><Icon name="close" size={17} /></button
        ></header
      ><p>The selected file will move to the Windows Recycle Bin.</p><div class="file-decision"
        ><small>Recycle</small><code>{confirm.other.path}</code><small>Keep</small><code
          >{confirm.kept.path}</code
        ></div
      >
      {#if message}<p class="form-error" role="alert">{message}</p>{/if}
      <div class="modal-actions"
        ><button class="soft-btn" disabled={wait} on:click={() => (confirm = undefined)}
          >Cancel</button
        ><button class="danger-btn" disabled={wait || pending} on:click={() => decide('recycle')}
          >{wait ? 'Recycling…' : 'Move to Recycle Bin'}</button
        ></div
      ></div
    ></Modal
  >
{/if}
{#if bulk}<BulkCopies close={() => (bulk = false)} />{/if}
