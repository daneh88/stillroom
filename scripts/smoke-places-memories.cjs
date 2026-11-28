// Windows: node scripts/smoke-places-memories.cjs <Stillroom.exe> <output-folder> [python.exe]
// Exercises the offline Places map, Set location and Memories on a disposable library.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');
const { launch, waitFor, quote, delay } = require('./smoke-desktop.cjs');

// Photos dated on today's month and day in earlier years, so the memory strip
// appears on the real calendar date. Three are in Lisbon, two in London, one has no GPS.
const FIXTURE = String.raw`
import sys
from datetime import date
from fractions import Fraction
from pathlib import Path
from PIL import Image
root, scenes = Path(sys.argv[1]), Path(sys.argv[2])
t = date.today()
md = (2, 28) if (t.month, t.day) == (2, 29) else (t.month, t.day)
def dms(v):
    v = abs(v); d = int(v); m = int((v - d) * 60)
    return (Fraction(d), Fraction(m), Fraction((v - d - m / 60) * 3600).limit_denominator(100))
plan = [("market", t.year - 5, (38.7223, -9.1393)), ("cafe", t.year - 5, (38.7139, -9.1334)),
        ("dinner", t.year - 5, (38.7169, -9.1399)), ("coast", t.year - 2, (51.5072, -0.1276)),
        ("lane", t.year - 2, (51.5155, -0.0922)), ("fern", t.year - 3, None)]
for i, (name, year, where) in enumerate(plan):
    exif = Image.Exif()
    exif.get_ifd(34665)[36867] = f"{year}:{md[0]:02d}:{md[1]:02d} {10 + i:02d}:00:00"
    if where:
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", dms(where[0]), ("E" if where[1] >= 0 else "W"), dms(where[1])
    with Image.open(scenes / (name + ".webp")) as im:
        im.convert("RGB").save(root / (name + ".jpg"), quality=90, exif=exif)
`;

async function main() {
  const [binary, outputArg, python = 'python'] = process.argv.slice(2);
  if (!binary || !outputArg)
    throw Error(
      'Usage: node smoke-places-memories.cjs <Stillroom.exe> <output-folder> [python.exe]',
    );
  const exe = path.resolve(binary),
    output = path.resolve(outputArg),
    base = await fs.mkdtemp(path.join(os.tmpdir(), 'Stillroom-Places-'));
  const profile = path.join(base, 'Profile'),
    source = path.join(base, 'Photos');
  for (const folder of [profile, source, output]) await fs.mkdir(folder, { recursive: true });
  execFileSync(
    python,
    ['-c', FIXTURE, source, path.join(__dirname, '..', 'tests', 'fixtures', 'scenes')],
    { windowsHide: true },
  );
  const checks = [];
  const pass = (label) => {
    checks.push(label);
    console.log(label);
  };
  const app = await launch(exe, profile);
  let ok = false;
  try {
    await app.ready('document.querySelector(".welcome")');
    await app.api('import', { path: source, mode: 'index' });
    await waitFor(
      async () => {
        const s = await app.api('status');
        return s.total === 6 && s.job.state === 'idle';
      },
      'import',
      60000,
    );
    await waitFor(async () => (await app.api('places_summary')).pending === 0, 'metadata', 30000);

    // Places: two clusters, each opening its own photos with a town name.
    await app.click('[data-nav="places"]');
    await app.ready('document.querySelectorAll("[data-map-pin]").length===2');
    const summary = await app.api('places_summary');
    assert.deepEqual(summary.countries.map((c) => c.country).sort(), [
      'Portugal',
      'United Kingdom',
    ]);
    assert.equal(summary.missing, 1);
    // The map glides to frame the pins; click only once the pins have stopped moving.
    let last = '';
    await waitFor(async () => {
      const now = await app.evaluate(
        'JSON.stringify([...document.querySelectorAll("[data-map-pin]")].map(p=>{const r=p.getBoundingClientRect();return [Math.round(r.x),Math.round(r.y)]}))',
      );
      const still = now === last;
      last = now;
      return still;
    }, 'map to settle');
    await app.click('[data-map-pin="3"]');
    await app.ready('document.querySelectorAll("[data-place-photos] .photo-tile").length===3');
    await app.ready('document.querySelector(".place-panel h2")?.textContent==="Lisbon"');
    await app.shot(path.join(output, 'places.png'));
    await app.click('[data-place-photos] .photo-tile');
    await app.ready('document.querySelector("[data-photo-place]")?.textContent.includes("Lisbon")');
    await app.click('button[aria-label="Close preview"]');
    pass(
      'Located photos cluster on the offline map, a pin lists its three Lisbon photos and the viewer names the place.',
    );

    // Set location for the photo without GPS.
    await app.click('[data-nav="timeline"]');
    await app.ready('document.querySelector("[data-timeline-photo]")');
    const [missing] = (await app.api('photos', { located: false })).items;
    await app.button('Select');
    await app.click('[data-timeline-photo="' + missing.id + '"]');
    await app.button('Set location');
    await app.focusText('dialog input[type=search]', 'Edinb');
    await app.click('.picker-results button');
    await app.ready('document.querySelector(".picked-place")?.textContent.includes("Edinburgh")');
    await app.button('Save location');
    await app.ready(
      'document.querySelector(".timeline-notice")?.textContent.includes("Edinburgh")',
    );
    assert.equal((await app.api('places_summary')).missing, 0);
    assert.equal((await app.api('photos', { query: 'Edinburgh' })).total, 1);
    pass(
      'Set location placed the photo without GPS in Edinburgh, and searching for the town finds it.',
    );

    // Memories: the strip leads the timeline and the story viewer advances and pauses.
    await app.ready('document.querySelectorAll("[data-memory]").length>=2');
    const labels = await app.evaluate(
      '[...document.querySelectorAll("[data-memory]")].map(e=>e.getAttribute("aria-label"))',
    );
    assert.ok(
      labels.some((l) => l.startsWith('5 years ago')),
      labels.join(' | '),
    );
    await app.shot(path.join(output, 'memories-strip.png'));
    await app.click('[data-memory="on-this-day"]');
    await app.ready('document.querySelector("[data-memory-viewer]")');
    const progress = 'parseFloat(document.querySelector(".segments i")?.style.width||"0")';
    await app.ready(progress + '>15');
    await app.click('[data-memory-pause]');
    const held = await app.evaluate(progress);
    await delay(900);
    assert.equal(await app.evaluate(progress), held);
    await app.shot(path.join(output, 'memory-viewer.png'));
    await app.click('button[aria-label="Close memory"]');
    await app.click('[data-nav="memories"]');
    await app.ready('document.querySelectorAll(".memory-group").length>=2');
    const trips = (await app.api('memories')).groups.find((g) => g.title === 'Trips').cards;
    assert.equal(trips.length, 1);
    assert.match(trips[0].title, /Lisbon/);
    assert.deepEqual(app.failures, []);
    pass(
      'On this day memories lead the timeline; the story viewer advances, pauses, and the Memories page groups the Lisbon trip.',
    );
    ok = true;
  } catch (error) {
    await app.shot(path.join(output, 'failure.png')).catch(() => {});
    console.error(await app.evaluate('document.body.innerText').catch(() => ''));
    throw error;
  } finally {
    await app.close();
    await fs.writeFile(
      path.join(output, 'places-memories-smoke.json'),
      JSON.stringify({ ok, checks }, null, 2),
    );
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
