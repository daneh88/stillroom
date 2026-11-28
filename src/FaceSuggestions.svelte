<script lang="ts">
  import { onDestroy, tick } from 'svelte';
  import {
    call,
    countLabel,
    matchLabel,
    num,
    dayLabel,
    explain,
    media,
    type Inspect,
    type Person,
  } from './api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';

  type Strength = 'strong' | 'supported' | 'weaker';
  interface Candidate {
    faceId: number;
    photoId: number;
    photoHash: string;
    sourcePersonId: number;
    name: string;
    captured: string;
    strength: Strength;
    supportingExamples?: { faceId: number; photoId: number }[];
  }
  interface Suggestions {
    items: Candidate[];
    total: number;
    exampleCount: number;
    strongTotal: number;
    weakerTotal: number;
    supportedTotal?: number;
  }
  interface Batch {
    id: number;
    token: string;
    count: number;
    conflicts: number;
  }
  type Decision =
    | 'confirm'
    | 'dismiss'
    | 'dismiss_photo'
    | 'undo_dismiss_photo'
    | 'ignore'
    | 'unignore';
  type UndoAction = {
    candidate: Candidate;
    decision: 'unignore' | 'undo_dismiss_photo';
    token?: string;
  };

  export let person: Person;
  export let revision: number;
  export let newFirst = false;
  export let initialStrength: Strength = 'strong';
  export let fromRescan = false;
  export let unseenCount = 0;
  export let inspect: Inspect;
  export let back: () => void;

  const batchSize = 16,
    maximum = 100;
  let limit = batchSize,
    offset = 0,
    result: Suggestions | undefined;
  let strength: Strength = initialStrength,
    loadedStrength: Strength | undefined;
  let reading = false,
    queued = false,
    alive = true,
    generation = 0;
  let saving: number | undefined, savingDecision: Decision | undefined;
  let readError = '',
    decisionError = '',
    notice = '';
  let lastUndo: UndoAction | undefined,
    countsPending = false;
  let batch: Batch | undefined,
    preparing = false,
    accepting = false;
  const seen = new Set<number>();
  $: busy = saving !== undefined || preparing || accepting;
  $: ranked = !newFirst || strength !== 'strong';
  $: supportedTotal =
    result?.supportedTotal ?? (loadedStrength === 'supported' ? result?.total : undefined);

  async function markShown(page: Suggestions, started: number) {
    await tick();
    if (!alive || result !== page || started !== generation) return;
    const faceIds = page.items.map((item) => item.faceId).filter((id) => !seen.has(id));
    if (faceIds.length) {
      await call('mark_match_suggestions_seen', { id: person.id, faceIds });
      for (const id of faceIds) seen.add(id);
    }
  }

  async function refresh() {
    queued = true;
    if (reading || saving !== undefined || accepting) return;
    reading = true;
    try {
      while (alive && queued && saving === undefined && !accepting) {
        queued = false;
        const started = generation;
        try {
          const order =
            newFirst && strength === 'strong'
              ? {
                  newFirst: true,
                  retainFaceIds:
                    loadedStrength === strength ? result?.items.map((item) => item.faceId) : [],
                }
              : {};
          const next = await call<Suggestions>('face_suggestions', {
            id: person.id,
            limit,
            offset,
            strength,
            ...order,
          });
          if (alive && started === generation) {
            if (offset && offset >= next.total) {
              offset = next.total ? Math.floor((next.total - 1) / batchSize) * batchSize : 0;
              queued = true;
              continue;
            }
            result = next;
            loadedStrength = strength;
            countsPending = false;
            readError = '';
            if (strength === 'strong') await markShown(next, started);
          }
        } catch (reason) {
          if (alive && started === generation) readError = explain(reason);
        }
      }
    } finally {
      reading = false;
    }
  }
  // A revision arriving during a read schedules a follow-up without discarding
  // the first usable result. A completed decision invalidates older reads.
  $: if (revision >= 0 && limit > 0) void refresh();
  function selectStrength(next: Strength) {
    if (strength === next || busy || batch) return;
    generation++;
    strength = next;
    offset = 0;
    limit = batchSize;
    readError = '';
    void refresh();
  }
  function movePage(next: number) {
    if (busy || reading || batch) return;
    generation++;
    offset = next;
    result = undefined;
    readError = '';
    window.scrollTo(0, 0);
    void refresh();
  }
  function nextUnseen() {
    generation++;
    result = undefined;
    limit = batchSize;
    window.scrollTo(0, 0);
    void refresh();
  }

  async function review(candidate: Candidate, decision: Decision, undoToken?: string) {
    if (saving !== undefined || preparing || batch || accepting) return;
    saving = candidate.faceId;
    savingDecision = decision;
    generation++;
    decisionError = '';
    try {
      const photoDecision = decision === 'dismiss_photo' || decision === 'undo_dismiss_photo';
      const receipt = await call<{ ok: true; undoToken?: string }>('review_face_suggestion', {
        id: person.id,
        faceId: candidate.faceId,
        sourcePersonId: candidate.sourcePersonId,
        decision,
        photoHash: photoDecision ? candidate.photoHash : undefined,
        undoToken,
      });
      if (!alive) return;
      // The same photo can have candidates on other pages or in the other tier.
      // Keep the remaining cards usable while the worker recalculates both totals.
      countsPending = true;
      if (result && decision !== 'unignore' && decision !== 'undo_dismiss_photo') {
        const items = result.items.filter((item) =>
          decision === 'dismiss_photo'
            ? item.photoHash !== candidate.photoHash
            : item.faceId !== candidate.faceId,
        );
        result = { ...result, items };
      }
      lastUndo = undefined;
      if (decision === 'ignore') {
        lastUndo = { candidate, decision: 'unignore' };
        notice = 'This face is now ignored in suggestions for everyone.';
      } else if (decision === 'dismiss_photo') {
        if (receipt.undoToken)
          lastUndo = { candidate, decision: 'undo_dismiss_photo', token: receipt.undoToken };
        notice = 'This photo is dismissed for ' + person.name + '.';
      } else if (decision === 'undo_dismiss_photo')
        notice = 'This photo can be suggested for ' + person.name + ' again.';
      else if (decision === 'unignore') notice = 'This face can appear in suggestions again.';
      else
        notice =
          (decision === 'confirm' ? 'Confirmed the face in ' : 'Dismissed the face in ') +
          candidate.name +
          '.';
    } catch (reason) {
      if (alive) decisionError = explain(reason);
    } finally {
      saving = undefined;
      savingDecision = undefined;
      if (alive) void refresh();
    }
  }
  async function prepareBatch() {
    if (strength !== 'strong' || preparing || batch || saving !== undefined || accepting) return;
    preparing = true;
    decisionError = '';
    try {
      const preview = await call<Batch>('preview_match_batch', { id: person.id });
      if (alive) batch = preview;
    } catch (reason) {
      if (alive) decisionError = explain(reason);
    } finally {
      preparing = false;
    }
  }
  function cancelBatch() {
    if (!accepting) batch = undefined;
  }
  async function acceptBatch() {
    if (!batch || !batch.count || accepting) return;
    accepting = true;
    generation++;
    const preview = batch;
    try {
      const receipt = await call<{ accepted: number; skipped: number }>('accept_match_batch', {
        id: person.id,
        token: preview.token,
      });
      if (!alive) return;
      lastUndo = undefined;
      notice = 'Accepted ' + matchLabel(receipt.accepted) + ' for ' + person.name + '.';
      if (receipt.skipped)
        notice +=
          ' ' +
          countLabel(receipt.skipped, 'suggestion') +
          (receipt.skipped === 1 ? ' was' : ' were') +
          ' skipped because the library changed.';
      if (preview.conflicts) notice += ' Review the remaining faces individually.';
    } catch (reason) {
      if (alive) decisionError = explain(reason);
    } finally {
      batch = undefined;
      accepting = false;
      if (alive) void refresh();
    }
  }
  onDestroy(() => {
    alive = false;
  });
