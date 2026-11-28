<script lang="ts">
  // An offline world map: Natural Earth outlines drawn on a canvas in Web Mercator,
  // with photo clusters as thumbnail pins. Nothing is fetched from the internet.
  import { onDestroy, onMount } from 'svelte';
  import { feature, mesh } from 'topojson-client';
  import type { Topology, GeometryCollection } from 'topojson-specification';
  import worldUrl from 'world-atlas/countries-10m.json?url';
  import Icon from './Icon.svelte';
  import { media, type MapPoint } from './api';

  export let points: MapPoint[] = [];
  export let cities: [string, number, number, number][] = [];
  export let select: (ids: number[], places: Set<number | null>) => void = () => {};
  /** When set, a click on the map chooses a position instead of panning only. */
  export let pick: ((lat: number, lon: number) => void) | undefined = undefined;
  export let marker: { lat: number; lon: number } | undefined = undefined;
  export let focus: { lat: number; lon: number; zoom?: number } | undefined = undefined;
  export let label = 'Map of where your photos were taken';

  const U = 10000,
    MAX = 13,
    CELL = 76;
  type Cluster = {
    key: string;
    ids: number[];
    x: number;
    y: number;
    cover: number;
    spread: number;
  };
  let host: HTMLDivElement,
    canvas: HTMLCanvasElement,
    width = 0,
    height = 0;
  let zoom = 1,
    cx = 0.5,
    cy = 0.42,
    ready = false,
    frame = 0,
    animation = 0;
  let land: Path2D | undefined,
    borders: Path2D | undefined,
    countryLabels: { name: string; x: number; y: number; w: number }[] = [];
  let clusters: Cluster[] = [],
    projected: { id: number; x: number; y: number; fav: number; place: number | null }[] = [],
    placeOf = new Map<number, number | null>();

  const mx = (lon: number) => (lon + 180) / 360;
  const my = (lat: number) => {
    const s = Math.sin((Math.max(-85.05, Math.min(85.05, lat)) * Math.PI) / 180);
    return 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI);
  };
  const lonOf = (x: number) => x * 360 - 180;
  const latOf = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;
  const scale = () => 256 * 2 ** zoom;
  const minZoom = () => Math.max(0, Math.log2(Math.max(width, 1) / 256));
  const toScreen = (x: number, y: number) => [
    (x - cx) * scale() + width / 2,
    (y - cy) * scale() + height / 2,
  ];

  /** Keep a ring continuous across the date line by letting longitudes run past ±180. */
  function unwrap(ring: number[][]) {
    let shift = 0,
      prev = ring[0]?.[0] ?? 0;
    return ring.map(([lon, lat]) => {
      const d = lon + shift - prev;
      if (d > 180) shift -= 360;
      else if (d < -180) shift += 360;
      prev = lon + shift;
      return [lon + shift, lat];
    });
  }
  function ringPath(path: Path2D, ring: number[][], closed = true) {
    const points = unwrap(ring);
    points.forEach(([lon, lat], i) => {
      const x = mx(lon) * U,
        y = my(lat) * U;
      if (i) path.lineTo(x, y);
      else path.moveTo(x, y);
    });
    // A ring around a pole (Antarctica) closes along that pole rather than across the map.
    const first = points[0],
      last = points.at(-1);
    if (closed && first && last && Math.abs(last[0] - first[0]) > 180) {
      const pole =
        my(points.reduce((s, p) => s + p[1], 0) / points.length < 0 ? -85.05 : 85.05) * U;
      path.lineTo(mx(last[0]) * U, pole);
      path.lineTo(mx(first[0]) * U, pole);
    }
  }
  async function loadWorld() {
    const topo = (await (await fetch(worldUrl)).json()) as Topology<{
      countries: GeometryCollection<{ name: string }>;
    }>;
    const countries = feature(topo, topo.objects.countries);
    land = new Path2D();
    countryLabels = [];
    for (const country of countries.features) {
      const g = country.geometry;
      if (!g) continue;
      const polygons =
        g.type === 'Polygon' ? [g.coordinates] : g.type === 'MultiPolygon' ? g.coordinates : [];
      let best = { area: 0, x: 0, y: 0, w: 0 };
      for (const polygon of polygons) {
        polygon.forEach((ring) => ringPath(land!, ring as number[][]));
        const outer = unwrap(polygon[0] as number[][]);
        const xs = outer.map((p) => mx(p[0])),
          ys = outer.map((p) => my(p[1]));
        const w = Math.max(...xs) - Math.min(...xs),
          h = Math.max(...ys) - Math.min(...ys);
        if (w * h > best.area)
          best = {
            area: w * h,
            x: (Math.max(...xs) + Math.min(...xs)) / 2,
            y: (Math.max(...ys) + Math.min(...ys)) / 2,
            w,
          };
      }
      if (country.properties?.name)
        countryLabels.push({ name: country.properties.name, x: best.x, y: best.y, w: best.w });
    }
    borders = new Path2D();
    const lines = mesh(topo, topo.objects.countries, (a, b) => a !== b);
    for (const line of lines.coordinates) ringPath(borders, line as number[][], false);
    ready = true;
    draw();
  }

  function css(name: string) {
    return getComputedStyle(host).getPropertyValue(name).trim();
  }
  function clampView() {
    zoom = Math.max(minZoom(), Math.min(MAX, zoom));
    const half = height / 2 / scale();
    cy = half >= 0.5 ? 0.5 : Math.max(half, Math.min(1 - half, cy));
    cx = ((cx % 1) + 1) % 1;
  }
  function draw() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!canvas || !width) return;
      clampView();
      const dpr = window.devicePixelRatio || 1,
        ctx = canvas.getContext('2d')!;
      if (canvas.width !== Math.round(width * dpr)) {
        canvas.width = Math.round(width * dpr);
      }
      if (canvas.height !== Math.round(height * dpr)) {
        canvas.height = Math.round(height * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = css('--map-water');
      ctx.fillRect(0, 0, width, height);
      const s = scale();
      if (land && borders) {
        // Draw the world three times so panning across the date line has no gap.
        for (const shift of [-1, 0, 1]) {
          ctx.setTransform(
            (dpr * s) / U,
            0,
            0,
            (dpr * s) / U,
            dpr * ((shift - cx) * s + width / 2),
            dpr * (height / 2 - cy * s),
          );
          ctx.fillStyle = css('--map-land');
          ctx.fill(land, 'evenodd');
          ctx.lineWidth = (U / s) * 1;
          ctx.strokeStyle = css('--map-border');
          ctx.stroke(borders);
          ctx.lineWidth = (U / s) * 0.8;
          ctx.strokeStyle = css('--map-coast');
          ctx.stroke(land);
        }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        drawLabels(ctx);
      }
      if (marker) {
        const [x, y] = toScreen(mx(marker.lon), my(marker.lat));
        drawPin(ctx, x, y);
      }
      cluster();
    });
  }
  function drawPin(ctx: CanvasRenderingContext2D, x: number, y: number) {
    ctx.fillStyle = css('--accent');
    ctx.strokeStyle = '#fff';
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.arc(x, y, 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  function drawLabels(ctx: CanvasRenderingContext2D) {
    const taken: number[][] = [];
    const free = (x: number, y: number, w: number, h: number) => {
      if (x < 0 || y < 0 || x + w > width || y + h > height) return false;
      if (taken.some(([a, b, c, d]) => x < a + c && x + w > a && y < b + d && y + h > b))
        return false;
      taken.push([x, y, w, h]);
      return true;
    };
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const ink = css('--map-label'),
      halo = css('--map-halo');
    // Cities appear as the map is enlarged: capitals first, smaller towns later.
    const threshold =
      zoom >= 8
        ? 40000
        : zoom >= 7
          ? 100000
          : zoom >= 6
            ? 300000
            : zoom >= 5
              ? 900000
              : zoom >= 4
                ? 3000000
                : Infinity;
    ctx.font = '500 12px "Stillroom Sans", sans-serif';
    for (const [name, lat, lon, population] of cities) {
      if (population < threshold) break;
      const [x, y] = toScreen(mx(lon), my(lat));
      const w = ctx.measureText(name).width + 10;
      if (!free(x - w / 2, y - 17, w, 15)) continue;
      ctx.fillStyle = ink;
      ctx.beginPath();
      ctx.arc(x, y, 2.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.lineWidth = 3;
      ctx.strokeStyle = halo;
      ctx.strokeText(name, x, y - 10);
      ctx.fillText(name, x, y - 10);
    }
    if (zoom < 7) {
      ctx.font = '600 11px "Stillroom Sans", sans-serif';
      for (const c of countryLabels) {
        const [x, y] = toScreen(c.x, c.y),
          text = c.name.toUpperCase();
        const w = ctx.measureText(text).width + 8;
        if (c.w * scale() < w * 1.4 || !free(x - w / 2, y - 8, w, 16)) continue;
        ctx.lineWidth = 3;
        ctx.strokeStyle = halo;
        ctx.fillStyle = css('--map-country');
        ctx.strokeText(text, x, y);
        ctx.fillText(text, x, y);
      }
    }
  }

  $: projected = points.map(([id, lat, lon, fav, place]) => ({
    id,
    x: mx(lon),
    y: my(lat),
    fav,
    place,
  }));
  $: placeOf = new Map(points.map((p) => [p[0], p[4]]));
  // Frame the pins the first time they arrive, unless a place was asked for.
  let fitted = false;
  $: if (!fitted && !focus && projected.length && width && ready) {
    fitted = true;
    fit();
  }
  $: if (projected && width) draw();
  $: if (marker !== undefined && width) draw();
  $: if (cities && ready) draw();
  function cluster() {
    const groups = new Map<
      string,
      {
        ids: number[];
        sx: number;
        sy: number;
        xs: number[];
        ys: number[];
        cover: number;
        fav: boolean;
      }
    >();
    for (const p of projected) {
      let [x, y] = toScreen(p.x, p.y);
      // Use the copy of the world nearest the centre.
      if (x < -width) x += scale();
      else if (x > 2 * width) x -= scale();
      if (x < -CELL || y < -CELL || x > width + CELL || y > height + CELL) continue;
      const key = Math.floor(x / CELL) + ':' + Math.floor(y / CELL);
      let g = groups.get(key);
      if (!g) {
        g = { ids: [], sx: 0, sy: 0, xs: [], ys: [], cover: p.id, fav: !!p.fav };
        groups.set(key, g);
      } else if (p.fav && !g.fav) {
        g.cover = p.id;
        g.fav = true;
      }
      g.ids.push(p.id);
      g.sx += x;
      g.sy += y;
      g.xs.push(x);
      g.ys.push(y);
    }
    clusters = [...groups].map(([key, g]) => ({
      key,
      ids: g.ids,
      x: g.sx / g.ids.length,
      y: g.sy / g.ids.length,
      cover: g.cover,
      spread: Math.max(
        Math.max(...g.xs) - Math.min(...g.xs),
        Math.max(...g.ys) - Math.min(...g.ys),
      ),
    }));
  }

  function animateTo(x: number, y: number, z: number) {
    cancelAnimationFrame(animation);
    const from = { x: cx, y: cy, z: zoom },
      start = performance.now(),
      reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const dx = ((x - from.x + 1.5) % 1) - 0.5;
    const step = (now: number) => {
      const t = reduce ? 1 : Math.min(1, (now - start) / 420),
        e = 1 - (1 - t) ** 3;
      cx = from.x + dx * e;
      cy = from.y + (y - from.y) * e;
      zoom = from.z + (z - from.z) * e;
      draw();
      if (t < 1) animation = requestAnimationFrame(step);
    };
    animation = requestAnimationFrame(step);
  }
  export function fit() {
    if (!projected.length) {
      animateTo(0.5, 0.42, minZoom());
      return;
    }
    const xs = projected.map((p) => p.x),
      ys = projected.map((p) => p.y);
    const w = Math.max(...xs) - Math.min(...xs),
      h = Math.max(...ys) - Math.min(...ys);
    // Leave room for the thumbnail pins, which stand about 60 px above their spot.
    const z = Math.max(
      minZoom(),
      Math.min(
        10,
        Math.log2(
          Math.min((width - 140) / Math.max(w, 1e-6), (height - 200) / Math.max(h, 1e-6)) / 256,
        ),
      ),
    );
    animateTo(
      (Math.max(...xs) + Math.min(...xs)) / 2,
      (Math.max(...ys) + Math.min(...ys)) / 2 - 30 / (256 * 2 ** z),
      z,
    );
  }
  export function flyTo(lat: number, lon: number, z = 9) {
    animateTo(mx(lon), my(lat), z);
  }
  $: if (focus && ready && width) flyTo(focus.lat, focus.lon, focus.zoom ?? 9);

  function open(c: Cluster) {
    if (c.ids.length > 1 && c.spread > 4 && zoom < MAX - 0.5) {
      const lat = latOf(cy + (c.y - height / 2) / scale()),
        lon = lonOf(cx + (c.x - width / 2) / scale());
      animateTo(
        mx(lon),
        my(lat),
        Math.min(MAX, zoom + Math.max(1.5, Math.log2(CELL / Math.max(c.spread, 8)) + 2)),
      );
    } else select(c.ids, new Set(c.ids.map((id) => placeOf.get(id) ?? null)));
  }

  // Dragging, wheel zoom and keyboard panning.
  let drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | undefined;
  function down(e: PointerEvent) {
    if ((e.target as HTMLElement).closest('button')) return;
    host.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, cx, cy, moved: false };
  }
  function move(e: PointerEvent) {
    if (!drag) return;
    const dx = e.clientX - drag.x,
      dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    cx = drag.cx - dx / scale();
    cy = drag.cy - dy / scale();
    draw();
  }
  function up(e: PointerEvent) {
    if (drag && !drag.moved && pick) {
      const r = host.getBoundingClientRect(),
        x = cx + (e.clientX - r.left - width / 2) / scale(),
        y = cy + (e.clientY - r.top - height / 2) / scale();
      pick(latOf(y), lonOf(((x % 1) + 1) % 1));
    }
    drag = undefined;
  }
  function wheel(e: WheelEvent) {
    e.preventDefault();
    const r = host.getBoundingClientRect(),
      px = e.clientX - r.left - width / 2,
      py = e.clientY - r.top - height / 2;
    const before = scale();
    zoom = Math.max(minZoom(), Math.min(MAX, zoom - e.deltaY * 0.0022));
    const after = scale();
    cx += px / before - px / after;
    cy += py / before - py / after;
    draw();
  }
  function key(e: KeyboardEvent) {
    const step = 80 / scale();
    if (e.key === 'ArrowLeft') cx -= step;
    else if (e.key === 'ArrowRight') cx += step;
    else if (e.key === 'ArrowUp') cy -= step;
    else if (e.key === 'ArrowDown') cy += step;
    else if (e.key === '+' || e.key === '=') return animateTo(cx, cy, zoom + 1);
    else if (e.key === '-') return animateTo(cx, cy, zoom - 1);
    else return;
    e.preventDefault();
    draw();
  }
  let observer: MutationObserver | undefined;
  onMount(() => {
    loadWorld();
    observer = new MutationObserver(() => draw());
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
    host.addEventListener('wheel', wheel, { passive: false });
    requestAnimationFrame(() => {
      zoom = minZoom();
      if (focus) flyTo(focus.lat, focus.lon, focus.zoom ?? 9);
      else if (projected.length) ((fitted = true), fit());
    });
  });
  onDestroy(() => {
    cancelAnimationFrame(frame);
    cancelAnimationFrame(animation);
    observer?.disconnect();
    host?.removeEventListener('wheel', wheel);
  });
</script>

<!-- The map is a keyboard-operable widget (arrows pan, +/- zoom), announced as an application. -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
<div
  class="world-map"
  class:picking={!!pick}
  bind:this={host}
  bind:clientWidth={width}
  bind:clientHeight={height}
  role="application"
  aria-label={label}
  tabindex="0"
  on:pointerdown={down}
  on:pointermove={move}
  on:pointerup={up}
  on:pointercancel={() => (drag = undefined)}
  on:keydown={key}
>
  <canvas bind:this={canvas} style:width={width + 'px'} style:height={height + 'px'}></canvas>
  {#each clusters as c (c.key)}
    <button
      class="map-pin"
      class:single={c.ids.length === 1}
      style:left={c.x + 'px'}
      style:top={c.y + 'px'}
      data-map-pin={c.ids.length}
      aria-label={c.ids.length === 1 ? 'Open photo' : 'Open ' + c.ids.length + ' photos'}
      on:click={() => open(c)}
    >
      <img src={media('thumb', c.cover)} alt="" draggable="false" />{#if c.ids.length > 1}<span
          >{c.ids.length > 999 ? Math.round(c.ids.length / 1000) + 'k' : c.ids.length}</span
        >{/if}
    </button>
  {/each}
  <div class="map-controls">
    <button class="circle-btn" aria-label="Zoom in" on:click={() => animateTo(cx, cy, zoom + 1)}
      ><Icon name="plus" size={16} /></button
    >
    <button class="circle-btn" aria-label="Zoom out" on:click={() => animateTo(cx, cy, zoom - 1)}
      ><span class="minus"></span></button
    >
    <button class="circle-btn" aria-label="Show all photos on the map" on:click={fit}
      ><Icon name="fit" size={16} /></button
    >
  </div>
  {#if !ready}<p class="map-loading">Drawing the map…</p>{/if}
</div>

<style>
  .world-map {
    position: relative;
    overflow: hidden;
    width: 100%;
    height: 100%;
    border-radius: var(--r-lg);
    background: var(--map-water);
    cursor: grab;
    touch-action: none;
    outline: none;
    box-shadow: inset 0 0 0 1px var(--line);
  }
  .world-map:focus-visible {
    box-shadow: inset 0 0 0 2px var(--focus);
  }
  .world-map:active {
    cursor: grabbing;
  }
  .world-map.picking {
    cursor: crosshair;
  }
  canvas {
    position: absolute;
    inset: 0;
    display: block;
  }
  .map-pin {
    position: absolute;
    transform: translate(-50%, -100%);
    padding: 3px;
    border: 0;
    border-radius: 12px;
    background: #fff;
    box-shadow:
      0 4px 14px rgba(0, 0, 0, 0.28),
      0 1px 2px rgba(0, 0, 0, 0.2);
    cursor: pointer;
    transition: transform var(--t-fast) var(--ease);
    animation: pin-in var(--t-med) var(--ease-out);
  }
  .map-pin::after {
    content: '';
    position: absolute;
    left: 50%;
    bottom: -6px;
    transform: translateX(-50%);
    border: 6px solid transparent;
    border-bottom: 0;
    border-top-color: #fff;
  }
  .map-pin:hover,
  .map-pin:focus-visible {
    transform: translate(-50%, -100%) scale(1.08);
    z-index: 2;
  }
  .map-pin img {
    display: block;
    width: 52px;
    height: 52px;
    object-fit: cover;
    border-radius: 9px;
    pointer-events: none;
  }
  .map-pin.single img {
    width: 42px;
    height: 42px;
  }
  .map-pin span {
    position: absolute;
    top: -8px;
    right: -8px;
    min-width: 22px;
    padding: 2px 6px;
    border-radius: var(--r-pill);
    background: var(--accent);
    color: #fff;
    font-size: var(--fs-xs);
    font-weight: 700;
    box-shadow: 0 0 0 2px #fff;
  }
  @keyframes pin-in {
    from {
      opacity: 0;
      transform: translate(-50%, -90%) scale(0.85);
    }
    to {
      opacity: 1;
    }
  }
  .map-controls {
    position: absolute;
    right: 14px;
    bottom: 14px;
    display: grid;
    gap: 6px;
  }
  .map-controls .circle-btn {
    width: 36px;
    height: 36px;
    box-shadow: var(--shadow-2);
  }
  .minus {
    display: block;
    width: 12px;
    height: 1.7px;
    border-radius: 2px;
    background: currentColor;
  }
  .map-loading {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--muted);
  }
</style>
