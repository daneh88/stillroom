<script lang="ts">
  import { onDestroy } from 'svelte';
  import { call, countLabel, media, type Album, type Inspect, type Person, type Warn } from './api';
  import AlbumEditor from './AlbumEditor.svelte';
  import Modal from './Modal.svelte';
  import Transfer from './Transfer.svelte';
  import AlbumPhotoPicker from './AlbumPhotoPicker.svelte';
  import Gallery from './Gallery.svelte';
  import Icon from './Icon.svelte';
  import './album.css';

  export let revision: number;
  export let peopleRevision = 0;
  export let inspect: Inspect;
  export let warn: Warn;
  let albums: Album[] = [],
    names: Person[] = [],
    selected = 0,
    serial = 0,
    peopleSerial = 0,
    localRevision = 0;
  let loaded = false,
    failed = false,
    filter = '',
    modal: '' | 'new' | 'edit' | 'add' | 'remove' | 'export' = '';
  $: current = albums.find((album) => album.id === selected);
  $: filtered = albums.filter((album) =>
    album.name.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()),
  );
  $: ruleKey = current?.personIds.join(',') ?? '';
  $: loadNames(ruleKey, peopleRevision);
  $: matchedNames =
    current?.personIds
      .map((id) => names.find((person) => person.id === id)?.name)
      .filter((name): name is string => !!name) ?? [];

  async function loadNames(key: string, _revision: number) {
    const request = ++peopleSerial;
    if (!key) {
      names = [];
      return;
    }
    try {
      const people = await call<Person[]>('people');
      if (request === peopleSerial) names = people;
    } catch (reason) {
      if (request === peopleSerial) warn(reason);
    }
  }
  async function refresh() {
    const request = ++serial;
    try {
      const result = await call<Album[]>('albums');
      if (request !== serial) return;
      albums = result;
      failed = false;
      if (selected && !result.some((album) => album.id === selected)) {
        selected = 0;
        modal = '';
      }
    } catch (reason) {
      if (request === serial) {
        warn(reason);
        failed = true;
      }
    } finally {
      if (request === serial) loaded = true;
    }
  }
  $: if (revision >= 0) refresh();
  function openAlbum(id: number) {
    selected = id;
    window.scrollTo(0, 0);
  }
  function showAll() {
    openAlbum(0);
  }
  function saveAlbum(album: Album) {
    albums = [album, ...albums.filter((item) => item.id !== album.id)];
    modal = '';
    openAlbum(album.id);
    localRevision++;
    void refresh();
  }
  function deleteAlbum() {
    albums = albums.filter((album) => album.id !== selected);
    modal = '';
    showAll();
    void refresh();
  }
  function photosSaved() {
    modal = '';
    localRevision++;
    void refresh();
  }
  function ruleLabel(ids: number[], labels: string[], all = false) {
    if (ids.length === labels.length && ids.length <= 3)
      return new Intl.ListFormat('en-GB', { type: all ? 'conjunction' : 'disjunction' }).format(
        labels,
      );
    return ids.length === 1 ? '1 person' : ids.length + ' people';
  }
  onDestroy(() => {
    serial++;
    peopleSerial++;
  });
</script>

