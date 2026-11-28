<script lang="ts">
  import { media, type Photo } from './api';
  export let detail: Photo;
  let showMotion = false,
    failed = false;
  $: live = detail.videoId !== detail.id;
</script>

{#if live && !showMotion}
  <img src={media('preview', detail.id)} alt={detail.name} />
  <button
    class="motion-btn"
    on:click={() => {
      showMotion = true;
      failed = false;
    }}>▶ Play Live Photo</button
  >
{:else if detail.videoId}
  <!-- svelte-ignore a11y-media-has-caption -->
  <video
    controls
    playsinline
    autoplay={showMotion}
    preload="metadata"
    aria-label={detail.name}
    poster={media('thumb', detail.id)}
    src={media('video', detail.videoId)}
    on:error={() => (failed = true)}
    on:ended={() => {
      if (live) showMotion = false;
    }}
  ></video>
  {#if live}<button class="motion-btn" on:click={() => (showMotion = false)}
      >Show still photo</button
    >{/if}
  {#if failed}<span class="movie-error" role="status"
      >Windows could not play this video. Use Show in Explorer to open the original.</span
    >{/if}
{/if}

<style>
  video {
    width: 100%;
    height: 100%;
    max-height: 64vh;
    object-fit: contain;
  }
  img {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .motion-btn,
  .movie-error {
    position: absolute;
    left: 1rem;
    top: 0.75rem;
    padding: 0.5rem 0.8rem;
    background: var(--stage);
    color: var(--on-accent);
    border: 0;
    border-radius: 0.4rem;
  }
  .motion-btn {
    cursor: pointer;
  }
  .movie-error {
    top: auto;
    bottom: 3rem;
    right: 1rem;
  }
</style>
