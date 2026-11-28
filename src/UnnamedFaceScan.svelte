<script lang="ts">
  import { onDestroy, tick } from 'svelte';
  import {
    call,
    countLabel,
    explain,
    matchLabel,
    media,
    num,
    type Inspect,
    type Person,
  } from './api';
  import FaceSuggestions from './FaceSuggestions.svelte';
  import Icon from './Icon.svelte';

  export let people: Person[];
  export let inspect: Inspect;
  export let revision: number;
  export let back: () => void;
  type Tier = 'strong' | 'supported' | 'weaker';
  interface Result {
    scannedFaces: number;
    scannedPhotos: number;
    namedProfiles: number;
    strongTotal: number;
    weakerTotal: number;
    supportedTotal: number;
    people: { id: number; strongCount: number; weakerCount: number; supportedCount: number }[];
  }
  let result: Result | undefined,
    busy = false,
    queued = false,
    alive = true,
    error = '';
  let tier: Tier = 'strong',
    reviewId = 0;
  let heading: HTMLHeadingElement;
  $: named = new Map(people.filter((p) => p.name).map((p) => [p.id, p]));
  $: reviewing = named.get(reviewId);
  function checkPerson(available: Map<number, Person>) {
    if (reviewId && !available.has(reviewId)) reviewId = 0;
  }
  $: checkPerson(named);
  $: rows = (result?.people ?? [])
    .map((item) => ({
      person: named.get(item.id),
      count:
        item[
          tier === 'strong'
            ? 'strongCount'
            : tier === 'supported'
              ? 'supportedCount'
              : 'weakerCount'
        ],
    }))
    .filter((row): row is { person: Person; count: number } => !!row.person && row.count > 0)
    .sort((a, b) => b.count - a.count || a.person.name.localeCompare(b.person.name));

  async function scan() {
    queued = true;
    if (busy) return;
    busy = true;
    error = '';
    try {
      while (alive && queued && !reviewId) {
        queued = false;
        const next = await call<Result>('rescan_unnamed_faces');
        if (alive) {
          result = next;
          error = '';
        }
      }
    } catch (e) {
      if (alive) error = explain(e);
    } finally {
      busy = false;
    }
  }
  // Opening the results, coming back from review or a library change queues a
  // comparison. A revision during a comparison triggers just one follow-up.
  $: if (!reviewId && revision >= 0) void scan();
  function review(id: number) {
    reviewId = id;
    window.scrollTo(0, 0);
  }
  async function returnToResults() {
    const previous = reviewId;
    reviewId = 0;
    await tick();
    if (alive) {
      const button = document.querySelector<HTMLButtonElement>(
        '[data-rescan-person="' + previous + '"]',
      );
      (button ?? heading)?.focus();
    }
  }
  onDestroy(() => {
    alive = false;
  });
</script>

