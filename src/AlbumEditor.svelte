<script lang="ts">
  import { onMount } from 'svelte';
  import { call, countLabel, explain, media, type Album, type Person, type Tag } from './api';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';

  export let existing: Album | undefined = undefined;
  export let close: () => void;
  export let saved: (album: Album) => void;
  export let deleted: () => void;

  let name = existing?.name ?? '';
  let chosen: number[] = [...(existing?.personIds ?? [])];
  let mode: 'any' | 'all' = existing?.peopleMode ?? 'any',
    from = existing?.dateFrom ?? '',
    to = existing?.dateTo ?? '';
  let tags: string[] = [...(existing?.tags ?? [])],
    availableTags: Tag[] = [],
    tagError = '';
  let people: Person[] = [],
    query = '',
    busy = false,
    loading = true,
    confirmDelete = false,
    error = '',
    peopleError = '';
  $: choices = people.filter((person) => person.name || chosen.includes(person.id));
  $: visible = choices.filter((person) =>
    person.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );
  $: missing = chosen.filter((id) => !people.some((person) => person.id === id));

  async function loadPeople() {
    loading = true;
    peopleError = '';
    try {
      people = (await call<Person[]>('people')).sort((a, b) =>
        a.name.localeCompare(b.name, 'en-GB'),
      );
    } catch (reason) {
      peopleError = explain(reason);
    } finally {
      loading = false;
    }
  }
  onMount(() => {
    void loadPeople();
    call<Tag[]>('tags')
      .then((items) => (availableTags = items))
      .catch((e) => (tagError = explain(e)));
  });

  function toggle(id: number) {
    chosen = chosen.includes(id) ? chosen.filter((person) => person !== id) : [...chosen, id];
  }
  function dismiss() {
    if (!busy) close();
  }
  async function save() {
    if (busy || !name.trim()) return;
    busy = true;
    error = '';
    try {
      const data = {
        name: name.trim(),
        personIds: chosen,
        peopleMode: mode,
        dateFrom: from,
        dateTo: to,
        tags,
      };
      const result = existing
        ? await call<{ id: number }>('update_album', { id: existing.id, ...data })
        : await call<{ id: number }>('create_album', data);
      saved({
        id: result.id,
        ...data,
        count: existing?.count ?? 0,
        coverId: existing?.coverId ?? null,
      });
    } catch (reason) {
      error = explain(reason);
    } finally {
      busy = false;
    }
  }
  async function destroyAlbum() {
    if (!existing || busy) return;
    busy = true;
    error = '';
    try {
      await call('delete_album', { id: existing.id });
      deleted();
    } catch (reason) {
      error = explain(reason);
    } finally {
      busy = false;
    }
  }
</script>

<Modal
  title={confirmDelete ? 'Delete album' : existing ? 'Edit album' : 'New album'}
  close={dismiss}
