<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import { call, explain } from './api';
  import FolderField from './FolderField.svelte';
  export let albumId = 0;
  export let restored: () => void = () => {};
  type Operation = 'backup' | 'restore' | 'export';
  type Receipt = {
    state: string;
    operation?: Operation;
    path?: string;
    count?: number;
    message?: string;
    restart?: boolean;
  };
  let operation: Operation = albumId ? 'export' : 'backup',
    folder = '',
    source = '',
    include = false,
    portable = false,
    format = 'folder';
  let info: { photos: number; originals: boolean } | undefined,
    checked = '',
    confirm = false,
    busy = false,
    alive = true,
    applying = false;
  let status: Receipt = { state: 'idle' },
    error = '',
    timer: ReturnType<typeof setTimeout>;
  $: if (source !== checked) {
    info = undefined;
    confirm = false;
  }
  async function watch() {
    clearTimeout(timer);
    try {
      const next = await call<Receipt>('storage_status');
      if (!alive) return;
      busy = next.state === 'running';
      status = next;
      if (busy) timer = setTimeout(watch, 500);
    } catch (e) {
      if (alive) {
        busy = false;
        error = explain(e);
      }
    }
  }
  onMount(() => {
    void watch();
  });
  onDestroy(() => {
    alive = false;
    clearTimeout(timer);
  });
  async function inspect() {
    const candidate = source;
    try {
      error = '';
      const result = await call<typeof info>('backup_info', { backup: candidate });
      if (candidate === source) {
        checked = candidate;
        info = result;
        confirm = false;
      }
    } catch (e) {
      error = explain(e);
      info = undefined;
    }
  }
  function select(op: Operation) {
    operation = op;
    folder = '';
    error = '';
    confirm = false;
    status = { state: 'idle' };
  }
  async function start() {
    if (busy || applying) return;
    busy = true;
    error = '';
    try {
      const method = {
        backup: 'library_backup',
        restore: 'library_restore',
        export: 'album_export',
      }[operation];
      await call(method, {
        id: albumId,
        destination: operation === 'restore' && !portable ? '' : folder,
        backup: source,
        originals: include,
        format,
      });
      await watch();
    } catch (e) {
      error = explain(e);
      busy = false;
    }
  }
  async function apply() {
    applying = true;
    error = '';
    try {
      await call('apply_restore');
      status = { state: 'done', message: 'Library restored.' };
      restored();
    } catch (e) {
      error = explain(e);
    } finally {
      applying = false;
    }
  }
  async function cancelRestore() {
    applying = true;
    error = '';
    try {
      const result = await call<{ leftover?: string }>('cancel_prepared_restore');
      status = {
        state: 'done',
        message: result.leftover
          ? 'Restore cancelled. Temporary copies remain at ' + result.leftover
          : 'Restore cancelled.',
      };
    } catch (e) {
      error = explain(e);
    } finally {
      applying = false;
    }
  }
</script>

{#if !albumId}<div class="transfer-tabs"
    ><button
      class="soft-btn"
      aria-pressed={operation === 'backup'}
      disabled={busy || applying}
      on:click={() => select('backup')}>Back up</button
    ><button
      class="soft-btn"
      aria-pressed={operation === 'restore'}
      disabled={busy || applying}
      on:click={() => select('restore')}>Restore</button
    ></div
  >{/if}
<div class="transfer-form">
  {#if operation === 'backup'}
    <FolderField label="Backup destination" bind:value={folder} disabled={busy} />
    <label
      ><input type="checkbox" bind:checked={include} disabled={busy} /> Include original photos and videos</label
    >
    <small
      >Every backup includes names, albums, review decisions and thumbnails. Include originals for a
      portable copy.</small
    >
  {:else if operation === 'restore'}
    <FolderField label="Stillroom backup folder" bind:value={source} disabled={busy || applying} />
    <button class="soft-btn" disabled={!source || busy || applying} on:click={inspect}
      >Inspect backup</button
    >
    {#if info}
      <small
        >{info.photos.toLocaleString('en-GB')} media files in the catalogue · {info.originals
          ? 'Originals included'
          : 'Uses your existing original file paths'}</small
      >
      {#if info.originals}<label
          ><input type="checkbox" bind:checked={portable} disabled={busy} /> Restore originals to a new
          folder</label
        >
        {#if portable}<FolderField
            label="Folder for restored originals"
            bind:value={folder}
            disabled={busy}
          />{/if}
      {/if}
      <label
        ><input type="checkbox" bind:checked={confirm} disabled={busy} /> Replace my current catalogue
        with this backup</label
      >
      <small
        >Stillroom keeps a copy of your previous catalogue. Your existing originals stay on disk.</small
      >
    {/if}
  {:else}
    <FolderField label="Export destination" bind:value={folder} disabled={busy} />
    <label class="form-field"
      >Format<select bind:value={format} disabled={busy}
        ><option value="folder">Ordinary folder</option><option value="zip">ZIP archive</option
        ></select
      ></label
    >
  {/if}
  {#if status.state === 'running'}<small role="status">{status.message}</small>
  {:else if status.restart}<div class="storage-result"
      >Backup verified and ready to open. <div class="button-row"
        ><button class="primary-btn" on:click={apply} disabled={applying}
          >Open restored library</button
        ><button class="soft-btn" on:click={cancelRestore} disabled={applying}
          >Cancel restore</button
        ></div
      ></div
    >
  {:else if status.state === 'done' && (status.operation === operation || !status.operation)}<div
      class="storage-result"
      role="status">{status.path ? 'Saved to ' + status.path : status.message}</div
    >
  {:else if status.state === 'error' && status.operation === operation}<p
      class="form-error"
      role="alert">{status.message}</p
    >{/if}
  {#if error}<p class="form-error" role="alert">{error}</p>{/if}
  {#if !status.restart}<div
      ><button
        class="primary-btn"
        on:click={start}
        disabled={busy ||
          applying ||
          (operation === 'restore' ? !info || !confirm || (portable && !folder) : !folder)}
        >{operation === 'backup'
          ? 'Create verified backup'
          : operation === 'restore'
            ? 'Prepare restore'
            : 'Export files'}</button
      ></div
    >{/if}
</div>
