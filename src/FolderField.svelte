<script lang="ts">
  import { chooseFolder, explain } from './api';
  export let label: string;
  export let value = '';
  export let disabled = false;
  let error = '';
  async function browse() {
    try {
      const path = await chooseFolder();
      if (path) value = path;
      error = '';
    } catch (e) {
      error = explain(e);
    }
  }
</script>

<label class="form-field"
  >{label}<span class="path-pick"
    ><input
      aria-label={label}
      bind:value
      {disabled}
      placeholder="Choose or paste a folder"
    /><button type="button" class="soft-btn" {disabled} on:click={browse}>Browse…</button></span
  ></label
>
{#if error}<p class="form-error" role="alert">{error}</p>{/if}
