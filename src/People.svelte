<script lang="ts">
  import { onDestroy, tick } from 'svelte';
  import {
    call,
    media,
    countLabel,
    explain,
    type Person,
    type Face,
    type Warn,
    type Inspect,
    type SuggestionSummary,
  } from './api';
  import Modal from './Modal.svelte';
  import Gallery from './Gallery.svelte';
  import FaceSuggestions from './FaceSuggestions.svelte';
  import AcceptedMatches from './AcceptedMatches.svelte';
  import PersonCoverPicker from './PersonCoverPicker.svelte';
  import UnnamedFaceScan from './UnnamedFaceScan.svelte';
  import Icon from './Icon.svelte';
  export let revision: number;
  export let suggestions: SuggestionSummary;
  export let inspect: Inspect;
  export let warn: Warn;
  let people: Person[] = [],
    selected = 0,
    faces: Face[] = [],
    modal: '' | 'name' | 'merge' | 'split' = '',
    editing: Person | undefined,
    target = 0,
    split = 0,
    name = '',
    busy = false,
    formError = '',
    loading = true,
    version = 0,
    faceVersion = 0,
    faceLimit = 36,
    groupLimit = 36;
  let reviewing = false,
    reviewNewFirst = false;
  let choosingCover = false,
    facesLoading = false,
    facesError = '';
  let namingGrid: HTMLDivElement | undefined, peopleHeading: HTMLHeadingElement | undefined;
  let section: 'people' | 'hidden' | 'history' | 'rescan' = 'people',
    hidden: Person[] = [],
    hiddenVersion = 0,
    hideBusy = false,
    hiddenLimit = 36,
    hideNotice = '';
  async function loadHidden(view: string, r: number) {
    const read = ++hiddenVersion;
    if (view !== 'hidden') return;
    try {
      const rows = await call<Person[]>('hidden_people');
      if (read === hiddenVersion) hidden = rows;
    } catch (e) {
      if (read === hiddenVersion) warn(e);
    }
  }
  $: loadHidden(section, revision);
  async function setHidden(p: Person, value: boolean) {
    if (hideBusy) return;
    hideBusy = true;
    try {
      await call('set_person_hidden', { id: p.id, hidden: value });
      if (value) {
        people = people.filter((row) => row.id !== p.id);
        selected = 0;
      } else hidden = hidden.filter((row) => row.id !== p.id);
      hideNotice = value
        ? 'Person dismissed. You can restore this group in Dismissed people.'
        : 'Person restored to Needs a name.';
    } catch (e) {
      warn(e);
    } finally {
      hideBusy = false;
    }
  }
  $: named = people.filter((p) => p.name);
  $: unknown = people.filter((p) => !p.name);
  $: current = people.find((p) => p.id === selected);
  $: currentNew = suggestions.people.find((p) => p.id === selected)?.newCount || 0;
  $: byId = new Map(named.map((p) => [p.id, p]));
  $: reviewPeople = suggestions.people
    .filter((p) => p.count > 0 && byId.has(p.id))
    .sort((a, b) => Number(b.newCount > 0) - Number(a.newCount > 0) || a.id - b.id);
  const normal = (s: string) => s.normalize('NFKC').trim().replace(/\s+/g, ' ').toLocaleLowerCase();
  $: candidates =
    modal === 'name'
      ? named.filter((p) => p.id !== editing?.id && normal(p.name).includes(normal(name)))
      : [];
  $: exactName = candidates.find((p) => normal(p.name) === normal(name));
  async function refresh(r: number) {
    const read = ++version;
    try {
      const groups = await call<Person[]>('people');
      if (read !== version) return;
      people = groups;
      if (selected && !groups.some((p) => p.id === selected)) selected = 0;
    } catch (e) {
      if (read === version) warn(e);
    } finally {
      if (read === version) loading = false;
    }
  }
  async function loadFaces(id: number, r: number) {
    const read = ++faceVersion;
    facesError = '';
    facesLoading = !!id;
    if (!id) {
      faces = [];
      return;
    }
    try {
      const result = await call<Face[]>('person_faces', { id });
      if (read === faceVersion) faces = result;
    } catch (e) {
      if (read === faceVersion) {
        facesError = explain(e);
        if (!choosingCover) warn(e);
      }
    } finally {
      if (read === faceVersion) facesLoading = false;
    }
  }
  $: refresh(revision);
  $: loadFaces(reviewing ? 0 : selected, revision);
  function detail(p: Person) {
    choosingCover = false;
    reviewing = false;
    selected = p.id;
    faceLimit = 36;
    faces = [];
  }
  function coverSaved() {
    choosingCover = false;
    void refresh(revision);
  }
  function reviewMatches(id: number, newFirst = false) {
    selected = id;
    reviewNewFirst = newFirst;
    reviewing = true;
    faceLimit = 36;
    window.scrollTo(0, 0);
  }
  function edit(p: Person, mode: 'name' | 'merge') {
    editing = p;
    name = p.name || '';
    target = 0;
    formError = '';
    modal = mode;
  }
  function separate(id: number) {
    split = id;
    formError = '';
    modal = 'split';
  }
  function selectMerged(sourceId: number, targetId: number) {
    people = people.filter((p) => p.id !== sourceId);
    selected = targetId;
  }
  async function save(suggestion?: Person) {
    if (busy) return;
    busy = true;
    formError = '';
    const queueIndex =
      modal === 'name' && editing && !editing.name
        ? Math.max(
            0,
            unknown.findIndex((p) => p.id === editing!.id),
          )
        : null;
    try {
      if (modal === 'name' && editing) {
        if (suggestion) {
          const merged = await call<{ ok: true; id: number }>('merge_people', {
            sourceId: editing.id,
            targetId: suggestion.id,
          });
          selectMerged(merged.id === editing.id ? suggestion.id : editing.id, merged.id);
        } else {
          if (!name.trim()) throw Error('Enter a name.');
          const result = await call<{ ok: true; id: number }>('name_person', {
            id: editing.id,
            name: name.trim(),
          });
          if (result.id !== editing.id) selectMerged(editing.id, result.id);
          else people = people.map((p) => (p.id === result.id ? { ...p, name: name.trim() } : p));
        }
      } else if (modal === 'merge' && editing) {
        if (!target) throw Error('Choose a person to merge into.');
        const merged = await call<{ ok: true; id: number }>('merge_people', {
          sourceId: editing.id,
          targetId: Number(target),
        });
        selectMerged(merged.id === editing.id ? Number(target) : editing.id, merged.id);
      } else if (modal === 'split') await call('split_face', { faceId: split });
      if (queueIndex !== null) selected = 0;
      modal = '';
      if (queueIndex !== null) {
        await tick();
        const buttons = namingGrid?.querySelectorAll<HTMLButtonElement>('[data-name-group]');
        const next = buttons?.length
          ? buttons[Math.min(queueIndex, buttons.length - 1)]
          : peopleHeading;
        next?.focus({ preventScroll: true });
        next?.scrollIntoView({ block: 'nearest' });
      }
    } catch (e) {
      formError = explain(e);
    } finally {
      busy = false;
    }
  }
  onDestroy(() => {
    version++;
    faceVersion++;
    hiddenVersion++;
  });
