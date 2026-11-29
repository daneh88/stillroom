<script lang="ts">
  import { call, explain } from './api';
  import { preference, setTheme, type Theme } from './theme';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  import Transfer from './Transfer.svelte';
  import Segmented from './Segmented.svelte';
  export let close: () => void;
  export let revision: number;
  export let restored: () => void;
  let theme = preference(),
    error = '',
    busy = false;
  let ocr:
    | { enabled: boolean; total: number; done: number; errors: number; problem: string }
    | undefined;
  const themes: { value: Theme; label: string }[] = [
    { value: 'system', label: 'Follow Windows' },
    { value: 'light', label: 'Light' },
    { value: 'dark', label: 'Dark' },
  ];
  function choose(value: Theme) {
    theme = value;
    setTheme(value);
  }
  async function read(r: number) {
    try {
      ocr = await call('ocr_status');
    } catch (e) {
      error = explain(e);
    }
  }
  $: void read(revision);
  async function configure(value: boolean) {
    busy = true;
    error = '';
    try {
      await call('ocr_configure', { enabled: value });
      await read(revision);
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
</script>

<Modal title="Settings" {close}
  ><div class="modal-body settings-form">
    <header class="modal-heading"
      ><h2>Settings</h2><button class="circle-btn" aria-label="Close settings" on:click={close}
        ><Icon name="close" size={16} /></button
      ></header
    >
    <fieldset
      ><legend>Appearance</legend><Segmented
        label="Appearance"
        value={theme}
        options={themes}
        change={(value) => choose(value as Theme)}
      /></fieldset
    >
    <fieldset
      ><legend>Text inside photos</legend>
      <label class="switch-label"
        ><input
          class="switch"
          type="checkbox"
          disabled={busy || !ocr}
          checked={ocr?.enabled ?? false}
          on:change={(e) => configure(e.currentTarget.checked)}
        /> Index text for search</label
      >
      <p
        >Read signs, screenshots and documents locally using your Windows OCR language. New photos
        are indexed after import.</p
      >
      {#if ocr?.enabled}<small role="status"
          >{ocr.done.toLocaleString('en-GB')} of {ocr.total.toLocaleString('en-GB')} distinct images
          checked{ocr.errors ? ' · ' + ocr.errors + ' unreadable' : ''}</small
        >{/if}
      {#if ocr?.problem || ocr?.errors}<p>{ocr.problem || 'Some files could not be read.'}</p
        ><button class="soft-btn" on:click={() => configure(true)}>Retry text indexing</button>{/if}
    </fieldset>
    <fieldset><legend>Library backup and restore</legend><Transfer {restored} /></fieldset>
    <fieldset
      ><legend>About</legend>
      <p
        >Stillroom {__APP_VERSION__} is free software under the GNU General Public License, version 3
        or later. It comes with no warranty. Source code: github.com/daneh88/stillroom</p
      >
      <p
        >Place names from GeoNames (CC BY 4.0). Map outlines from Natural Earth. Face models from
        OpenCV Zoo, visual tags from Microsoft's TinyCLIP. The full licence texts are in the
        Stillroom installation folder.</p
      ></fieldset
    >
    {#if error}<p class="form-error" role="alert">{error}</p>{/if}
  </div></Modal
>
