<script lang="ts">
  import { onMount } from 'svelte';
  import { call, explain, type Person, type Tag } from './api';
  import Modal from './Modal.svelte';
  import { emptyRule, ruleCount, type TimelineRule } from './timeline';
  export let rule: TimelineRule;
  export let close: () => void;
  export let apply: (value: TimelineRule) => void;
  let draft: TimelineRule = { ...rule, personIds: [...rule.personIds], tags: [...rule.tags] };
  let people: Person[] = [],
    tags: Tag[] = [],
    loading = true,
    error = '',
    name = '',
    save = false,
    busy = false;
  let personSearch = '',
    tagSearch = '';
  onMount(async () => {
    try {
      const [p, t] = await Promise.all([call<Person[]>('people'), call<Tag[]>('tags')]);
      people = p.filter((item) => item.name).sort((a, b) => a.name.localeCompare(b.name));
      tags = t;
    } catch (e) {
      error = explain(e);
    } finally {
      loading = false;
    }
  });
  function person(id: number) {
    draft = {
      ...draft,
      personIds: draft.personIds.includes(id)
        ? draft.personIds.filter((v) => v !== id)
        : [...draft.personIds, id],
    };
  }
  function tag(name: string) {
    draft = {
      ...draft,
      tags: draft.tags.includes(name)
        ? draft.tags.filter((v) => v !== name)
        : [...draft.tags, name],
    };
  }
  async function submit() {
    if (busy) return;
    if (draft.dateFrom && draft.dateTo && draft.dateFrom > draft.dateTo) {
      error = 'Choose an end date on or after the start date.';
      return;
    }
    error = '';
    if (save) {
      if (!name.trim() || !ruleCount(draft)) {
        error = 'Give the album a name and choose at least one rule.';
        return;
      }
      busy = true;
      try {
        await call('create_album', { name: name.trim(), ...draft });
      } catch (e) {
        error = explain(e);
        return;
      } finally {
        busy = false;
      }
    }
    apply(draft);
    close();
  }
</script>

<Modal
  title="Timeline filters"
  close={() => {
    if (!busy) close();
  }}
>
  <form class="modal-body filter-form" on:submit|preventDefault={submit}>
    <header class="modal-heading"
      ><h2>Timeline filters</h2><button
        class="text-btn"
        type="button"
        on:click={() => (draft = emptyRule())}>Clear filters</button
      ></header
    >
    <fieldset
      ><legend>People</legend>
      <label class="mode-label"
        >Include photos with <select bind:value={draft.peopleMode}
          ><option value="any">Any selected person</option><option value="all"
            >All selected people together</option
          ></select
        ></label
      >
      {#if people.length > 8}<input
          type="search"
          aria-label="Find people"
          bind:value={personSearch}
          placeholder="Find a person"
        />{/if}
      <div class="filter-choices"
        >{#each people.filter((p) => p.name
            .toLowerCase()
            .includes(personSearch.toLowerCase())) as p}
          <label
            ><input
              type="checkbox"
              checked={draft.personIds.includes(p.id)}
              on:change={() => person(p.id)}
            />{p.name}</label
          >
        {:else}<small>{loading ? 'Loading people…' : 'No matching named people'}</small>{/each}</div
      >
    </fieldset>
    <fieldset
      ><legend>Tags</legend>
      {#if tags.length > 12}<input
          type="search"
          aria-label="Find tags"
          bind:value={tagSearch}
          placeholder="Find a tag"
        />{/if}
      <div class="filter-choices"
        >{#each tags.filter((t) => t.name.toLowerCase().includes(tagSearch.toLowerCase())) as t}
          <label
            ><input
              type="checkbox"
              checked={draft.tags.includes(t.name)}
              on:change={() => tag(t.name)}
            />{t.name}</label
          >
        {:else}<small>{loading ? 'Loading tags…' : 'No matching tags'}</small>{/each}</div
      >
    </fieldset>
    <div class="date-pair"
      ><label>From<input type="date" bind:value={draft.dateFrom} /></label><label
        >Until<input type="date" bind:value={draft.dateTo} /></label
      ></div
    >
    <label><input type="checkbox" bind:checked={save} /> Save these rules as a smart album</label>
    {#if save}<label class="form-field"
        >Album name<input required maxlength="200" bind:value={name} /></label
      >{/if}
    {#if error}<p class="form-error" role="alert">{error}</p>{/if}
    <div class="modal-actions"
      ><button type="button" class="soft-btn" on:click={close} disabled={busy}>Cancel</button
      ><button class="primary-btn" type="submit" disabled={busy}
        >{save ? 'Save album and apply' : 'Apply filters'}</button
      ></div
    >
  </form>
</Modal>

<style>
  .filter-form {
    display: grid;
    gap: 16px;
    max-height: 84vh;
    overflow: auto;
  }
  fieldset {
    margin: 0;
    min-width: 0;
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 10px 13px;
  }
  legend {
    font-weight: 650;
    padding: 0 5px;
  }
  .filter-choices {
    display: flex;
    flex-wrap: wrap;
    gap: 7px 12px;
    max-height: 135px;
    overflow: auto;
    margin: 7px 0 2px;
  }
  .filter-choices label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .filter-choices input {
    margin: 0;
  }
  .mode-label,
  .date-pair {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .date-pair > label {
    display: grid;
    gap: 3px;
    flex: 1;
  }
  input:not([type='checkbox']),
  select {
    border: 1px solid var(--line);
    border-radius: 5px;
    padding: 5px 7px;
    background: var(--paper);
    color: var(--ink);
    min-width: 0;
  }
  input[type='checkbox'] {
    accent-color: var(--green);
  }
</style>
