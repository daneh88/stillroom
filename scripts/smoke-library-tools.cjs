// Run against a Windows release binary. All file operations use fresh temporary folders.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');
const { launch, waitFor, quote } = require('./smoke-desktop.cjs');

async function main() {
  const [binary, outputArg, python = 'python'] = process.argv.slice(2);
  const exe = path.resolve(binary),
    output = path.resolve(outputArg),
    base = await fs.mkdtemp(path.join(os.tmpdir(), 'Stillroom-Tools-'));
  const profile = path.join(base, 'Original profile'),
    fresh = path.join(base, 'New computer'),
    source = path.join(base, 'Scans');
  const backups = path.join(base, 'Backups'),
    exportsFolder = path.join(base, 'Exports'),
    restored = path.join(base, 'Restored files');
  for (const folder of [profile, fresh, source, backups, exportsFolder, restored, output])
    await fs.mkdir(folder, { recursive: true });
  const original = path.join(source, 'scan.png');
  execFileSync(
    python,
    [
      '-c',
      [
        'from PIL import Image,ImageDraw,ImageFont',
        'import sys',
        'im=Image.new("RGB",(1150,250),"white")',
        'font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",62)',
        'ImageDraw.Draw(im).text((30,50),"Saturday football fixture",font=font,fill="black")',
        'im.save(sys.argv[1])',
      ].join('\n'),
      original,
    ],
    { windowsHide: true },
  );
  const expected = await fs.readFile(original),
    checks = [];
  const pass = (label) => {
    checks.push(label);
    console.log(label);
  };
  let app = await launch(exe, profile);
  const settings = () => app.click('button[aria-label="Settings"]');
  const closeSettings = () => app.click('button[aria-label="Close settings"]');
  const receipt = async () =>
    waitFor(
      async () => {
        const state = await app.api('storage_status');
        if (state.state === 'error') throw Error(state.message);
        return state.state === 'done' && state;
      },
      'verified transfer',
      60000,
    );
  const select = async (selector, value) =>
    app.evaluate(
      '(()=>{const e=document.querySelector(' +
        quote(selector) +
        ');e.value=' +
        quote(value) +
        ';e.dispatchEvent(new Event("change",{bubbles:true}));return true})()',
    );
  let ok = false;
  try {
    await app.ready('document.querySelector(".welcome")');
    await settings();
    await app.button('Dark');
    await app.ready(
      'document.documentElement.dataset.theme==="dark" && getComputedStyle(document.body).color==="rgb(237, 242, 233)"',
    );
    await app.shot(path.join(output, 'dark-settings.png'));
    await closeSettings();
    await app.close();
    app = await launch(exe, profile);
    await app.ready(
      'document.querySelector(".welcome") && document.documentElement.dataset.theme==="dark"',
    );
    await settings();
    await app.button('Light');
    await app.ready('document.documentElement.dataset.theme==="light"');
    await closeSettings();
    pass('Dark mode persists across restart and switching back to Light updates the live window.');
    await app.click('[data-import=open]');
    await app.focusText('input[name=source]', source);
    await app.button('Index folder');
    await app.ready('document.querySelector(".photo-tile") && !document.querySelector(".job-bar")');
    await settings();
    await app.clickWhere(
      'Array.from(document.querySelectorAll("label")).find(e=>e.innerText.includes("Index text for search"))?.querySelector("input:enabled")',
      'enable local OCR',
    );
    await waitFor(
      async () => {
        const s = await app.api('ocr_status');
        return s.enabled && s.done === 1 && !s.errors && !s.problem;
      },
      'Windows OCR',
      30000,
    );
    await closeSettings();
    await app.focusText('input[aria-label="Search your library"]', 'fixture');
    await app.ready('document.querySelector(".photo-tile")?.title==="scan.png"');
    assert.equal((await app.api('photos', { query: 'football fixture' })).total, 1);
    pass('A search for text printed on a photo returns it through the timeline.');
    await app.click('[data-nav=albums]');
    await app.button('New album');
    await app.focusText('input[name=albumName]', 'Match day');
    await app.click('summary', 'Dates and tags');
    await app.evaluate(
      '(()=>{const e=document.querySelector("dialog input[type=date]");e.value="2000-01-01";e.dispatchEvent(new Event("input",{bubbles:true}));return true})()',
    );
    await app.button('Create album');
    await app.ready('document.querySelector("[data-album-count]")?.innerText.includes("1 photo")');
    await app.button('Export album');
    await app.focusText('input[aria-label="Export destination"]', exportsFolder);
    await select('dialog select', 'zip');
    await app.button('Export files');
    const exported = await receipt();
    const content = execFileSync(
      python,
      [
        '-c',
        'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert z.namelist()==["scan.png"]; sys.stdout.buffer.write(z.read("scan.png"))',
        exported.path,
      ],
      { windowsHide: true },
    );
    assert.deepEqual(content, expected);
    await app.click('button[aria-label="Close export"]');
    pass(
      'A date-only smart album includes the matching photo and exports a ZIP containing its original bytes.',
    );
    await settings();
    await app.focusText('input[aria-label="Backup destination"]', backups);
    await app.clickWhere(
      'Array.from(document.querySelectorAll("label")).find(e=>e.innerText.includes("Include original photos"))',
      'include originals',
    );
    await app.button('Create verified backup');
    const saved = await receipt();
    assert.ok(saved.path.startsWith(backups));
    await closeSettings();
    assert.deepEqual(app.failures, []);
    await app.close();
    app = await launch(exe, fresh);
    await app.ready('document.querySelector(".welcome")');
    await settings();
    await app.button('Restore');
    await app.focusText('input[aria-label="Stillroom backup folder"]', saved.path);
    await app.button('Inspect backup');
    await app.clickWhere(
      'Array.from(document.querySelectorAll("label")).find(e=>e.innerText.includes("Restore originals to a new folder"))',
      'restore originals',
    );
    await app.focusText('input[aria-label="Folder for restored originals"]', restored);
    await app.clickWhere(
      'Array.from(document.querySelectorAll("label")).find(e=>e.innerText.includes("Replace my current catalogue"))',
      'confirm restore',
    );
    await app.button('Prepare restore');
    await app.button('Cancel restore');
    await app.ready('document.querySelector(".storage-result")?.innerText.includes("cancelled")');
    assert.equal((await app.api('status')).total, 0);
    pass(
      'Cancelling a prepared restore keeps the destination catalogue empty and permits another transfer.',
    );
    await app.button('Prepare restore');
    await app.button('Open restored library');
    await app.ready(
      '!document.querySelector("dialog") && document.querySelector(".photo-tile")?.title==="scan.png"',
    );
    const [album] = await app.api('albums');
    assert.equal(album.name, 'Match day');
    assert.equal(album.count, 1);
    assert.equal(album.dateFrom, '2000-01-01');
    const [photo] = (await app.api('photos', { query: 'football fixture' })).items;
    assert.ok(photo.path.startsWith(restored + path.sep));
    assert.deepEqual(await fs.readFile(photo.path), expected);
    assert.deepEqual(await fs.readFile(original), expected);
    await app.click('.photo-tile');
    await app.ready('document.querySelector("dialog .light-image img")?.naturalWidth>0');
    await app.click('button[aria-label="Close preview"]');
    assert.deepEqual(app.failures, []);
    await app.close();
    app = await launch(exe, fresh);
    await app.ready('document.querySelector(".photo-tile")?.title==="scan.png"');
    assert.equal((await app.api('photos', { query: 'fixture' })).total, 1);
    assert.deepEqual(app.failures, []);
    pass(
      'A full backup restores on a fresh profile, preserving the album rule, OCR search and thumbnail while relocating and verifying the original. All survive reopening.',
    );
    ok = true;
  } catch (error) {
    await app.shot(path.join(output, 'failure.png')).catch(() => {});
    console.error(await app.evaluate('document.body.innerText').catch(() => ''));
    throw error;
  } finally {
    await app.close();
    await fs.writeFile(
      path.join(output, 'tools-smoke.json'),
      JSON.stringify({ ok, checks }, null, 2),
    );
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
