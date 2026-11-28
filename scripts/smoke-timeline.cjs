// Windows: node scripts/smoke-timeline.cjs <Stillroom.exe> <output folder> <Python with engine requirements>
// Seed a disposable catalogue with thirty years of dates. Exercise the desktop controls and real worker.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { launch, quote, waitFor } = require('./smoke-desktop.cjs');

async function main() {
  const [binary, folder, python] = process.argv.slice(2);
  if (!binary || !folder || !python)
    throw Error('Pass the executable, result folder and Python interpreter.');
  const output = path.resolve(folder),
    profile = await fs.mkdtemp(path.join(os.tmpdir(), 'Stillroom-Timeline-'));
  await fs.mkdir(output, { recursive: true });
  execFileSync(path.resolve(python), [path.join(__dirname, 'smoke-timeline-fixture.py'), profile], {
    windowsHide: true,
  });
  let app;
  const checks = [];
  const pass = (message) => {
    checks.push(message);
    console.log(message);
  };
  const elem = (selector) => 'document.querySelector(' + quote(selector) + ')';
  const range = 'input[aria-label="Timeline date"]';
  const month = 'select[aria-label="Jump to month"]';
  const collection = '[aria-label="Timeline collection"]';
  const choose = async (selector, value, event = 'change') => {
    await app.ready(elem(selector));
    await app.evaluate(
      '(()=>{const e=' +
        elem(selector) +
        ';e.value=' +
        quote(value) +
        ';e.dispatchEvent(new Event(' +
        quote(event) +
        ',{bubbles:true}))})()',
    );
  };
  // Segmented controls: press the option and wait until it reports itself checked.
  const segment = async (group, value) => {
    const option = group + ' [role=radio][data-value=' + quote(value) + ']';
    await app.ready(elem(option));
    await app.evaluate(elem(option) + '.click()');
    await app.ready(elem(option) + '.getAttribute("aria-checked")==="true"');
  };
  const firstPhoto = () => app.evaluate(elem('.photo-tile') + '.title');
  const onePhoto = () => app.ready('document.querySelectorAll(".photo-tile").length===1');
  const notBusy = () => app.ready('!document.querySelector("dialog[open]")');
  try {
    app = await launch(path.resolve(binary), profile);
    await app.ready(elem('.photo-tile'));
    const firstMonth = await app.evaluate(elem(month) + '.value');
    await app.evaluate('window.scrollBy(0,3500)');
    await app.ready(elem(month) + '.value!==' + quote(firstMonth));
    await app.evaluate(elem(range) + '.focus()');
    await app.pressKey('End', 'End', 35);
    await app.ready(
      elem(range) +
        '.getAttribute("aria-valuetext").includes("1990") && ' +
        elem('[data-timeline-photo="1"]'),
    );
    assert.ok(await app.evaluate('document.querySelectorAll(".photo-tile").length<150'));
    pass(
      'Continuous scroll updates the date rail. The End key seeks to January 1990 across 1,400 photos with fewer than 150 tiles mounted.',
    );
    await app.evaluate('window.scrollTo(0,0)');
    await app.button('Layout');
    await segment('[aria-label="Grid size"]', 'small');
    await segment('[aria-label="Grid layout"]', 'days');
    await app.ready(elem('[data-timeline-grid="small"] .day-title'));
    await app.shot(path.join(output, 'day-grid.png'), '.photo-tile img');
    await app.click('[aria-label="Settings"]');
    await app.button('Dark');
    await app.click('[aria-label="Close settings"]');
    await notBusy();
    await app.ready('document.documentElement.dataset.theme==="dark"');
    await app.shot(path.join(output, 'dark-grid.png'), '.photo-tile img');
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;
    app = await launch(path.resolve(binary), profile);
    await app.ready(elem('[data-timeline-grid="small"] .day-title'));
    await app.ready('document.documentElement.dataset.theme==="dark"');
    await app.click('[aria-label="Settings"]');
    await app.button('Light');
    await app.click('[aria-label="Close settings"]');
    await notBusy();
    await app.ready('document.documentElement.dataset.theme==="light"');
    await app.button('Layout');
    await segment('[aria-label="Grid size"]', 'large');
    await segment('[aria-label="Grid layout"]', 'flow');
    await app.button('Layout');
    await app.ready(elem('[data-timeline-grid="large"] .photo-tile'));
    pass(
      'Dark appearance and small day groups persisted through restart, then switched back to light appearance and the large continuous grid.',
    );
    const favourite = await firstPhoto();
    await app.click('[aria-label=' + quote('Favourite ' + favourite) + ']');
    await segment(collection, 'favourites');
    await onePhoto();
    assert.equal(await firstPhoto(), favourite);
    await app.button('Select');
    await app.click('.photo-tile');
    await app.click('.selection-bar button', 'Archive');
    await segment(collection, 'archive');
    await onePhoto();
    await app.button('Select');
    await app.click('.photo-tile');
    await app.button('Unarchive');
    await app.ready(
      'document.querySelector(".empty-small h2")?.textContent==="Your archive is empty"',
    );
    pass(
      'A starred original appeared in Favourites, moved to Archive and returned to the timeline.',
    );
    await segment(collection, 'library');
    await app.button('Filters');
    for (const person of ['River', 'Alex', 'Beach'])
      await app.click('dialog .filter-choices label', person);
    await choose('dialog .mode-label select', 'all');
    await choose('dialog .date-pair input:first-of-type', '2024-07-01', 'input');
    await choose('dialog .date-pair label:last-child input', '2024-07-31', 'input');
    await app.click('dialog .filter-form>label:has(input[type=checkbox])');
    await app.focusText('dialog .form-field input', 'Beach together');
    await app.button('Save album and apply');
    await notBusy();
    await onePhoto();
    assert.equal(await firstPhoto(), 'frame-0010.jpg');
    const album = (await app.api('albums')).find((a) => a.name === 'Beach together');
    assert.equal(album.count, 1);
    pass(
      'A saved filter for both people, the Beach tag and July 2024 included the same single member in the timeline and smart album.',
    );
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".tool-actions button")).find(b=>b.innerText.includes("Filters"))',
      'filter button',
    );
    await app.button('Clear filters');
    await app.button('Apply filters');
    await notBusy();
    await app.focusText('.search-box input', 'frame-001');
    await app.ready(elem('.results-count'));
    await app.button('Layout');
    await app.click('.layout-settings label:has(input[type=checkbox])');
    await app.click('.tile-badge', '2 shots');
    await app.click('[aria-label="Use frame-0011.jpg as top pick"]');
    await notBusy();
    await app.ready(elem('button[title="frame-0011.jpg"] .tile-badge'));
    await app.click('.layout-settings label:has(input[type=checkbox])');
    await app.button('Select');
    await app.click('button[title="frame-0010.jpg"]');
    await app.click('button[title="frame-0011.jpg"]');
    await app.button('Change date');
    await choose('dialog input[type=date]', '2001-04-12', 'input');
    await app.button('Save date');
    await notBusy();
    await waitFor(
      async () =>
        (await app.api('photos', { query: 'frame-0010' })).items[0].captured.startsWith(
          '2001-04-12',
        ),
      'new capture date',
    );
    assert.equal((await app.api('albums')).find((a) => a.id === album.id).count, 0);
    pass(
      'A burst collapsed into a stack and accepted a new top pick. Editing both catalogue dates removed the two photos from July while preserving both originals.',
    );
    await app.button('Import photos');
    await app.focusText('input[name=source]', path.join(profile, 'Camera'));
    await app.button('Index folder');
    await notBusy();
    await app.ready('Array.from(' + elem(month) + '.options).some(o=>o.text==="February 1986")');
    const feb = await app.evaluate(
      'Array.from(' + elem(month) + '.options).find(o=>o.text==="February 1986").value',
    );
    await choose(month, feb);
    await app.ready(elem('.photo-tile[title="fresh-1.jpg"]'));
    await app.shot(path.join(output, 'timeline-seek.png'), '.photo-tile img');
    pass(
      'Importing new dated photographs through the desktop form added February 1986 immediately and the month control reached the new files.',
    );
    assert.deepEqual(app.failures, []);
    await fs.writeFile(
      path.join(output, 'timeline.json'),
      JSON.stringify({ passed: true, checks }, null, 2),
    );
  } catch (error) {
    if (app) {
      await app.shot(path.join(output, 'timeline-failure.png')).catch(() => {});
      console.error(await app.evaluate('document.body.innerText').catch(() => ''));
    }
    throw error;
  } finally {
    if (app) await app.close();
  }
}
main().catch((e) => {
  console.error(e.stack || e);
  process.exitCode = 1;
});
