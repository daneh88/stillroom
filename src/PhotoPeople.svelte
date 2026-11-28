<script lang="ts">
  import { onDestroy } from 'svelte';
  import { call, explain, media, type Person } from './api';
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  export let id: number, revision: number, close: () => void;
  interface Face {
    faceId: number;
    personId: number;
    name: string;
    hidden: boolean;
    manual: boolean;
    canConfirmExample: boolean;
    box: number[];
  }
  let faces: Face[] = [],
    people: Person[] = [],
    selected = 0,
    adding = false,
    name = '',
    target = 0,
    error = '',
    message = '';
  let generation = 0,
    busy = false,
    ready = false,
    x = 0.5,
    y = 0.5,
    size = 24,
    aspect = 1;
  $: current = faces.find((f) => f.faceId === selected);
  $: width = size / 100 / Math.max(1, aspect);
  $: height = (size / 100) * Math.min(1, aspect);
  $: box = [
    Math.max(0, Math.min(1 - width, x - width / 2)),
    Math.max(0, Math.min(1 - height, y - height / 2)),
    width,
    height,
  ];
  async function load(photoId: number, r: number) {
    const token = ++generation;
    try {
      const [rows, groups] = await Promise.all([
        call<Face[]>('photo_people', { id: photoId }),
        call<Person[]>('people'),
      ]);
      if (token !== generation) return;
      faces = rows;
      people = groups.filter((p) => p.name);
      ready = true;
      if (selected && !rows.some((f) => f.faceId === selected)) selected = 0;
    } catch (e) {
      if (token === generation) error = explain(e);
    }
  }
  $: load(id, revision);
  function choose(faceId: number) {
    selected = faceId;
    adding = false;
    target = 0;
    name = '';
    error = '';
    message = '';
  }
  function add() {
    choose(0);
    adding = true;
    x = 0.5;
    y = 0.5;
    size = 24;
  }
  function position(event: MouseEvent) {
    const r = (event.currentTarget as HTMLElement).getBoundingClientRect();
    if (event.detail) {
      x = Math.max(0, Math.min(1, (event.clientX - r.left) / r.width));
      y = Math.max(0, Math.min(1, (event.clientY - r.top) / r.height));
    }
  }
  function nudge(event: KeyboardEvent) {
    const step = event.shiftKey ? 0.05 : 0.01;
    if (event.key === 'ArrowLeft') x = Math.max(0, x - step);
    else if (event.key === 'ArrowRight') x = Math.min(1, x + step);
    else if (event.key === 'ArrowUp') y = Math.max(0, y - step);
    else if (event.key === 'ArrowDown') y = Math.min(1, y + step);
    else return;
    event.preventDefault();
    event.stopPropagation();
  }
  function measure(event: Event) {
    const img = event.currentTarget as HTMLImageElement;
    aspect = img.naturalWidth / img.naturalHeight;
  }
  async function save(action: 'assign' | 'remove' | 'example' = 'assign') {
    if (busy || (!adding && !current)) return;
    busy = true;
    error = '';
    message = '';
    try {
      if (adding) await call('add_manual_face', { id, box, targetId: target, name });
      else if (current)
        await call('correct_photo_face', {
          id,
          faceId: current.faceId,
          sourceId: current.personId,
          targetId: action === 'example' ? current.personId : target,
          name,
          remove: action === 'remove',
        });
      choose(0);
      message =
        action === 'example'
          ? 'Face saved as a recognition example.'
          : action === 'remove'
            ? 'Name removed.'
            : 'Person saved.';
      await load(id, revision);
    } catch (e) {
      error = explain(e);
    } finally {
      busy = false;
    }
  }
  onDestroy(() => ++generation);
</script>

<Modal
  title="People in photo"
  close={() => {
    if (!busy) close();
  }}