{#if current}
  <button class="back-link" on:click={showAll}><Icon name="back" size={15} />All albums</button>
  <header class="page-head album-detail">
    <div><h1>{current.name}</h1><p data-album-count>{countLabel(current.count, 'photo')}</p></div>
    <div class="button-row">
      {#if current.count}<button class="soft-btn" on:click={() => (modal = 'export')}
          >Export album</button
        >{/if}
      <button class="soft-btn" on:click={() => (modal = 'edit')}
        ><Icon name="edit" size={15} />Edit album</button
      >
      <button class="primary-btn" on:click={() => (modal = 'add')}
        ><Icon name="plus" size={16} />Add photos</button
      >
    </div>
  </header>
  {#if current.personIds.length || current.count}
    <div class="album-detail-tools">
      {#if current.personIds.length}<p
          ><Icon name="people" size={16} /><span
            >Automatically adds photos of <strong
              >{ruleLabel(current.personIds, matchedNames, current.peopleMode === 'all')}</strong
            >{current.peopleMode === 'all' && current.personIds.length > 1 ? ' together' : ''}</span
          ></p
        >{/if}
      {#if current.count}<button class="text-btn" on:click={() => (modal = 'remove')}
          >Remove photos</button
        >{/if}
    </div>
  {/if}
  {#if current.tags?.length || current.dateFrom || current.dateTo}<p class="album-criteria"
      >{[
        current.dateFrom ? 'From ' + current.dateFrom : '',
        current.dateTo ? 'To ' + current.dateTo : '',
        ...(current.tags ?? []),
      ]
        .filter(Boolean)
        .join(' · ')}</p
    >{/if}
  <Gallery
    album={current.id}
    revision={revision + localRevision}
    {inspect}
    {warn}
    emptyTitle="No photos in this album yet"
    emptyText={current.personIds.length
      ? 'Matching photos will appear here as faces are recognised. You can also add photos yourself.'
      : 'Choose Add photos to select from your library, or Edit album to include people automatically.'}
  />
{:else}
  <header class="page-head album-index-head"
    ><div
      ><h1>Albums</h1>{#if loaded && albums.length}<p>{countLabel(albums.length, 'album')}</p
        >{/if}</div
    >
    {#if loaded && albums.length}<button class="primary-btn" on:click={() => (modal = 'new')}
        ><Icon name="plus" size={16} />New album</button
      >{/if}
  </header>
  {#if !loaded}<p class="loading">Loading albums…</p>
  {:else if failed && !albums.length}<div class="empty-small"
      ><h2>Albums unavailable</h2><button class="soft-btn" on:click={refresh}>Try again</button
      ></div
    >
  {:else if !albums.length}
    <section class="album-welcome">
      <div class="album-welcome-copy"
        ><h2>Create your first album</h2><p
          >Choose photos from your library, or pick people to include their photos as you import
          them.</p
        ><button class="primary-btn" on:click={() => (modal = 'new')}
          ><Icon name="plus" size={16} />New album</button
        ></div
      >
      <div class="album-still-life" aria-hidden="true"
        ><div class="album-back-book"></div><div class="album-book"
          ><div class="album-book-print"><img src="/welcome/sailing.webp" alt="" /></div></div
        ></div
      >
    </section>
  {:else}
    {#if albums.length > 6 || filter}<label class="inline-find album-filter"
        ><Icon name="search" size={15} /><input
          type="search"
          bind:value={filter}
          aria-label="Find an album"
          placeholder="Find an album"
        /></label
      >{/if}
    <div class="album-grid">
      {#each filtered as album (album.id)}
        <button
          class="album-card"
          aria-label={'Open ' + album.name}
          on:click={() => openAlbum(album.id)}
        >
          <span class="album-cover" class:empty-cover={!album.coverId}>
            {#if album.coverId}<img
                src={media('thumb', album.coverId)}
                alt=""
                loading="lazy"
              />{:else}<Icon name="albums" size={36} />{/if}
          </span>
          <span class="album-caption"
            ><strong>{album.name}</strong><small
              >{countLabel(album.count, 'photo')}{#if album.personIds.length}<span
                  class="middle-dot"
                >
                  ·
                </span><Icon name="people" size={13} />{album.personIds.length === 1
                  ? '1 person'
                  : album.personIds.length + ' people'}{/if}</small
            ></span
          >
        </button>
      {/each}
    </div>
    {#if !filtered.length}<p class="loading">No matching albums.</p>{/if}
  {/if}
{/if}
{#if modal === 'export' && current}
  <Modal title="Export album" close={() => (modal = '')}
    ><div class="modal-body"
      ><header class="modal-heading"
        ><h2>Export album</h2><button
          class="circle-btn"
          aria-label="Close export"
          on:click={() => (modal = '')}><Icon name="close" /></button
        ></header
      ><p>{current.name} · {countLabel(current.count, 'photo')}</p><Transfer
        albumId={current.id}
      /></div
    ></Modal
  >
{:else if modal === 'new' || (modal === 'edit' && current)}
  <AlbumEditor
    existing={modal === 'edit' ? current : undefined}
    close={() => (modal = '')}
    saved={saveAlbum}
    deleted={deleteAlbum}
  />
{:else if (modal === 'add' || modal === 'remove') && current}
  <AlbumPhotoPicker
    album={current}
    remove={modal === 'remove'}
    revision={revision + localRevision}
    {inspect}
    close={() => (modal = '')}
    saved={photosSaved}
  />
{/if}
