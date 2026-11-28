<script lang="ts">
  import { onMount } from 'svelte';
  import { listen } from '@tauri-apps/api/event';
  import { call, chooseFolder, explain } from './api';
  import Icon from './Icon.svelte';
  export let back: () => void;
  export let close: () => void;
  type Session =
    | { active: false }
    | {
        active: true;
        urls: string[];
        code: string;
        destination: string;
        expires: number;
        received: number;
      };
  let session: Session = { active: false },
    destination = '',
    busy = false,
    ready = false,
    error = '';
  async function refresh() {
    try {
      session = await call<Session>('phone_status');
      ready = true;
    } catch (e) {
      error = explain(e);
    }
  }
  onMount(() => {
    let alive = true;
    const subscription = listen<{ domains: string[] }>('library-changed', (event) => {
      if (alive && event.payload.domains.includes('phone')) void refresh();
    });
    void subscription
      .then(() => {
        if (alive) void refresh();
      })
      .catch((e) => (error = explain(e)));
    return () => {
      alive = false;
      void subscription.then((stop) => stop()).catch(() => {});
    };
  });
  async function pick() {
    try {
      const folder = await chooseFolder();
      if (folder) destination = folder;
    } catch (e) {
      error = explain(e);
    }
  }
  async function change() {
    if (busy) return;
    busy = true;
    error = '';
    try {
      session = await call<Session>(session.active ? 'phone_stop' : 'phone_start', {
        path: destination.trim(),
      });
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
</script>

<div class="modal-body">
  <header class="modal-heading"
    ><h2>Import from phone</h2><button class="circle-btn" aria-label="Close" on:click={close}
      ><Icon name="close" size={17} /></button
    ></header
  >
  {#if session.active}
    <p>On a phone connected to the same Wi-Fi, open this address and enter the pairing code.</p>
    {#each session.urls as url}<p class="phone-url"><code>{url}</code></p>{/each}
    {#if session.urls.every((url) => url.includes('127.0.0.1'))}<p class="help"
        >Only this computer is reachable. Connect to your home network, then reopen the transfer.</p
      >{/if}
    <div class="phone-code"><small>Pairing code</small><strong>{session.code}</strong></div>
    <p
      >{session.received}
      {session.received === 1 ? 'file' : 'files'} received · Open until {new Date(
        session.expires * 1000,
      ).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}</p
    >
    <code class="phone-dest">{session.destination}</code>
  {:else}
    <p
      >Choose a folder for incoming photos and videos. Stillroom indexes this folder and opens a
      30-minute transfer session on your home Wi-Fi.</p
    >
    <label class="form-field"
      >Receiving folder<span class="path-pick"
        ><input
          name="phoneDestination"
          bind:value={destination}
          placeholder="Choose or enter a folder path"
          autocomplete="off"
        /><button class="soft-btn" on:click={pick}>Browse…</button></span
      ></label
    >
  {/if}
  {#if error}<p class="form-error" role="alert">{error}</p>{/if}
  <div class="modal-actions"
    ><button class="soft-btn" on:click={back}>Back</button><button
      class="primary-btn"
      disabled={!ready || busy || (!session.active && !destination.trim())}
      on:click={change}>{session.active ? 'Stop transfer' : 'Start transfer'}</button
    ></div
  >
</div>

<style>
  .phone-url code,
  .phone-dest {
    overflow-wrap: anywhere;
  }
  .phone-code {
    display: grid;
    gap: 4px;
  }
  .phone-code strong {
    font-size: 26px;
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.13em;
  }
  .phone-dest {
    display: block;
    font-size: var(--fs-sm);
  }
</style>
