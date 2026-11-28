<script lang="ts">
  import { call, explain, num, type Album, type Inspect } from './api';
  import Gallery from './Gallery.svelte';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';

  export let album: Album;
  export let remove = false;
  export let revision: number;
  export let inspect: Inspect;
  export let close: () => void;
  export let saved: () => void;
  let query = '',
    picked: number[] = [],
    error = '',
    busy = false;
  function togglePhoto(id: number) {
    if (!busy)
      picked = picked.includes(id) ? picked.filter((photo) => photo !== id) : [...picked, id];
  }
  function dismiss() {
    if (!busy) close();
  }
  async function submit() {
    if (!picked.length || busy) return;
    busy = true;
    error = '';
    try {
      await call(remove ? 'album_remove' : 'album_add', { id: album.id, photoIds: picked });
      saved();
    } catch (reason) {
      error = explain(reason);
    } finally {
      busy = false;
    }
  }
</script>

<Modal title={remove ? 'Remove photos' : 'Add photos'} close={dismiss} wide>
  <div class="album-picker">
    <div class="album-picker-head">
      <header class="modal-heading"
        ><div><h2>{remove ? 'Remove photos' : 'Add photos'}</h2><p>{album.name}</p></div><button
          class="circle-btn"
          aria-label="Close"
          disabled={busy}
          on:click={dismiss}><Icon name="close" size={17} /></button
        ></header
      >
      {#if remove}<p class="album-picker-help"
          >Selected photos stay in your library. People rules will skip them in this album until you
          add them again.</p
        >{/if}
      {#if !remove && album.personIds.length}<p class="album-picker-help"
          >Photos you add here stay in this album when you change its people.</p
        >{/if}
      <label class="inline-find album-search"
        ><Icon name="search" size={16} /><input
          type="search"
          aria-label="Search photos"
          placeholder="Search photos"
          bind:value={query}
        /></label
      >
    </div>
    <div class="album-picker-scroll">
      <Gallery
        {query}
        album={remove ? album.id : 0}
        {revision}
        dates={false}
        filenames
        {picked}
        {togglePhoto}
        {inspect}
        warn={(reason) => (error = explain(reason))}
        emptyTitle={query ? 'No matching photos' : remove ? 'This album is empty' : 'No photos yet'}
        emptyText={query
          ? 'Try another filename, person or tag.'
          : remove
            ? ''
            : 'Import a photo folder to choose photos here.'}
      />
    </div>
    <footer class="album-picker-footer">
      {#if error}<p class="form-error" role="alert">{error}</p>{/if}
      <div class="button-row"
        ><span aria-live="polite">{num(picked.length)} selected</span><button
          class="soft-btn"
          on:click={dismiss}
          disabled={busy}>Cancel</button
        ><button class="primary-btn" disabled={busy || !picked.length} on:click={submit}
          >{busy ? 'Saving…' : remove ? 'Remove from album' : 'Add to album'}</button
        ></div
      >
    </footer>
  </div>
</Modal>