</script>

<section class="match-page" data-face-suggestions>
  <button
    class="back-link"
    data-back-to-rescan={fromRescan ? '' : undefined}
    aria-label={fromRescan ? 'Back to rescan results' : 'Back to ' + person.name}
    on:click={back}
    ><Icon name="back" size={15} />{fromRescan ? 'Rescan results' : person.name}</button
  >
  <header class="page-head match-heading">
    <div><h1>Possible matches</h1><p>Choose the faces you recognise as {person.name}.</p></div>
    <div class="match-person"
      ><img src={media('face', person.faceId)} alt="" /><div
        ><strong>{person.name}</strong>{#if result}<small
            >{countLabel(result.exampleCount, 'reference face')}</small
          >{/if}</div
      ></div
    >
  </header>
  <div class="tabs strength-tabs" role="group" aria-label="Match strength">
    <button
      data-strength-filter="strong"
      class:active={strength === 'strong'}
      aria-pressed={strength === 'strong'}
      disabled={busy}
      on:click={() => selectStrength('strong')}
      >Strong matches {#if result && !countsPending}<span>{num(result.strongTotal)}</span
        >{/if}</button
    >
    <button
      data-strength-filter="supported"
      class:active={strength === 'supported'}
      aria-pressed={strength === 'supported'}
      disabled={busy}
      on:click={() => selectStrength('supported')}
      >Supported by examples {#if supportedTotal !== undefined && !countsPending}<span
          >{num(supportedTotal)}</span
        >{/if}</button
    >
    <button
      data-strength-filter="weaker"
      class:active={strength === 'weaker'}
      aria-pressed={strength === 'weaker'}
      disabled={busy}
      on:click={() => selectStrength('weaker')}
      >All weaker matches {#if result && !countsPending}<span>{num(result.weakerTotal)}</span
        >{/if}</button
    >
  </div>
  {#if readError}<div class="match-error" role="alert"
      ><span>{readError}</span><button class="soft-btn" disabled={reading} on:click={refresh}
        >Try again</button
      ></div
    >{/if}
  {#if decisionError}<p class="form-error" role="alert">{decisionError}</p>{/if}
  <div class="match-status" role="status"
    >{notice}{#if lastUndo}<button
        class="text-btn"
        data-undo-ignore={lastUndo.decision === 'unignore' ? '' : undefined}
        data-undo-dismiss-photo={lastUndo.decision === 'undo_dismiss_photo' ? '' : undefined}
        disabled={busy}
        on:click={() => lastUndo && review(lastUndo.candidate, lastUndo.decision, lastUndo.token)}
        >Undo</button
      >{/if}</div
  >
  {#if !result || loadedStrength !== strength || (countsPending && !result.items.length)}
    {#if !readError}<p class="loading" role="status">Finding possible matches…</p>{/if}
  {:else if result.total === 0}
    <div class="empty-small match-empty"
      ><Icon name="search" size={25} />
      {#if !result.strongTotal && !result.weakerTotal}<h2>No suggestions right now</h2><p
          >New imports or more examples of {person.name} can bring up other matches.</p
        >
      {:else if strength === 'strong'}<h2>No strong matches right now</h2>
        {#if result.weakerTotal && result.exampleCount >= 3 && supportedTotal !== 0}
          <p>Look for weaker matches that resemble several tagged photos of {person.name}.</p>
          <button class="soft-btn" data-open-supported on:click={() => selectStrength('supported')}
            >View matches supported by examples</button
          >
        {:else}<p>Open All weaker matches to review other possible photos of {person.name}.</p>{/if}
      {:else if strength === 'supported'}<h2>No matches supported by examples</h2><p
          >These suggestions need similar faces in at least three separate tagged photos.</p
        >
      {:else}<h2>No weaker matches right now</h2>{/if}
    </div>
  {:else}
    <div class="group-heading match-tools"
      ><h2>{countsPending ? 'Suggestions' : countLabel(result.total, 'suggestion')}</h2>
      {#if strength === 'strong'}<button
          class="primary-btn"
          data-accept-all
          disabled={busy || countsPending}
          on:click={prepareBatch}
          ><Icon name="check" size={15} />{preparing
            ? 'Checking matches…'
            : 'Accept all strong matches'}</button
        >{/if}
    </div>
    {#if strength === 'supported'}<p class="support-help"
        >These weaker matches resemble several tagged photos of {person.name}. Compare the examples
        before confirming each face.</p
      >{/if}
    <div class="match-grid">
      {#each result.items as candidate (candidate.faceId)}
        <article
          class="match-card"
          data-face-id={candidate.faceId}
          data-photo-id={candidate.photoId}
          data-strength={candidate.strength}
        >
          <button
            class="match-picture"
            on:click={() => inspect(candidate.photoId)}
            aria-label={'Open full photo ' + candidate.name}
            title="Open full photo"
          >
            <img
              src={media('face', candidate.faceId)}
              alt="Suggested face"
              loading="lazy"
              decoding="async"
            />
            <span><Icon name="zoom" size={15} /></span>
          </button>
          <div class="match-card-body">
            <strong title={candidate.name}>{candidate.name}</strong><small
              >{dayLabel(candidate.captured)}</small
            >
            {#if strength === 'supported' && candidate.supportingExamples?.length}
              <div
                class="support-examples"
                data-support-examples
                role="group"
                aria-label={'Tagged examples of ' + person.name}
              >
                <small>Tagged examples</small>
                <div
                  >{#each candidate.supportingExamples as example, i (example.faceId)}
                    <button
                      data-reference-face={example.faceId}
                      data-reference-photo={example.photoId}
                      aria-label={'Open tagged photo ' + (i + 1) + ' of ' + person.name}
                      title="Open tagged photo"
                      on:click={() => inspect(example.photoId)}
                      ><img
                        src={media('face', example.faceId)}
                        alt=""
                        loading="lazy"
                        decoding="async"
                      /></button
                    >
                  {/each}</div
                >
              </div>
            {/if}
            <div class="match-actions">
              <button
                class="primary-btn"
                disabled={busy}
                on:click={() => review(candidate, 'confirm')}
                ><Icon name="check" size={14} />{saving === candidate.faceId &&
                savingDecision === 'confirm'
                  ? 'Saving…'
                  : 'Confirm'}</button
              >
              <button
                class="soft-btn"
                data-dismiss-face
                title={'Dismiss only this face for ' + person.name}
                disabled={busy}
                on:click={() => review(candidate, 'dismiss')}
                >{saving === candidate.faceId && savingDecision === 'dismiss'
                  ? 'Saving…'
                  : 'Dismiss face'}</button
              >
            </div>
            <div class="secondary-actions"
              ><button
                class="text-btn"
                data-dismiss-photo
                title={'Skip every face in this photo and its exact copies for ' + person.name}
                disabled={busy}
                on:click={() => review(candidate, 'dismiss_photo')}
                >{saving === candidate.faceId && savingDecision === 'dismiss_photo'
                  ? 'Dismissing…'
                  : 'Dismiss photo'}</button
              >
              <button
                class="text-btn"
                data-ignore-face
                title="Hide this face from suggestions for everyone"
                disabled={busy}
                on:click={() => review(candidate, 'ignore')}
                >{saving === candidate.faceId && savingDecision === 'ignore'
                  ? 'Ignoring…'
                  : 'Ignore this face'}</button
              ></div
            >
          </div>
        </article>
      {/each}
    </div>
    {#if !countsPending && ranked && result.total > batchSize}
      <div class="more"
        ><small
          >{num(offset + 1)}–{num(offset + result.items.length)} of {num(result.total)} suggestions</small
        >
        <div class="button-row">
          <button
            class="soft-btn"
            data-match-prev
            disabled={busy || reading || offset === 0}
            on:click={() => movePage(Math.max(0, offset - batchSize))}
            ><Icon name="prev" size={15} />Previous</button
          >
          <button
            class="soft-btn"
            data-match-next
            disabled={busy || reading || offset + result.items.length >= result.total}
            on:click={() => movePage(offset + batchSize)}>Next<Icon name="next" size={15} /></button
          >
        </div>
      </div>
    {:else if !countsPending && !ranked && result.total > result.items.length}
      <div class="more"
        ><small>Showing {result.items.length} of {result.total} suggestions.</small>
        {#if limit < maximum}<button
            class="soft-btn"
            disabled={reading || busy}
            on:click={() => (limit = Math.min(maximum, limit + batchSize))}
            >Show more suggestions</button
          >
        {:else if strength === 'strong' && newFirst && unseenCount > 0}<button
            class="soft-btn"
            disabled={reading || busy}
            on:click={nextUnseen}>Show next unseen suggestions</button
          >
        {:else}<small>Review faces to bring more suggestions into view.</small>{/if}
      </div>
    {/if}
  {/if}
</section>
{#if batch}
  <Modal title="Accept suggested matches" close={cancelBatch}>
    <div class="modal-body">
      <header class="modal-heading"
        ><h2
          >{batch.count
            ? 'Accept ' + matchLabel(batch.count) + '?'
            : 'Review these faces individually'}</h2
        ></header
      >
      {#if batch.count}<p
          >Assign <strong>{matchLabel(batch.count)}</strong> to <strong>{person.name}</strong>. This
          includes eligible strong matches across all pages. Each accepted face becomes an example
          for future matches.</p
        >{/if}
      {#if batch.conflicts}<p
          >{countLabel(batch.conflicts, 'suggested face')}
          {batch.conflicts === 1 ? 'shares a photo' : 'appear in photos'} with another possible match
          for {person.name}. Choose the correct face in each photo individually.</p
        >
      {:else if !batch.count}<p>There are no remaining suggestions for {person.name}.</p>{/if}
      <div class="modal-actions">
        <button class="soft-btn" disabled={accepting} on:click={cancelBatch}
          >{batch.count ? 'Cancel' : 'Back to matches'}</button
        >
        {#if batch.count}<button
            class="primary-btn"
            data-confirm-match-batch
            disabled={accepting}
            on:click={acceptBatch}
            >{accepting ? 'Accepting…' : 'Accept ' + matchLabel(batch.count)}</button
          >{/if}
      </div>
    </div>
  </Modal>
{/if}

<style>
  .match-heading {
    flex-wrap: wrap;
    gap: 12px 24px;
  }
  .match-tools {
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .match-heading > div:first-child {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .match-person {
    display: flex;
    align-items: center;
    gap: 10px;
    max-width: 100%;
    padding: 7px 12px 7px 7px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--soft);
  }
  .match-person img {
    width: 42px;
    height: 42px;
    border-radius: 6px;
    object-fit: cover;
  }
  .match-person strong,
  .match-person small {
    display: block;
    overflow-wrap: anywhere;
  }
  .strength-tabs button:disabled {
    cursor: wait;
  }
  .strength-tabs {
    flex-wrap: wrap;
  }
  .support-help {
    margin: 0 0 14px;
    color: var(--muted);
  }
  .support-examples {
    margin-top: 12px;
  }
  .support-examples > div {
    display: flex;
    gap: 6px;
    margin-top: 4px;
  }
  .support-examples button {
    border: 1px solid var(--line);
    padding: 0;
    background: var(--soft);
    border-radius: 5px;
    cursor: zoom-in;
  }
  .support-examples img {
    display: block;
    width: 44px;
    height: 44px;
    object-fit: cover;
    border-radius: 4px;
  }
  .match-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(202px, 100%), 1fr));
    gap: 18px;
  }
  .match-card {
    min-width: 0;
    overflow: hidden;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--raised);
  }
  .match-picture {
    width: 100%;
    height: clamp(130px, 17vh, 190px);
    position: relative;
    display: grid;
    place-items: center;
    background: var(--panel);
    border: 0;
    padding: 9px;
    cursor: zoom-in;
  }
  .match-picture img {
    height: 100%;
    max-width: 100%;
    min-height: 0;
    aspect-ratio: 1;
    object-fit: contain;
    border-radius: 4px;
  }
  .match-picture span {
    position: absolute;
    right: 8px;
    bottom: 8px;
    display: grid;
    place-items: center;
    width: 27px;
    height: 27px;
    border-radius: 50%;
    background: var(--paper);
    color: var(--accent-ink);
    box-shadow: 0 1px 3px #24352624;
  }
  .match-picture:focus-visible {
    outline-offset: -3px;
  }
  .match-card-body {
    padding: 13px;
  }
  .match-card-body > strong {
    display: block;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .match-card-body > small {
    display: block;
    margin-top: 3px;
  }
  .match-actions {
    display: flex;
    gap: 7px;
    flex-wrap: wrap;
    margin-top: 12px;
  }
  .match-actions button {
    min-height: 32px;
    padding: 5px 10px;
  }
  .secondary-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0 12px;
    margin-top: 3px;
  }
  .secondary-actions button {
    min-height: 32px;
    padding: 4px 0;
    color: var(--muted);
  }
  .match-status:empty {
    margin: 0;
    padding: 0;
  }
  .match-status:not(:empty) {
    margin: 0 0 16px;
    color: var(--accent-ink);
    font-size: var(--fs-body);
  }
  .match-status button {
    margin-left: 8px;
    text-decoration: underline;
  }
  .match-empty {
    margin-top: 18px;
  }
  .match-empty :global(svg) {
    color: var(--accent-ink);
  }
  .match-error {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 10px 12px;
    border-radius: 6px;
    background: var(--danger-bg);
    color: var(--danger-ink);
  }
</style>
