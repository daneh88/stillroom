<script lang="ts">
  import { onDestroy } from 'svelte';
  import PhotoAlbumPicker from './PhotoAlbumPicker.svelte';
  import MoviePreview from './MoviePreview.svelte';
  import PhotoPeople from './PhotoPeople.svelte';
  import {
    call,
    media,
    formatBytes,
    dayLabel,
    type Photo,
    type Focus,
    explain,
    revealPhoto,
  } from './api';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  export let id: number;
  export let items: Pick<Photo, 'id'>[] = [];
  export let close: () => void;
  export let revision: number;
  export let browseTag: (tag: string) => void;
  export let showOnMap: (focus: Focus) => void = () => {};
  let detail: Photo | undefined,
    error = '',
    version = 0,
    zoom = false;
  let albumPhoto: Photo | undefined,
    albumNotice = '';
  let editingPeople = false;
  $: currentIndex = items.findIndex((p) => p.id === id);
  async function show(photoId: number, r: number) {
    const read = ++version;
    error = '';
    if (detail?.id !== photoId) {
      zoom = false;
      detail = undefined;
      albumNotice = '';
    }
    try {
      const data = await call<Photo>('photo', { id: photoId });
      if (read === version) detail = data;
    } catch (e) {
      if (read === version) error = explain(e);
    }
  }
  function step(direction: number) {
    const i = currentIndex + direction;
    if (i >= 0 && i < items.length) id = items[i].id;
  }
  function keyboard(e: KeyboardEvent) {
    if (albumPhoto || editingPeople || e.target instanceof HTMLVideoElement) return;
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      step(-1);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      step(1);
    }
  }
  async function reveal() {
    try {
      await revealPhoto(id);
      error = '';
    } catch (e) {
      error = explain(e);
    }
  }
  $: show(id, revision);
  onDestroy(() => ++version);
</script>

<svelte:window on:keydown={keyboard} />
<Modal title="Photo preview" wide {close}>
  <div class="lightbox"
    ><div class="light-head"
      ><strong>{detail?.name || 'Photo preview'}</strong><div class="button-row"
        >{#if detail}<button
            class="soft-btn"
            on:click={() => {
              albumPhoto = detail;
              albumNotice = '';
            }}><Icon name="albums" size={16} />Add to album</button
          >{#if !detail.videoId}<button
              class="circle-btn"
              title={zoom ? 'Fit in window' : 'Zoom in'}
              aria-label={zoom ? 'Fit in window' : 'Zoom in'}
              on:click={() => (zoom = !zoom)}><Icon name="zoom" size={16} /></button
            >{/if}{/if}<button class="circle-btn" aria-label="Close preview" on:click={close}
          ><Icon name="close" size={17} /></button
        ></div
      ></div
    >
    {#if albumNotice}<p class="album-notice" role="status"
        ><Icon name="check" size={15} />{albumNotice}</p
      >{/if}
    <div class="light-image" class:zoom
      >{#if detail?.videoId}{#key detail.id}<MoviePreview
            {detail}
          />{/key}{:else if detail}{#key detail.id}<img
            class="light-photo"
            src={media('preview', detail.id)}
            alt={detail.name}
          />{/key}{:else}<span>{error || 'Preparing preview…'}</span>{/if}</div
    >
    <div class="light-foot"
      ><div
        >{#if detail}<strong>{dayLabel(detail.captured)}</strong>{#if detail.location}<button
              class="text-btn place-link"
              data-photo-place
              on:click={() =>
                detail?.location &&
                showOnMap({
                  lat: detail.location.lat,
                  lon: detail.location.lon,
                  zoom: 11,
                  place: detail.location.placeId ?? undefined,
                  label: detail.location.label,
                })}><Icon name="pin" size={14} />{detail.location.label || 'Show on map'}</button
            >{/if}<small
            >{detail.width} × {detail.height} · {formatBytes(detail.bytes)} · {detail.format.toUpperCase()}</small
          ><code>{detail.path}</code><button class="text-btn reveal" on:click={reveal}
            ><Icon name="folders" size={14} />Show in Explorer</button
          >{#if error}<small class="form-error" role="alert">{error}</small>{/if}{/if}</div
      >{#if items.length > 1}<div class="pager"
          ><small>{currentIndex + 1} / {items.length}</small><button
            class="square-btn"
            aria-label="Previous photo"
            disabled={currentIndex <= 0}
            on:click={() => step(-1)}><Icon name="prev" /></button
          ><button
            class="square-btn"
            aria-label="Next photo"
            disabled={currentIndex + 1 >= items.length}
            on:click={() => step(1)}><Icon name="next" /></button
          ></div
        >{/if}</div
    ></div
  >
  {#if detail && detail.videoId !== detail.id}<div class="photo-people-link"
      ><button class="text-btn" on:click={() => (editingPeople = true)}
        ><Icon name="people" size={16} />People in photo</button
      ></div
    >{/if}
  {#if detail?.tags?.length}<section class="photo-tags" aria-label="Automatic tags"
      ><small>Automatic tags</small><div
        >{#each detail.tags as t (t.name)}<button
            class:inferred={t.inferred}
            title={t.inferred ? 'Suggested from visual clues' : 'Browse matching photos'}
            on:click={() => browseTag(t.name)}
            >{t.name}{#if t.inferred}<small>suggested</small>{/if}</button
          >{/each}</div
      ></section
    >{/if}
</Modal>
{#if editingPeople}<PhotoPeople {id} {revision} close={() => (editingPeople = false)} />{/if}
{#if albumPhoto}
  <PhotoAlbumPicker
    photo={albumPhoto}
    close={() => (albumPhoto = undefined)}
    saved={(name) => {
      albumNotice = 'Added to ' + name;
      albumPhoto = undefined;
    }}
  />
{/if}

<style>
  .light-image {
    position: relative;
  }
  .photo-people-link {
    padding: 5px 18px 10px;
  }
  .album-notice {
    display: flex;
    align-items: center;
    gap: 7px;
    background: var(--tint);
    color: var(--accent-ink);
    padding: 7px 18px;
    margin: 0;
  }
  .light-head > strong {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .light-head .button-row {
    flex: none;
  }
  .place-link {
    display: flex;
    margin: 4px 0 2px;
    font-size: var(--fs-body);
    padding: 0;
  }
</style>