</script>

{#if section === 'rescan'}
  <UnnamedFaceScan {people} {inspect} {revision} back={() => (section = 'people')} />
{:else if section === 'history'}
  <AcceptedMatches {revision} {inspect} back={() => (section = 'people')} />
{:else if section === 'hidden'}
  <button
    class="back-link"
    on:click={() => {
      section = 'people';
      hideNotice = '';
    }}><Icon name="back" size={15} />All people</button
  >
  <header class="page-head"
    ><div><h1>Dismissed people</h1><p>Restore a group to see it in Needs a name again.</p></div
    ></header
  >
  {#if hideNotice}<p role="status">{hideNotice}</p>{/if}
  {#if hidden.length}<div class="review-grid"
      >{#each hidden.slice(0, hiddenLimit) as p (p.id)}
        <div class="unknown-card"
          ><div class="unknown-main"
            ><img src={media('face', p.faceId)} alt="Dismissed face" loading="lazy" /><span
              ><strong>Unnamed person</strong><small>{countLabel(p.count, 'photo')}</small></span
            ></div
          >
          <button class="text-btn" disabled={hideBusy} on:click={() => setHidden(p, false)}
            >Restore person</button
          ></div
        >
      {/each}</div
    >{:else}<p>No dismissed people.</p>{/if}
  {#if hidden.length > hiddenLimit}<button class="soft-btn" on:click={() => (hiddenLimit += 36)}
      >Show more people</button
    >{/if}
{:else if current?.name && reviewing}
  {#key current.id}<FaceSuggestions
      person={current}
      {revision}
      {inspect}
      newFirst={reviewNewFirst}
      unseenCount={currentNew}
      back={() => (reviewing = false)}
    />{/key}
{:else if current}
  <button class="back-link" on:click={() => (selected = 0)}
    ><Icon name="back" size={15} />All people</button
  >
  <header class="page-head person-detail"
    ><img class="person-avatar" src={media('face', current.faceId)} alt="" /><div
      ><h1>{current.name || 'Unnamed person'}</h1><p>{countLabel(current.count, 'photo')}</p></div
    ><div class="button-row"
      >{#if current.name}<button class="primary-btn" on:click={() => reviewMatches(current!.id)}
          ><Icon name="search" size={15} />Find more photos of this person</button
        ><button class="soft-btn" data-choose-person-cover on:click={() => (choosingCover = true)}
          ><Icon name="photo" size={15} />Choose cover photo</button
        >{/if}<button class="soft-btn" on:click={() => edit(current!, 'name')}
        ><Icon name="edit" size={15} />{current.name ? 'Edit name' : 'Name person'}</button
      >{#if people.length > 1}<button class="soft-btn" on:click={() => edit(current!, 'merge')}
          ><Icon name="merge" size={15} />Merge</button
        >{/if}</div
    ></header
  >
  <details class="face-review"
    ><summary>Review face matches <span>{faces.length}</span></summary>
    <p>Open the original photo to inspect a match. Separate a face to start a new group.</p>
    <div class="face-strip"
      >{#each faces.slice(0, faceLimit) as f (f.id)}<div
          ><button
            class="face-thumb"
            aria-label="Open original photo"
            title="Open original photo"
            on:click={() => inspect(f.photoId)}
            ><img src={media('face', f.id)} alt="" loading="lazy" /></button
          >{#if faces.length > 1}<button class="text-btn" on:click={() => separate(f.id)}
              >Separate</button
            >{/if}</div
        >{/each}</div
    >
    {#if faces.length > faceLimit}<button class="soft-btn" on:click={() => (faceLimit += 36)}
        >Show more faces</button
      >{/if}
  </details>
  <Gallery person={selected} {revision} {warn} {inspect} />
  {#if choosingCover && current.name}
    {#key current.id}<PersonCoverPicker
        person={current}
        {faces}
        loading={facesLoading}
        readError={facesError}
        retry={() => loadFaces(selected, revision)}
        close={() => (choosingCover = false)}
        saved={coverSaved}
      />{/key}
  {/if}
{:else}
  <header class="page-head people-head"
    ><div
      ><h1 bind:this={peopleHeading} tabindex="-1">People</h1><p
        >{named.length} named {named.length === 1 ? 'person' : 'people'}
        <span class="middle-dot">·</span>
        {unknown.length} to review</p
      ></div
    >
    <div class="button-row"
      ><button
        class="primary-btn"
        data-rescan-unnamed
        on:click={() => {
          section = 'rescan';
          window.scrollTo(0, 0);
        }}><Icon name="refresh" size={15} />Rescan unnamed faces</button
      ><button class="soft-btn" on:click={() => (section = 'history')}>Recently accepted</button
      ><button
        class="soft-btn"
        on:click={() => {
          section = 'hidden';
          hideNotice = '';
        }}>Dismissed people</button
      ></div
    >
  </header>
  {#if hideNotice}<p role="status">{hideNotice}</p>{/if}
  {#if loading}<p class="loading">Loading people…</p>
  {:else if !people.length}<div class="empty-small"
      ><span class="empty-icon"><Icon name="people" size={28} /></span><h2>No people found yet</h2
      ><p>Faces found during a library scan will appear here for you to name.</p></div
    >{/if}
  {#if reviewPeople.length}
    <section class="match-notice" data-match-notice aria-label="Suggested matches">
      <button
        class="notice-heading"
        data-new-matches
        on:click={() => reviewMatches(reviewPeople[0].id, reviewPeople[0].newCount > 0)}
      >
        <Icon name="people" size={18} /><strong
          >{suggestions.totalNew ? 'New suggested matches' : 'Suggested matches'}</strong
        ><Icon name="next" size={15} />
      </button>
      <div class="review-people">
        {#each reviewPeople as p (p.id)}
          <button
            data-review-person={p.id}
            on:click={() => reviewMatches(p.id, p.newCount > 0)}
            aria-label={'Review suggested matches for ' + byId.get(p.id)?.name}
          >
            <span>{byId.get(p.id)?.name}</span><small
              >{p.newCount ? p.newCount + ' new' : p.count + ' to review'}</small
            >
          </button>
        {/each}
      </div>
    </section>
  {/if}
  {#if named.length}<div class="group-heading"><h2>Named people</h2></div><div class="people-grid"
      >{#each named.slice(0, groupLimit) as p (p.id)}
        <button class="person-card" on:click={() => detail(p)}
          ><img src={media('face', p.faceId)} alt="" loading="lazy" /><strong>{p.name}</strong
          ><small>{countLabel(p.count, 'photo')}</small></button
        >
      {/each}</div
    >{/if}
  {#if unknown.length}<section class="review-section" class:divided={named.length > 0}
      ><div class="group-heading"
        ><h2>Needs a name</h2><span class="pill">{unknown.length}</span></div
      ><div class="review-grid" bind:this={namingGrid}
        >{#each unknown.slice(0, groupLimit) as p (p.id)}
          <div class="unknown-card"
            ><button class="unknown-main" on:click={() => detail(p)}
              ><img src={media('face', p.faceId)} alt="" loading="lazy" /><span
                ><strong>Unnamed person</strong><small>{countLabel(p.count, 'photo')}</small></span
              ></button
            ><div class="group-actions"
              ><button class="text-btn" data-name-group on:click={() => edit(p, 'name')}
                >Name group <Icon name="next" size={13} /></button
              ><button class="text-btn" disabled={hideBusy} on:click={() => setHidden(p, true)}
                >Dismiss</button
              ></div
            ></div
          >
        {/each}</div
      ></section
    >{/if}
  {#if Math.max(named.length, unknown.length) > groupLimit}<div class="more"
      ><button class="soft-btn" on:click={() => (groupLimit += 36)}>Show more people</button></div
    >{/if}
{/if}
{#if modal}
  <Modal
    title={modal === 'name' ? 'Name person' : modal === 'merge' ? 'Merge people' : 'Separate face'}
    close={() => {
      if (!busy) modal = '';
    }}
  >
    <form class="modal-body" on:submit|preventDefault={() => save()}>
      <header class="modal-heading"
        ><h2
          >{modal === 'name'
            ? editing?.name
              ? 'Edit name'
              : 'Name this person'
            : modal === 'merge'
              ? 'Merge people'
              : 'Separate this face?'}</h2
        ><button
          type="button"
          class="circle-btn"
          aria-label="Close"
          disabled={busy}
          on:click={() => (modal = '')}><Icon name="close" size={17} /></button
        ></header
      >
      {#if modal === 'name' && editing}<div class="person-summary"
          ><img src={media('face', editing.faceId)} alt="" /><span
            >{countLabel(editing.count, 'photo')} in this group</span
          ></div
        ><label class="form-field"
          >Name<input
            maxlength="100"
            bind:value={name}
            placeholder="Find a person or enter a new name"
            autocomplete="off"
            required
          /></label
        >
        {#if candidates.length}<div class="name-suggestions" aria-label="Existing people"
            ><small>Assign this group to an existing person</small
            >{#each candidates.slice(0, 6) as p (p.id)}<button
                type="button"
                disabled={busy}
                on:click={() => save(p)}
                aria-label={'Assign to ' + p.name}
                ><img src={media('face', p.faceId)} alt="" /><span>{p.name}</span><small
                  >{countLabel(p.count, 'photo')}</small
                ><Icon name="next" size={13} /></button
              >{/each}</div
          >{/if}
      {:else if modal === 'merge' && editing}<p
          >Move all matches for <strong>{editing.name || 'this unnamed person'}</strong> into the selected
          group.</p
        ><label class="form-field"
          >Merge into<select bind:value={target} required
            ><option value={0} disabled>Choose a person</option
            >{#each people.filter((p) => p.id !== editing?.id) as p}<option value={p.id}
                >{p.name || 'Unnamed group ' + p.id} · {countLabel(p.count, 'photo')}</option
              >{/each}</select
          ></label
        >
      {:else}<p
          >This face will move into a new unnamed group. The original photo stays in your library.</p
        >{/if}
      {#if formError}<p class="form-error" role="alert">{formError}</p>{/if}
      <div class="modal-actions"
        ><button type="button" class="soft-btn" disabled={busy} on:click={() => (modal = '')}
          >Cancel</button
        ><button
          class="primary-btn"
          type="submit"
          disabled={busy || (modal === 'merge' && !target) || (modal === 'name' && !name.trim())}
          >{busy
            ? 'Saving…'
            : modal === 'name'
              ? exactName
                ? 'Assign to existing person'
                : 'Save name'
              : modal === 'merge'
                ? 'Merge groups'
                : 'Separate face'}</button
        ></div
      >
    </form>
  </Modal>
{/if}

<style>
  .people-head {
    flex-wrap: wrap;
    gap: 12px;
  }
  .people-head .button-row,
  .group-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
  }
  .match-notice {
    padding: 14px 18px;
    margin-bottom: 24px;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--soft);
  }
  .notice-heading,
  .review-people button {
    display: inline-flex;
    align-items: center;
    text-align: left;
    color: var(--accent-ink);
    font: inherit;
  }
  .notice-heading {
    gap: 8px;
    border: 0;
    background: transparent;
    padding: 2px 0;
    font-size: var(--fs-base);
  }
  .notice-heading:hover strong,
  .review-people button:hover span {
    text-decoration: underline;
  }
  .review-people {
    display: flex;
    flex-wrap: wrap;
    gap: 7px;
    margin-top: 10px;
  }
  .review-people button {
    gap: 8px;
    max-width: 100%;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--paper);
    padding: 4px 9px;
    font-size: var(--fs-body);
  }
  .review-people button span {
    overflow-wrap: anywhere;
  }
  .review-people small {
    white-space: nowrap;
  }
  .person-detail {
    flex-wrap: wrap;
  }
  .person-detail > div:first-of-type {
    max-width: 100%;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .person-detail .button-row {
    flex-wrap: wrap;
  }
  @media (max-width: 980px) {
    .person-detail .button-row {
      margin-left: 0;
    }
  }
</style>
