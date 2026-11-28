<script lang="ts">
  import { onDestroy } from 'svelte';
  import {
    call,
    media,
    dayLabel,
    num,
    countLabel,
    type Photo,
    type Page,
    type Inspect,
    type Warn,
  } from './api';
  import Icon from './Icon.svelte';
  export let query = '';
  export let folder = '';
  export let tag = '';
  export let person = 0;
  export let album = 0;
  export let picked: number[] = [];
  export let togglePhoto: ((id: number) => void) | undefined = undefined;
  export let revision = 0;
  export let order: 'newest' | 'oldest' = 'newest';
  export let dates = true;
  export let filenames = false;
  export let emptyTitle = 'No photos yet';
  export let emptyText = '';
  export let inspect: Inspect;
  export let warn: Warn;
  let photos: Photo[] = [],
    total = 0,
    limit = 60,
    pending = false,
    first = true,
    err = '',
    lastKey = '',
    serial = 0;
  let timer: ReturnType<typeof setTimeout>;
  type Group = { date: string; items: Photo[] };
  function group(items: Photo[], byDay: boolean) {
    const list: Group[] = [];
    for (const p of items) {
      const date = byDay ? p.captured.slice(0, 10) : '';
      if (list.at(-1)?.date !== date) list.push({ date, items: [] });
      list[list.length - 1].items.push(p);
    }
    return list;
  }
  $: groups = group(photos, dates);
  function watch(q: string, f: string, p: number, o: string, t: string, a: number, r: number) {
    const key = JSON.stringify([q, f, p, o, t, a]);
    const reset = lastKey !== key;
    lastKey = key;
    if (reset) {
      limit = 60;
      photos = [];
      total = 0;
      first = true;
    }
    clearTimeout(timer);
    const request = ++serial;
    timer = setTimeout(() => load(request, q, f, p, o, t, a), reset && q ? 180 : 0);
  }
  async function load(
    request: number,
    q: string,
    f: string,
    p: number,
    o: string,
    t: string,
    a: number,
    append = false,
  ) {
    pending = true;
    try {
      const gathered: Photo[] = append ? [...photos] : [];
      let found = 0;
      do {
        const page = await call<Page<Photo>>('photos', {
          query: q,
          folder: f || undefined,
          person: p || undefined,
          tag: t || undefined,
          album: a || undefined,
          order: o,
          offset: gathered.length,
          limit: Math.min(60, limit - gathered.length),
        });
        if (request !== serial) return;
        found = page.total;
        gathered.push(...page.items);
        if (!page.items.length) break;
      } while (gathered.length < Math.min(limit, found));
      if (request === serial) {
        photos = gathered;
        total = found;
        err = '';
      }
    } catch (e) {
      if (request === serial) {
        err = String(e);
        warn(e);
      }
    } finally {
      if (request === serial) {
        pending = false;
        first = false;
      }
    }
  }
  function more() {
    limit += 60;
    load(++serial, query, folder, person, order, tag, album, true);
  }
  $: watch(query, folder, person, order, tag, album, revision);
  $: pickedSet = new Set(picked);
  onDestroy(() => {
    ++serial;
    clearTimeout(timer);
  });
</script>

{#if first}
  <div class="loading" aria-live="polite">Loading photos…</div>
{:else if photos.length === 0}
  <div class="empty-small"
    ><span class="empty-icon"><Icon name={query ? 'search' : 'photo'} size={25} /></span><h2
      >{err ? 'Photos unavailable' : emptyTitle}</h2
    >{#if emptyText}<p>{emptyText}</p>{/if}</div
  >
{:else}
  <div class="gallery" class:with-names={filenames}>
    {#if query}<p class="results-count">{countLabel(total, 'result')}</p>{/if}
    {#each groups as g (g.date)}
      <section class="day-group">
        {#if dates}<div class="group-heading"
            ><h2
              >{dayLabel(g.date, {
                weekday: 'long',
                day: 'numeric',
                month: 'long',
                year: 'numeric',
              })}</h2
            ></div
          >{/if}
        <div class="photo-row">
          {#each g.items as p (p.id)}
            <button
              class="photo-tile"
              style={'--ratio:' + Math.max(0.74, Math.min(1.95, p.width / Math.max(1, p.height)))}
              on:click={() => (togglePhoto ? togglePhoto(p.id) : inspect(p.id, photos))}
              title={p.name}
              aria-label={(togglePhoto ? 'Select ' : 'Open ') + p.name}
              aria-pressed={togglePhoto ? pickedSet.has(p.id) : undefined}
            >
              <span class="tile-img"
                ><img
                  src={media('thumb', p.id)}
                  alt={p.name}
                  loading="lazy"
                  decoding="async"
                />{#if togglePhoto}<span class="tile-choice" aria-hidden="true"
                    >{#if pickedSet.has(p.id)}<Icon name="check" size={13} />{/if}</span
                  >{/if}</span
              >
              {#if filenames}<span class="tile-name">{p.name}</span>{/if}
            </button>
          {/each}
        </div>
      </section>
    {/each}
  </div>
  {#if photos.length < total}<div class="more"
      ><button class="soft-btn" on:click={more} disabled={pending}>Show more photos</button><small
        >{num(photos.length)} of {num(total)}</small
      ></div
    >{/if}
{/if}
