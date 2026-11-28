<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { call, countLabel, explain, media, type Album, type Photo } from './api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';

  export let photo: Photo;
  export let close: () => void;
  export let saved: (name: string) => void;
  let albums: Album[] = [];
  let loading = true,
    creating = false,
    busy = false,
    error = '',
    name = '';
  let nameInput: HTMLInputElement;

  async function load() {
    loading = true;
    error = '';
    try {
      albums = await call<Album[]>('albums');
      if (!albums.length) {
        loading = false;
        await beginCreate();
      }
    } catch (e) {
      error = explain(e);
    } finally {
      loading = false;
    }
  }
  async function beginCreate() {
    creating = true;
    error = '';
    await tick();
    nameInput?.focus();
  }
  async function add(album?: Album) {
    if (busy || (!album && !name.trim())) return;
    busy = true;
    error = '';
    try {
      if (album) await call('album_add', { id: album.id, photoIds: [photo.id] });
      else await call('create_album', { name: name.trim(), photoIds: [photo.id] });
      saved(album?.name ?? name.trim());
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
  onMount(load);
</script>

<Modal
  title="Add to album"
  close={() => {
    if (!busy) close();
  }}
>
  <div class="modal-body">
    <header class="modal-heading"
      ><h2>Add to album</h2><button
        class="circle-btn"
        aria-label="Close album picker"
        disabled={busy}
        on:click={close}><Icon name="close" size={17} /></button
      ></header
    >
    <div class="picked-photo"
      ><img src={media('thumb', photo.id)} alt="" /><strong>{photo.name}</strong></div
    >
    {#if loading}
      <p>Loading albums…</p>
    {:else if creating}
      <form on:submit|preventDefault={() => add()}>
        <label class="form-field"
          >New album name<input
            bind:this={nameInput}
            bind:value={name}
            maxlength="200"
            disabled={busy}
            required
          /></label
        >
        <div class="modal-actions"
          ><button
            class="soft-btn"
            type="button"
            disabled={busy}
            on:click={() => {
              if (albums.length) {
                creating = false;
                error = '';
              } else close();
            }}>{albums.length ? 'Back' : 'Cancel'}</button
          ><button class="primary-btn" disabled={busy || !name.trim()}>Create and add photo</button
          ></div
        >
      </form>
    {:else}
      <div class="picker-heading"
        ><strong>Choose an album</strong><button
          class="soft-btn"
          disabled={busy}
          on:click={beginCreate}><Icon name="plus" size={14} />New album</button
        ></div
      >
      <div class="album-options">
        {#each albums as album (album.id)}
          <button
            data-add-to-album={album.id}
            aria-label={'Add to ' + album.name}
            disabled={busy}
            on:click={() => add(album)}
          >
            <span class="option-art"
              >{#if album.coverId}<img
                  src={media('thumb', album.coverId)}
                  loading="lazy"
                  alt=""
                />{:else}<Icon name="albums" />{/if}</span
            >
            <span
              ><strong>{album.name}</strong><small>{countLabel(album.count, 'photo')}</small></span
            ><Icon name="plus" size={15} />
          </button>
        {/each}
      </div>
    {/if}
    {#if error}<p class="form-error" role="alert">{error}</p
      >{#if !creating && !albums.length}<button class="soft-btn" on:click={load}>Try again</button
        >{/if}{/if}
  </div>
</Modal>

<style>
  .picked-photo,
  .picker-heading,
  .album-options button {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .picked-photo {
    margin: 4px 0 20px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--line);
    overflow-wrap: anywhere;
  }
  .picked-photo img,
  .option-art {
    width: 42px;
    height: 42px;
    border-radius: 5px;
    flex: none;
    object-fit: cover;
  }
  .picker-heading {
    justify-content: space-between;
    margin-bottom: 8px;
  }
  .album-options {
    display: grid;
    max-height: 43vh;
    overflow: auto;
  }
  .album-options button {
    width: 100%;
    text-align: left;
    border: 0;
    border-bottom: 1px solid var(--line);
    background: transparent;
    padding: 9px 4px;
    color: inherit;
  }
  .album-options button:hover {
    background: var(--tint);
  }
  .album-options button > span:nth-child(2) {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .album-options small {
    display: block;
    color: var(--muted);
  }
  .option-art {
    display: grid;
    place-items: center;
    background: var(--media);
    color: var(--accent-ink);
    overflow: hidden;
  }
  .option-art img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
</style>
