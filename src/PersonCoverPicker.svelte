<script lang="ts">
  import { call, countLabel, dayLabel, explain, media, type Face, type Person } from './api';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';

  export let person: Person;
  export let faces: Face[];
  export let loading: boolean;
  export let readError: string;
  export let retry: () => void;
  export let close: () => void;
  export let saved: () => void;

  const perPage = 24;
  let choice: number | null = person.coverFaceId,
    query = '',
    page = 0,
    busy = false,
    error = '';
  let scroll: HTMLDivElement;
  $: term = query.trim().toLocaleLowerCase();
  $: filtered = term
    ? faces.filter(
        (face) => face.name.toLocaleLowerCase().includes(term) || face.captured.startsWith(term),
      )
    : faces;
  $: photoCount = new Set(filtered.map((face) => face.photoId)).size;
  function cropLabels(items: Face[]) {
    const byPhoto = new Map<number, number[]>();
    for (const face of items) {
      const group = byPhoto.get(face.photoId);
      if (group) group.push(face.id);
      else byPhoto.set(face.photoId, [face.id]);
    }
    const labels = new Map<number, string>();
    for (const ids of byPhoto.values()) {
      if (ids.length > 1)
        ids.forEach((id, i) => labels.set(id, 'Face ' + (i + 1) + ' of ' + ids.length));
    }
    return labels;
  }
  $: cropNames = cropLabels(faces);
  $: pages = Math.max(1, Math.ceil(filtered.length / perPage));
  $: currentPage = Math.min(page, pages - 1);
  $: shown = filtered.slice(currentPage * perPage, (currentPage + 1) * perPage);
  function move(next: number) {
    page = next;
    scroll?.scrollTo(0, 0);
  }
  function dismiss() {
    if (!busy) close();
  }
  async function save() {
    if (busy || choice === person.coverFaceId) return;
    busy = true;
    error = '';
    try {
      await call('set_person_cover', { id: person.id, faceId: choice });
      saved();
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
</script>

<Modal title="Choose cover photo" close={dismiss} wide>
  <div class="album-picker cover-picker">
    <div class="album-picker-head">
      <header class="modal-heading"
        ><div><h2>Choose cover photo</h2><p>{person.name}</p></div><button
          class="circle-btn"
          aria-label="Close cover picker"
          disabled={busy}
          on:click={dismiss}><Icon name="close" size={17} /></button
        ></header
      >
      <div class="cover-tools">
        <button
          class="soft-btn automatic"
          data-cover-automatic
          aria-pressed={choice === null}
          disabled={busy}
          on:click={() => (choice = null)}
          ><Icon name={choice === null ? 'check' : 'refresh'} size={15} />Choose automatically</button
        >
        <label class="inline-find"
          ><Icon name="search" size={15} /><input
            type="search"
            aria-label="Find a cover by filename or year"
            placeholder="Find by filename or year"
            bind:value={query}
            on:input={() => move(0)}
          /></label
        >
      </div>
    </div>
    <div class="album-picker-scroll" bind:this={scroll}>
      {#if readError}<p class="form-error" role="alert"
          >{readError} <button class="text-btn" on:click={retry}>Try again</button></p
        >
      {:else if loading && !faces.length}<p class="loading" role="status">Loading photos…</p>
      {:else if !shown.length}<p class="loading"
          >{term ? 'No photos match your search.' : 'No photos available for this person.'}</p
        >
      {:else}
        <div class="cover-grid">
          {#each shown as face (face.id)}
            <button
              class="cover-option"
              data-cover-face={face.id}
              aria-pressed={choice === face.id}
              aria-label={'Choose ' +
                face.name +
                ', ' +
                dayLabel(face.captured) +
                (cropNames.has(face.id) ? ', ' + cropNames.get(face.id) : '')}
              disabled={busy}
              on:click={() => (choice = face.id)}
            >
              <span class="picture"
                ><img
                  src={media('thumb', face.photoId)}
                  alt=""
                  loading="lazy"
                  decoding="async"
                /><img
                  class="crop"
                  src={media('face', face.id)}
                  alt=""
                  loading="lazy"
                  decoding="async"
                />{#if choice === face.id}<span class="tick"><Icon name="check" size={16} /></span
                  >{/if}</span
              >
              <strong title={face.name}>{face.name}</strong><small
                >{dayLabel(face.captured)}{#if cropNames.has(face.id)}
                  · {cropNames.get(face.id)}{/if}</small
              >
            </button>
          {/each}
        </div>
      {/if}
    </div>
    <footer class="album-picker-footer">
      {#if error}<p class="form-error" role="alert">{error}</p>{/if}
      <div class="button-row">
        <span aria-live="polite"
          >{#if pages > 1}Page {currentPage + 1} of {pages}{:else if !loading}{countLabel(
              photoCount,
              'photo',
            )}{/if}</span
        >
        {#if pages > 1}
          <button
            class="circle-btn"
            disabled={currentPage === 0}
            aria-label="Previous cover photos"
            on:click={() => move(currentPage - 1)}><Icon name="prev" size={16} /></button
          >
          <button
            class="circle-btn"
            disabled={currentPage >= pages - 1}
            aria-label="Next cover photos"
            on:click={() => move(currentPage + 1)}><Icon name="next" size={16} /></button
          >
        {/if}
        <button class="soft-btn" disabled={busy} on:click={dismiss}>Cancel</button>
        <button
          class="primary-btn"
          data-save-cover
          disabled={busy || choice === person.coverFaceId}
          on:click={save}>{busy ? 'Saving…' : 'Save cover'}</button
        >
      </div>
    </footer>
  </div>
</Modal>

<style>
  .cover-picker {
    min-height: min(360px, 80vh);
  }
  .cover-tools {
    display: flex;
    gap: 10px;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
  }
  .automatic[aria-pressed='true'] {
    background: var(--tint);
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .cover-picker .album-picker-scroll {
    flex: 1;
  }
  .cover-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(155px, 100%), 1fr));
    gap: 14px;
  }
  .cover-option {
    min-width: 0;
    display: block;
    text-align: left;
    border: 0;
    padding: 0;
    background: transparent;
  }
  .picture {
    display: block;
    position: relative;
    overflow: hidden;
    border-radius: 6px;
    background: var(--panel);
    aspect-ratio: 1.45;
  }
  .picture > img:first-child {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .picture .crop {
    position: absolute;
    left: 7px;
    bottom: 7px;
    width: 44px;
    height: 44px;
    object-fit: cover;
    border-radius: 6px;
    border: 2px solid var(--paper);
    background: var(--panel);
  }
  .cover-option[aria-pressed='true'] .picture {
    outline: 3px solid var(--accent);
    outline-offset: 1px;
  }
  .tick {
    position: absolute;
    right: 7px;
    top: 7px;
    display: grid;
    place-items: center;
    width: 23px;
    height: 23px;
    border-radius: 50%;
    background: var(--accent);
    color: var(--paper);
  }
  .cover-option strong,
  .cover-option small {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .cover-option strong {
    font-size: var(--fs-body);
    margin-top: 6px;
  }
  @media (max-width: 570px) {
    .cover-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 11px;
    }
    .cover-tools .inline-find {
      width: 100%;
    }
  }
</style>