{#if reviewing}
  {#key reviewing.id}<FaceSuggestions
      person={reviewing}
      {revision}
      {inspect}
      initialStrength={tier}
      fromRescan
      back={returnToResults}
    />{/key}
{:else}
  <section data-rescan-results>
    <button class="back-link" on:click={back}><Icon name="back" size={15} />All people</button>
    <header class="page-head scan-head"
      ><div
        ><h1 bind:this={heading} tabindex="-1">Unnamed face matches</h1><p
          >Review unnamed faces that resemble people you’ve already named.</p
        ></div
      >
      <button class="soft-btn" data-repeat-rescan disabled={busy} on:click={scan}
        ><Icon name="refresh" size={15} />{busy ? 'Scanning…' : 'Scan again'}</button
      >
    </header>
    {#if error}<div class="form-error" role="alert"
        >{error} <button class="text-btn" disabled={busy} on:click={scan}>Try again</button></div
      >
    {:else if !result}<p class="loading" role="status"
        >Comparing unnamed faces with your named people…</p
      >
    {:else}
      <p class="scan-summary" data-rescan-summary role="status">
        {#if busy}Updating matches…
        {:else if result.namedProfiles && result.scannedFaces}Compared {countLabel(
            result.scannedFaces,
            'unnamed face',
          )} across {countLabel(result.scannedPhotos, 'photo')} with {num(result.namedProfiles)} named
          {result.namedProfiles === 1 ? 'person' : 'people'}.
        {:else if !result.namedProfiles}Name a group with a recognised face to start finding
          matches.
        {:else}There are no unnamed faces available to compare.{/if}
      </p>
      {#if result.scannedFaces && result.namedProfiles}
        <div class="tabs scan-tabs" role="group" aria-label="Match strength">
          <button
            data-rescan-tier="strong"
            class:active={tier === 'strong'}
            aria-pressed={tier === 'strong'}
            on:click={() => (tier = 'strong')}
            >Strong matches <span>{num(result.strongTotal)}</span></button
          >
          <button
            data-rescan-tier="supported"
            class:active={tier === 'supported'}
            aria-pressed={tier === 'supported'}
            on:click={() => (tier = 'supported')}
            >Supported by examples <span>{num(result.supportedTotal)}</span></button
          >
          <button
            data-rescan-tier="weaker"
            class:active={tier === 'weaker'}
            aria-pressed={tier === 'weaker'}
            on:click={() => (tier = 'weaker')}
            >All weaker matches <span>{num(result.weakerTotal)}</span></button
          >
        </div>
        {#if rows.length}
          {#if tier === 'supported'}<p class="scan-summary"
              >These weaker matches resemble several tagged photos of the same person. Choose a name
              to compare them.</p
            >{/if}
          <div class="scan-people">
            {#each rows as row (row.person.id)}
              <button
                data-rescan-person={row.person.id}
                aria-label={'Review ' + tier + ' matches for ' + row.person.name}
                on:click={() => review(row.person.id)}
              >
                <img src={media('face', row.person.faceId)} alt="" loading="lazy" /><span
                  ><strong>{row.person.name}</strong><small>{matchLabel(row.count)}</small></span
                ><Icon name="next" size={15} />
              </button>
            {/each}
          </div>
        {:else}
          <div class="empty-small"
            ><span class="empty-icon"><Icon name="search" size={26} /></span>
            <h2
              >{tier === 'supported'
                ? 'No matches supported by examples'
                : 'No ' + tier + ' matches'}</h2
            >
            {#if tier === 'strong' && result.supportedTotal}
              <p
                >{matchLabel(result.supportedTotal)}
                {result.supportedTotal === 1 ? 'resembles' : 'resemble'} several tagged photos of the
                same person.</p
              >
              <button class="soft-btn" data-open-supported on:click={() => (tier = 'supported')}
                >View matches supported by examples</button
              >
            {:else if tier !== 'weaker' && result.weakerTotal}<p
                >Open All weaker matches to review other possible faces.</p
              >
            {:else if !result.strongTotal && !result.weakerTotal}<p
                >New photos or more confirmed examples can bring up other matches.</p
              >{/if}
          </div>
        {/if}
      {/if}
    {/if}
  </section>
{/if}

<style>
  .scan-head {
    flex-wrap: wrap;
  }
  .scan-summary {
    color: var(--muted);
    margin-bottom: 15px;
  }
  .scan-tabs {
    flex-wrap: wrap;
  }
  .scan-people {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr));
    gap: 12px;
  }
  .scan-people button {
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--soft);
    padding: 10px;
    display: flex;
    align-items: center;
    gap: 10px;
    text-align: left;
    min-width: 0;
    color: var(--ink);
  }
  .scan-people button:hover {
    border-color: var(--accent);
  }
  .scan-people button > span {
    flex: 1;
    min-width: 0;
  }
  .scan-people strong,
  .scan-people small {
    display: block;
    overflow-wrap: anywhere;
  }
  .scan-people img {
    width: 46px;
    height: 46px;
    object-fit: cover;
    border-radius: 6px;
  }
</style>
