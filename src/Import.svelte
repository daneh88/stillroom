<script lang="ts">
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  import PhoneImport from './PhoneImport.svelte';
  import { call, chooseFolder, explain } from './api';
  export let close: () => void;
  export let complete: () => void;
  let phone = false;
  let mode: 'index' | 'copy' = 'index',
    source = '',
    destination = '',
    error = '',
    busy = false,
    choosing = false;
  async function pick(which: 'source' | 'destination') {
    choosing = true;
    error = '';
    try {
      const path = await chooseFolder();
      if (path) {
        if (which === 'source') source = path;
        else destination = path;
      }
    } catch (e) {
      error = explain(e);
    } finally {
      choosing = false;
    }
  }
  async function submit() {
    if (busy || choosing) return;
    error = '';
    busy = true;
    try {
      await call('import', {
        mode,
        path: source.trim(),
        destination: mode === 'copy' ? destination.trim() : undefined,
      });
      complete();
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
</script>

<Modal
  title="Import photos"
  close={() => {
    if (!busy && !choosing) close();
  }}
>
  {#if phone}<PhoneImport back={() => (phone = false)} {close} />
  {:else}
    <form class="modal-body" on:submit|preventDefault={submit}>
      <header class="modal-heading"
        ><h2>Import photos</h2><button
          type="button"
          class="circle-btn"
          aria-label="Close"
          disabled={busy || choosing}
          on:click={close}><Icon name="close" size={17} /></button
        ></header
      >
      <div class="import-choices"
        ><button
          type="button"
          aria-pressed={mode === 'index'}
          class:selected={mode === 'index'}
          on:click={() => (mode = 'index')}
          ><span class="radio"
            >{#if mode === 'index'}<Icon name="check" size={12} />{/if}</span
          ><span
            ><strong>Index in place</strong><small
              >Browse the photos in their existing folders.</small
            ></span
          ></button
        >
        <button
          type="button"
          aria-pressed={mode === 'copy'}
          class:selected={mode === 'copy'}
          on:click={() => (mode = 'copy')}
          ><span class="radio"
            >{#if mode === 'copy'}<Icon name="check" size={12} />{/if}</span
          ><span
            ><strong>Create dated folders</strong><small
              >Copy originals into year, month and day folders.</small
            ></span
          ></button
        ></div
      >
      <label class="form-field"
        >Source folder<span class="path-pick"
          ><input
            bind:value={source}
            name="source"
            required
            placeholder="Choose or enter a folder path"
            autocomplete="off"
            spellcheck="false"
          /><button
            type="button"
            class="soft-btn"
            disabled={choosing || busy}
            on:click={() => pick('source')}>Browse…</button
          ></span
        ></label
      >
      {#if mode === 'copy'}<label class="form-field"
          >Destination folder<span class="path-pick"
            ><input
              bind:value={destination}
              name="destination"
              required
              placeholder="Choose the library location"
              autocomplete="off"
              spellcheck="false"
            /><button
              type="button"
              class="soft-btn"
              disabled={choosing || busy}
              on:click={() => pick('destination')}>Browse…</button
            ></span
          ></label
        ><p class="help">Originals stay in the source folder. Copies are verified after import.</p
        >{/if}
      {#if error}<p class="form-error" role="alert">{error}</p>{/if}
      <div class="modal-actions"
        ><button type="button" class="text-btn phone-open" on:click={() => (phone = true)}
          >From phone</button
        ><button type="button" class="soft-btn" disabled={busy || choosing} on:click={close}
          >Cancel</button
        ><button
          class="primary-btn"
          type="submit"
          disabled={busy || choosing || !source.trim() || (mode === 'copy' && !destination.trim())}
          >{busy ? 'Starting…' : mode === 'copy' ? 'Copy and index' : 'Index folder'}</button
        ></div
      >
    </form>
  {/if}
</Modal>

<style>
  .phone-open {
    margin-right: auto;
  }
</style>