>
  <div class="modal-body">
    <header class="modal-heading"
      ><h2>People in photo</h2><button
        class="circle-btn"
        aria-label="Close people editor"
        disabled={busy}
        on:click={close}><Icon name="close" size={17} /></button
      ></header
    >
    {#if !ready && !error}<p>Loading faces…</p>{/if}
    {#if ready}
      {#if faces.length}
        <div class="face-choices"
          >{#each faces as face (face.faceId)}
            <button
              class:selected={selected === face.faceId}
              aria-pressed={selected === face.faceId}
              disabled={busy}
              on:click={() => choose(face.faceId)}
            >
              <img src={media('face', face.faceId)} alt="" /><span
                >{face.name || (face.hidden ? 'Dismissed person' : 'Unnamed person')}</span
              >
            </button>{/each}</div
        >
      {:else if !adding}<p>No faces were detected in this photo.</p>{/if}
      {#if !adding}<button class="soft-btn add-face" disabled={busy} on:click={add}
          >Tag a missed face</button
        >{/if}
      {#if adding}
        <p>Click the centre of the face or use the arrow keys to position the frame.</p>
        <div class="box-stage"
          ><button
            class="box-photo"
            aria-label="Position the face frame"
            on:click={position}
            on:keydown={nudge}
            disabled={busy}
          >
            <img src={media('preview', id)} alt="Choose the face to tag" on:load={measure} />
            <span
              style={'left:' +
                box[0] * 100 +
                '%;top:' +
                box[1] * 100 +
                '%;width:' +
                box[2] * 100 +
                '%;height:' +
                box[3] * 100 +
                '%'}
            ></span>
          </button></div
        >
        <label class="size"
          >Frame size <input
            type="range"
            min="3"
            max="90"
            bind:value={size}
            disabled={busy}
          /></label
        >
      {/if}
      {#if current?.canConfirmExample}
        <div class="confirm-example">
          <span>Confirm this face to use it in matches supported by examples.</span>
          <button
            class="soft-btn"
            data-confirm-recognition-example
            disabled={busy}
            on:click={() => save('example')}>Confirm this is {current.name}</button
          >
        </div>
      {/if}
      {#if current || adding}
        <form class="choose-name" on:submit|preventDefault={() => save()}>
          <label class="form-field"
            >Assign to<select bind:value={target} disabled={busy}>
              <option value={0}>Enter a name</option>{#each people as person}<option
                  value={person.id}>{person.name}</option
                >{/each}
            </select></label
          >
          {#if !target}<label class="form-field"
              >Name<input
                bind:value={name}
                maxlength="200"
                autocomplete="off"
                disabled={busy}
                placeholder="Existing or new name"
              /></label
            >{/if}
          <div class="modal-actions"
            >{#if current?.name}<button
                class="text-btn"
                type="button"
                disabled={busy}
                on:click={() => save('remove')}>Remove name</button
              >{/if}
            <button class="soft-btn" type="button" disabled={busy} on:click={() => choose(0)}
              >Cancel</button
            >
            <button class="primary-btn" type="submit" disabled={busy || (!target && !name.trim())}
              >Save person</button
            ></div
          >
        </form>
      {/if}
    {/if}
    {#if message}<p role="status">{message}</p>{/if}
    {#if error}<p class="form-error" role="alert">{error}</p>{/if}
  </div>
</Modal>

<style>
  .face-choices {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .face-choices button {
    display: flex;
    align-items: center;
    gap: 8px;
    border: 1px solid var(--line);
    background: var(--soft);
    color: var(--ink);
    border-radius: 6px;
    padding: 5px 10px 5px 5px;
  }
  .face-choices button.selected {
    outline: 2px solid var(--accent);
  }
  .face-choices img {
    width: 38px;
    height: 38px;
    border-radius: 4px;
    object-fit: cover;
  }
  .add-face,
  .choose-name {
    margin-top: 14px;
  }
  .choose-name {
    display: grid;
    gap: 12px;
  }
  .confirm-example {
    margin: 14px 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
  .box-stage {
    text-align: center;
  }
  .box-photo {
    display: inline-block;
    max-width: 100%;
    position: relative;
    padding: 0;
    border: 0;
    cursor: crosshair;
    line-height: 0;
  }
  .box-photo img {
    display: block;
    max-width: 100%;
    max-height: 30vh;
    pointer-events: none;
  }
  .box-photo span {
    position: absolute;
    border: 2px solid var(--raised);
    box-shadow: 0 0 0 2px #214539;
    pointer-events: none;
  }
  .size {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: var(--fs-body);
    margin: 12px 0;
  }
</style>