>
  {#if confirmDelete}
    <div class="modal-body">
      <header class="modal-heading"><h2>Delete this album?</h2></header>
      <p
        ><strong>{existing?.name}</strong> will be removed from Albums. All photos stay in your library
        and on disk.</p
      >
      {#if error}<p class="form-error" role="alert">{error}</p>{/if}
      <div class="modal-actions">
        <button
          class="soft-btn"
          disabled={busy}
          on:click={() => {
            confirmDelete = false;
            error = '';
          }}>Cancel</button
        >
        <button class="danger-btn" disabled={busy} on:click={destroyAlbum}
          >{busy ? 'Deleting…' : 'Delete album'}</button
        >
      </div>
    </div>
  {:else}
    <form class="modal-body album-editor" on:submit|preventDefault={save}>
      <header class="modal-heading"
        ><h2>{existing ? 'Edit album' : 'New album'}</h2><button
          type="button"
          class="circle-btn"
          aria-label="Close"
          on:click={dismiss}
          disabled={busy}><Icon name="close" size={17} /></button
        ></header
      >
      <label class="form-field"
        >Album name<input
          name="albumName"
          bind:value={name}
          required
          maxlength="200"
          placeholder="e.g. Sunday walks"
          autocomplete="off"
        /></label
      >
      <fieldset class="album-rules" disabled={busy}>
        <legend>Automatically add people</legend>
        <p>Choose who appears in automatically added photos, including future imports.</p>
        {#if chosen.length > 1}<label class="form-field"
            >People to include<select bind:value={mode}
              ><option value="any">Any selected person</option><option value="all"
                >Everyone together</option
              ></select
            ></label
          >{/if}
        {#if loading}<p class="loading" role="status">Loading people…</p>
        {:else if peopleError}<p class="form-error" role="alert">{peopleError}</p><button
            type="button"
            class="text-btn"
            on:click={loadPeople}>Try again</button
          >
        {:else}
          {#if choices.length > 6}<label class="inline-find album-people-search"
              ><Icon name="search" size={15} /><input
                type="search"
                aria-label="Find a person"
                placeholder="Find a person"
                bind:value={query}
              /></label
            >{/if}
          {#if visible.length || missing.length}
            <div class="album-person-list">
              {#each visible as person (person.id)}
                <label class="album-person" class:included={chosen.includes(person.id)}>
                  <img src={media('face', person.faceId)} alt="" loading="lazy" />
                  <span
                    ><strong>{person.name || 'Unnamed person'}</strong><small
                      >{countLabel(person.count, 'photo')}</small
                    ></span
                  >
                  <input
                    aria-label={person.name || 'Unnamed person'}
                    type="checkbox"
                    checked={chosen.includes(person.id)}
                    on:change={() => toggle(person.id)}
                  />
                </label>
              {/each}
              {#each missing as id (id)}
                <label class="album-person included"
                  ><span class="album-missing"><Icon name="people" size={17} /></span><span
                    >Unavailable person</span
                  ><input
                    type="checkbox"
                    aria-label={'Unavailable person ' + id}
                    checked
                    on:change={() => toggle(id)}
                  /></label
                >
              {/each}
            </div>
          {:else}
            <p class="album-no-people"
              >{query
                ? 'No matching people.'
                : 'Name someone in People to include their photos automatically.'}</p
            >
          {/if}
        {/if}
      </fieldset>
      <details class="extra-rules" open={!!(from || to || tags.length)}>
        <summary>Dates and tags</summary>
        <div class="rule-dates"
          ><label class="form-field"
            >From<input type="date" bind:value={from} max={to || undefined} /></label
          ><label class="form-field"
            >To<input type="date" bind:value={to} min={from || undefined} /></label
          ></div
        >
        {#if availableTags.length || tags.length}<fieldset class="tag-choices"
            ><legend>Include all selected tags</legend
            >{#each Array.from(new Set( [...availableTags.map((t) => t.name), ...tags], )).sort() as tag}<label
                ><input type="checkbox" value={tag} bind:group={tags} /> {tag}</label
              >{/each}</fieldset
          >{/if}
        {#if tagError}<p class="form-error">{tagError}</p>{/if}
      </details>
      {#if error}<p class="form-error" role="alert">{error}</p>{/if}
      <div class="modal-actions">
        {#if existing}<button
            class="album-delete-link"
            type="button"
            disabled={busy}
            on:click={() => {
              error = '';
              confirmDelete = true;
            }}>Delete album…</button
          >{/if}
        <button class="soft-btn" type="button" disabled={busy} on:click={dismiss}>Cancel</button>
        <button class="primary-btn" type="submit" disabled={busy || !name.trim()}
          >{busy ? 'Saving…' : existing ? 'Save changes' : 'Create album'}</button
        >
      </div>
    </form>
  {/if}
</Modal>

<style>
  .extra-rules {
    padding: 12px 0;
  }
  .extra-rules summary {
    cursor: pointer;
    font-weight: 600;
  }
  .rule-dates {
    display: flex;
    gap: 12px;
  }
  .rule-dates label {
    flex: 1;
    min-width: 0;
  }
  .tag-choices {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 13px;
    border: 0;
    padding: 0;
    margin: 14px 0;
  }
  .tag-choices legend {
    margin-bottom: 6px;
    color: var(--muted);
  }
  .tag-choices label {
    white-space: nowrap;
  }
</style>
