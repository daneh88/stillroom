<script lang="ts">
  import { onMount } from 'svelte';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  import { call, countLabel, formatBytes, num, explain, type Photo } from './api';
  interface Plan {
    token: string;
    count: number;
    bytes: number;
    groups: number;
    samples: { keeper: Photo; remove: Photo }[];
    protected: number;
  }
  interface Result {
    done: boolean;
    processed: number;
    total: number;
    recycled: number;
    skipped: number;
    bytes: number;
    errors: string[];
  }
  export let close: () => void;
  let plan: Plan | undefined,
    result: Result | undefined,
    busy = false,
    error = '',
    executing = false,
    stop = false,
    finished = false;
  async function prepare() {
    busy = true;
    error = '';
    try {
      plan = await call<Plan>('bulk_exact_preview');
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
  async function execute() {
    if (!plan || !plan.count || busy || executing || finished) return;
    executing = true;
    error = '';
    try {
      while (!stop) {
        const previous = result?.processed ?? 0;
        result = await call<Result>('bulk_exact_recycle', { token: plan.token, limit: 12 });
        if (result.done) break;
        if (result.processed <= previous)
          throw Error('The clean-up made no progress. Review the remaining copies again.');
      }
    } catch (e) {
      error = explain(e);
    } finally {
      executing = false;
      finished = true;
    }
  }
  onMount(prepare);
</script>

<Modal
  title="Review all exact copies"
  close={() => {
    if (!executing) close();
  }}
>
  <div class="modal-body">
    <header class="modal-heading"
      ><h2
        >{finished
          ? 'Exact-copy clean-up'
          : executing
            ? 'Recycling copies…'
            : 'Review exact copies'}</h2
      ><button class="circle-btn" aria-label="Close" disabled={executing} on:click={close}
        ><Icon name="close" size={16} /></button
      ></header
    >
    {#if busy}<p>Preparing the list of identical files…</p>
    {:else if finished || executing}
      {#if result}<p role="status"
          ><strong>{countLabel(result.recycled, 'file')} recycled</strong> · {formatBytes(
            result.bytes,
          )} · {num(result.skipped)} skipped</p
        >{/if}
      {#if executing}<progress
          aria-label="Exact-copy clean-up"
          max={plan?.count || 1}
          value={result?.processed || 0}
        ></progress><small>{num(result?.processed || 0)} of {num(plan?.count || 0)} checked</small>
      {:else if stop && !result?.done}<p
          >Stopped after the current batch. You can review any remaining copies.</p
        >{/if}
      {#if result?.errors.length}<details class="bulk-samples"
          ><summary>Skipped files and errors</summary><ul
            >{#each result.errors as issue}<li>{issue}</li>{/each}</ul
          ></details
        >{/if}
    {:else if plan}
      <p class="bulk-total"
        >{countLabel(plan.count, 'file')} <small>· {formatBytes(plan.bytes)}</small></p
      >
      {#if plan.count}
        <p
          >Move these files to the Windows Recycle Bin across {countLabel(plan.groups, 'group')} of identical
          photos. Visually similar photos stay in place.</p
        >
        <div class="keeper-rule"
          ><strong>Which copy stays?</strong><p
            >Files marked <b>Keep both</b> stay in place. Stillroom then prefers a copy in an organised
            library folder, followed by the earliest file added.</p
          ></div
        >
        {#if plan.samples.length}<details class="bulk-samples" open
            ><summary
              >{plan.samples.length < plan.count ? 'Sample file choices' : 'File choices'} ({plan
                .samples.length})</summary
            ><ul
              >{#each plan.samples as s}<li
                  ><small>Keep</small><code>{s.keeper.path}</code><small>Recycle</small><code
                    >{s.remove.path}</code
                  ></li
                >{/each}</ul
            ></details
          >{/if}
      {:else}<p>No eligible exact copies remain.</p>{/if}
      {#if plan.protected}<p class="help"
          >{countLabel(plan.protected, 'file')} protected by Keep both.</p
        >{/if}
    {/if}
    {#if error}<p class="form-error" role="alert">{error}</p>{/if}
    <div class="modal-actions">
      {#if executing}<button class="soft-btn" disabled={stop} on:click={() => (stop = true)}
          >{stop ? 'Stopping…' : 'Stop after this batch'}</button
        >
      {:else}<button class="soft-btn" on:click={close}
          >{finished || !plan?.count ? 'Close' : 'Cancel'}</button
        >{#if !finished && plan?.count}<button class="danger-btn" on:click={execute}
            ><Icon name="trash" size={15} />Recycle {countLabel(plan.count, 'file')}</button
          >{/if}{/if}
    </div>
  </div>
</Modal>
