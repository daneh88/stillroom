// Windows: node scripts/smoke-desktop.cjs <installed Stillroom.exe> [output-folder] [python.exe]
// Node 22+ and a Python interpreter with Pillow. Test photos and data are isolated per run.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { spawn, execFileSync } = require('node:child_process');
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const quote = JSON.stringify;

async function waitFor(check, label, timeout = 20000) {
  const start = Date.now();
  let reason;
  do {
    try {
      const ok = await check();
      if (ok) return ok;
    } catch (err) {
      reason = err.message;
    }
    await delay(120);
  } while (Date.now() - start < timeout);
  throw Error('Timed out waiting for ' + label + (reason ? ' (' + reason + ')' : ''));
}

async function freePort() {
  const server = net.createServer();
  await new Promise((resolve, reject) =>
    server.once('error', reject).listen(0, '127.0.0.1', resolve),
  );
  const port = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return port;
}

async function launch(exe, scratch) {
  const port = await freePort();
  const child = spawn(exe, [], {
    stdio: 'ignore',
    windowsHide: true,
    env: {
      ...process.env,
      STILLROOM_DATA_DIR: path.join(scratch, 'Catalogue'),
      WEBVIEW2_USER_DATA_FOLDER: path.join(scratch, 'WebView2'),
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: '--remote-debugging-port=' + port,
    },
  });
  let launchError;
  child.on('error', (err) => {
    launchError = err;
  });
  let ws;
  const close = async () => {
    ws?.close();
    if (!child.pid || child.exitCode !== null || child.signalCode) return;
    try {
      execFileSync(
        'powershell.exe',
        [
          '-NoProfile',
          '-NonInteractive',
          '-Command',
          '(Get-Process -Id ' + Number(child.pid) + ' -ErrorAction Stop).CloseMainWindow()',
        ],
        { windowsHide: true, timeout: 8000, stdio: 'ignore' },
      );
      await waitFor(
        () => child.exitCode !== null || child.signalCode,
        'test window to close',
        8000,
      );
    } catch {
      if (child.exitCode === null && !child.signalCode) child.kill();
      await waitFor(() => child.exitCode !== null || child.signalCode, 'test process exit');
    }
  };
  try {
    const page = await waitFor(
      async () => {
        if (launchError) throw launchError;
        if (child.exitCode !== null)
          throw Error('Stillroom exited; check for another open instance.');
        const pages = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
        return pages.find((p) => p.type === 'page' && /tauri\.localhost/.test(p.url));
      },
      'packaged WebView2 target',
      45000,
    );
    ws = new WebSocket(page.webSocketDebuggerUrl);
    const pending = new Map(),
      failures = [];
    let sequence = 0;
    ws.onmessage = (event) => {
      const reply = JSON.parse(event.data);
      if (reply.id && pending.has(reply.id)) {
        const finish = pending.get(reply.id);
        pending.delete(reply.id);
        finish(reply);
      } else if (reply.method === 'Runtime.exceptionThrown') {
        const d = reply.params.exceptionDetails;
        failures.push(d.exception?.description || d.text);
      } else if (reply.method === 'Network.requestWillBeSent') {
        const url = new URL(reply.params.request.url);
        if (
          ['http:', 'https:'].includes(url.protocol) &&
          !['tauri.localhost', 'ipc.localhost', 'stillmedia.localhost'].includes(url.hostname)
        ) {
          failures.push('Unexpected WebView network request to ' + url.origin);
        }
      }
    };
    await new Promise((resolve, reject) => {
      ws.onopen = resolve;
      ws.onerror = reject;
    });
    const send = (method, params = {}) =>
      new Promise((resolve, reject) => {
        const id = ++sequence;
        const timeout = setTimeout(() => {
          pending.delete(id);
          reject(Error(method + ' timed out'));
        }, 25000);
        pending.set(id, (reply) => {
          clearTimeout(timeout);
          if (reply.error) reject(Error(reply.error.message));
          else resolve(reply.result);
        });
        ws.send(JSON.stringify({ id, method, params }));
      });
    const evaluate = async (expression) => {
      const out = await send('Runtime.evaluate', {
        expression,
        awaitPromise: true,
        returnByValue: true,
      });
      if (out.exceptionDetails)
        throw Error(out.exceptionDetails.exception?.description || out.exceptionDetails.text);
      return out.result.value;
    };
    await send('Runtime.enable');
    await send('Page.enable');
    await send('Network.enable');
    await send('Emulation.setDeviceMetricsOverride', {
      width: 1440,
      height: 900,
      deviceScaleFactor: 1,
      mobile: false,
    });
    const select = (selector, content) =>
      'Array.from(document.querySelectorAll(' +
      quote(selector) +
      ')).find(e=>e.getClientRects().length && !e.disabled' +
      (content === undefined ? '' : ' && e.innerText.trim()===' + quote(content)) +
      ')';
    const clickWhere = async (expr, label) => {
      const point = await waitFor(
        () =>
          evaluate(
            '(()=>{const e=' +
              expr +
              '; if(!e)return null; e.scrollIntoView({block:"nearest",behavior:"instant"});const r=e.getBoundingClientRect();' +
              'const x=r.left+r.width/2,y=r.top+r.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:null})()',
          ),
        label,
      );
      await send('Input.dispatchMouseEvent', {
        type: 'mousePressed',
        ...point,
        button: 'left',
        clickCount: 1,
      });
      await send('Input.dispatchMouseEvent', {
        type: 'mouseReleased',
        ...point,
        button: 'left',
        clickCount: 1,
      });
    };
    const click = (selector, content) => clickWhere(select(selector, content), content || selector);
    const button = (label) => click('button', label);
    const focusText = async (selector, value) => {
      await click(selector);
      // A dialog that has just opened may move focus to its first button after the
      // click lands; put focus back on the field that was clicked before typing.
      await evaluate(
        '(()=>{const e=' +
          select(selector) +
          ';if(document.activeElement!==e)e.focus();e.select()})()',
      );
      await send('Input.insertText', { text: value });
    };
    const api = (method, params = {}) =>
      evaluate('window.__TAURI_INTERNALS__.invoke("api",' + quote({ method, params }) + ')');
    const ready = (expression) => waitFor(() => evaluate(expression), expression);
    const shot = async (destination, selector) => {
      await evaluate('document.fonts.ready.then(()=>true)');
      if (selector)
        await ready(
          '(()=>{const a=Array.from(document.querySelectorAll(' +
            quote(selector) +
            ')).filter(e=>{const r=e.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight});return a.length>0&&a.every(e=>e.complete&&e.naturalWidth>0)})()',
        );
      await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 0, y: 0 });
      await evaluate(
        'new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))',
      );
      const img = await send('Page.captureScreenshot', {
        format: 'png',
        captureBeyondViewport: false,
        fromSurface: true,
      });
      await fs.writeFile(destination, Buffer.from(img.data, 'base64'));
    };
    const pressKey = async (key, code, virtualKey) => {
      const params = {
        key,
        code,
        windowsVirtualKeyCode: virtualKey,
        nativeVirtualKeyCode: virtualKey,
      };
      await send('Input.dispatchKeyEvent', { type: 'keyDown', ...params });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', ...params });
    };
    return {
      click,
      clickWhere,
      button,
      focusText,
      pressKey,
      ready,
      evaluate,
      api,
      shot,
      close,
      failures,
    };
  } catch (err) {
    await close();
    throw err;
  }
}

async function main() {
  const [executable, outputPath, interpreter] = process.argv.slice(2);
  if (process.platform !== 'win32' || !executable)
    throw Error(
      'Usage: node smoke-desktop.cjs <installed Stillroom.exe> [output-folder] [python.exe]',
    );
  const exe = path.resolve(executable);
  await fs.access(exe);
  const scratch = await fs.mkdtemp(path.join(os.tmpdir(), 'Stillroom-QA-'));
  const output = outputPath ? path.resolve(outputPath) : path.join(scratch, 'screenshots');
  const source = path.join(scratch, 'Photographs');
  await fs.mkdir(output, { recursive: true });
  const fixture = JSON.parse(
    execFileSync(interpreter || 'python', [path.join(__dirname, 'smoke-fixtures.py'), source], {
      encoding: 'utf8',
      windowsHide: true,
    }),
  );
  const log = { scratch, output, checks: [] };
  const pass = (message) => {
    log.checks.push(message);
    console.log(message);
  };
  let app;
  const screenshot = (name, selector) => app.shot(path.join(output, name + '.png'), selector);
  const nav = async (name) => {
    await app.click('[data-nav=' + name + ']');
    await app.ready(
      'document.querySelector("main")?.getAttribute("aria-label")===' +
        quote(name[0].toUpperCase() + name.slice(1)),
    );
  };
  const closeDialog = () => app.ready('!document.querySelector("dialog[open]")');
  const groups = () => app.api('people');
  const named = async (name) => (await groups()).find((p) => p.name === name);
  const unknownCard = (faceId) =>
    'Array.from(document.querySelectorAll(".unknown-main")).find(b=>' +
    'decodeURIComponent(b.querySelector("img").src).split(/[?#]/)[0].endsWith("/face/' +
    Number(faceId) +
    '"))';
  const nameGroup = (faceId) =>
    app.clickWhere(
      'Array.from(' +
        unknownCard(faceId) +
        '?.closest(".unknown-card")?.querySelectorAll("button") ?? []).find(b=>b.innerText.trim()==="Name group")',
      'Name group',
    );
  const expectNamingList = async (faceId, remaining) => {
    await app.ready('document.querySelector(".people-head h1")?.innerText==="People"');
    await app.ready('!(' + unknownCard(faceId) + ')');
    if (remaining) {
      await app.ready(
        'document.querySelector(".review-section h2")?.innerText==="Needs a name" && ' +
          'Number(document.querySelector(".review-section .pill")?.innerText)===' +
          remaining,
      );
      await app.ready(`(()=>{
        const next=document.activeElement;
        if(!next?.closest(".unknown-card") || next.innerText.trim()!=="Name group") return false;
        const box=next.getBoundingClientRect();
        return box.top>=0 && box.bottom<=innerHeight && next.contains(document.elementFromPoint(
          box.left+box.width/2,box.top+box.height/2));
      })()`);
    } else {
      await app.ready('!document.querySelector(".unknown-card")');
      await app.ready('document.activeElement===document.querySelector(".people-head h1")');
    }
  };
  try {
    app = await launch(exe, scratch);
    await app.ready('document.querySelector(".welcome")');
    assert.equal((await app.api('status')).total, 0);
    await screenshot('first-launch', '.welcome img');
    await app.click('[data-import=open]');
    await app.focusText('input[name=source]', source);
    await app.button('Index folder');
    await closeDialog();
    const status = await waitFor(
      async () => {
        const s = await app.api('status');
        return s.total === fixture.total && s.job.state === 'idle' && s;
      },
      'real import and bundled face analysis',
      120000,
    );
    assert.equal(status.job.errors, 0, status.job.message);
    assert.equal(status.roots[0].path.toLowerCase(), source.toLowerCase());
    assert.equal(status.exact, 2);
    assert.ok(status.similar >= 1);
    await app.ready('document.querySelectorAll(".photo-tile").length===' + fixture.total);
    await app.ready(
      '!document.querySelector(".job-bar") && document.querySelector(".library-button small")?.innerText.includes(" photos")',
    );
    await screenshot('timeline', '.photo-tile img');
    pass(
      'Empty first launch, import through the visible path field, thumbnail decoding and timeline.',
    );

    const search = 'input[aria-label="Search your library"]';
    await app.focusText(search, 'harbour');
    await app.ready('document.querySelectorAll(".photo-tile").length===2');
    await app.click('[title="harbour.jpg"]');
    await app.ready(
      'Array.from(document.querySelectorAll("dialog img")).some(i=>i.complete&&i.naturalWidth>100)',
    );
    await app.ready('document.querySelector("dialog")?.innerText.includes("harbour.jpg")');
    await screenshot('preview', 'dialog img');
    await app.click('[aria-label="Close preview"]');
    pass('Filename search and full-photo preview with real JPEG and metadata.');

    await nav('folders');
    await app.ready('document.querySelectorAll(".folder-card").length===4');
    await screenshot('folders', '.folder-card img');
    assert.ok(
      await app.evaluate(`Array.from(document.querySelectorAll(".folder-card")).every(card=>{
      const cover=card.querySelector(".folder-cover"), image=cover.querySelector("img");
      const bottom=["clip","hidden"].includes(getComputedStyle(cover).overflowY)
        ? cover.getBoundingClientRect().bottom : image.getBoundingClientRect().bottom;
      return bottom<=card.querySelector(".folder-info").getBoundingClientRect().top+1;
    })`),
      'Folder cover must leave its caption legible',
    );
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".folder-card")).find(b=>b.innerText.includes("Coastal walks"))',
      'physical folder',
    );
    await app.ready(
      'document.querySelector(".folder-detail") && document.querySelectorAll(".photo-tile").length===6',
    );
    pass('Physical folder browse and its six original photographs.');

    await nav('people');
    const allPhotos = (await app.api('photos', { limit: 100 })).items;
    const byName = Object.fromEntries(allPhotos.map((p) => [p.name, p]));
    const byPhoto = new Map();
    for (const group of await groups()) {
      for (const face of await app.api('person_faces', { id: group.id }))
        byPhoto.set(face.photoId, group);
    }
    const repeat = byPhoto.get(byName['indoors.jpg'].id);
    assert.equal(repeat?.id, byPhoto.get(byName['outdoors.jpg'].id)?.id);
    assert.equal(repeat.count, 2);
    for (const [file, name] of [
      ['indoors.jpg', 'Rowan'],
      ['beach.jpg', 'Maya'],
      ['ada.jpg', 'Ada'],
    ]) {
      const group = byPhoto.get(byName[file].id);
      const remaining = (await groups()).filter((p) => !p.name).length - 1;
      if (name === 'Rowan') {
        await app.clickWhere(unknownCard(group.faceId), 'unnamed group ' + file);
        await app.button('Name person');
      } else {
        await nameGroup(group.faceId);
      }
      await app.focusText('dialog input', name);
      await app.button('Save name');
      await closeDialog();
      await waitFor(() => named(name), 'saved name ' + name);
      await expectNamingList(group.faceId, remaining);
    }
    await app.ready('document.querySelectorAll(".person-card").length===3');
    await screenshot('people', '.person-card img, .unknown-card img');
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".person-card")).find(b=>b.innerText.includes("Rowan"))',
      'Rowan',
    );
    await app.click('.face-review summary');
    await app.button('Separate');
    await app.button('Separate face');
    await closeDialog();
    await waitFor(async () => (await named('Rowan'))?.count === 1, 'split reflected in catalogue');
    await app.button('All people');
    const splitGroup = (await groups()).find(
      (g) => !g.name && ![...byPhoto.values()].some((old) => g.id === old.id),
    );
    assert.ok(splitGroup);
    await app.clickWhere(unknownCard(splitGroup.faceId), 'separated face group');
    await app.button('Merge');
    await app.ready('document.querySelector("dialog select")');
    await app.evaluate(
      '(()=>{const s=document.querySelector("dialog select");s.value=' +
        quote(String(repeat.id)) +
        ';s.dispatchEvent(new Event("change",{bubbles:true}));return true})()',
    );
    await app.button('Merge groups');
    await closeDialog();
    await waitFor(async () => (await named('Rowan'))?.count === 2, 'merge reflected in catalogue');
    await app.focusText(search, 'Rowan');
    await app.ready('document.querySelector(".results-count")?.innerText.includes("2 results")');
    pass(
      'Naming from an unnamed profile or a group card returns to the updated naming list. Grouping, split, manual merge and person-name search also work.',
    );

    await nav('duplicates');
    await app.ready('document.querySelectorAll(".compare-card").length===2');
    assert.equal(
      await app.evaluate('document.querySelectorAll(".compare-card[aria-pressed=true]").length'),
      0,
    );
    assert.ok(
      await app.evaluate(
        'Array.from(document.querySelectorAll(".review-actions button")).find(b=>b.innerText.includes("Recycle"))?.disabled',
      ),
    );
    await screenshot('duplicates', '.compare-card img');
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".tabs button")).find(b=>b.innerText.includes("Similar photos"))',
      'similar photos',
    );
    await app.ready(
      'document.querySelector(".pair-heading")?.innerText.includes("Visually similar")',
    );
    await app.button('Keep both');
    await app.ready('document.querySelector(".notice")?.innerText.includes("Both copies kept")');
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".tabs button")).find(b=>b.innerText.includes("Exact copies"))',
      'exact copies',
    );
    await app.ready(
      'document.querySelector(".pair-heading")?.innerText.includes("Identical file")',
    );
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".compare-card")).find(b=>!b.getAttribute("aria-label").includes("-extra.jpg"))',
      'retain original',
    );
    await app.button('Recycle other copy');
    await app.ready('document.querySelectorAll(".file-decision code").length===2');
    const [discard, retain] = await app.evaluate(
      'Array.from(document.querySelectorAll(".file-decision code"),e=>e.textContent.trim())',
    );
    // Only the disposable extra created by this run may pass the confirmation.
    assert.equal(path.dirname(discard), path.join(source, 'Shared copies'));
    assert.ok(['harbour-extra.jpg', 'fields-extra.jpg'].includes(path.basename(discard)));
    assert.equal(path.dirname(retain), path.join(source, 'Village life'));
    const original = await fs.readFile(retain);
    assert.deepEqual(await fs.readFile(discard), original);
    await app.button('Move to Recycle Bin');
    await closeDialog();
    await assert.rejects(fs.access(discard), { code: 'ENOENT' });
    assert.deepEqual(await fs.readFile(retain), original);
    await waitFor(
      async () => (await app.api('status')).total === fixture.total - 1,
      'recycle reflected in library',
    );
    pass(
      'Similar review, keep both, exact review, verified disposable copy sent to Recycle Bin, original preserved.',
    );
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;
    app = await launch(exe, scratch);
    await app.ready('document.querySelector(".photo-tile")');
    const restored = await app.api('status');
    assert.equal(restored.total, fixture.total - 1);
    assert.equal(restored.exact, 1);
    assert.equal(restored.similar, status.similar - 1);
    assert.equal((await named('Rowan')).count, 2);
    await app.ready('document.querySelectorAll(".photo-tile").length===' + restored.total);
    pass(
      'Independent application restart retains indexed files, duplicate decisions and named face groups.',
    );
    const camera = path.join(scratch, 'Camera'),
      managed = path.join(scratch, 'Organised');
    const cameraFile = path.join(camera, 'postcard.jpg');
    await fs.mkdir(camera);
    await fs.mkdir(managed);
    await fs.copyFile(path.join(source, 'Village life', 'harbour.jpg'), cameraFile);
    const sourceBytes = await fs.readFile(cameraFile);
    await app.click('[data-import=open]');
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".import-choices button")).find(b=>b.innerText.includes("Create dated folders"))',
      'copy mode',
    );
    await app.focusText('input[name=source]', camera);
    await app.focusText('input[name=destination]', managed);
    await app.button('Copy and index');
    await closeDialog();
    await waitFor(async () => {
      const s = await app.api('status');
      return s.job.state === 'idle' && s.total === restored.total + 1 && !s.job.errors;
    }, 'dated copy import');
    assert.deepEqual(
      await fs.readFile(path.join(managed, '2025', '09', '13', 'postcard.jpg')),
      sourceBytes,
    );
    assert.deepEqual(await fs.readFile(cameraFile), sourceBytes);
    pass('Dated copy import through the desktop form preserves both source and destination bytes.');
    await app.click('.library-button');
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".sources>div")).find(row=>row.querySelector("code")?.textContent===' +
        quote(camera) +
        ')?.querySelector("button")',
      'remove disposable source',
    );
    await app.ready(
      'document.querySelector(".remove-confirm code")?.textContent===' + quote(camera),
    );
    await app.button('Remove source');
    await waitFor(async () => {
      const s = await app.api('status');
      return s.total === restored.total && s.roots.length === 1 && s.roots[0].path === source;
    }, 'removed source leaves earlier library intact');
    assert.deepEqual(await fs.readFile(cameraFile), sourceBytes);
    assert.deepEqual(
      await fs.readFile(path.join(managed, '2025', '09', '13', 'postcard.jpg')),
      sourceBytes,
    );
    pass(
      'Removing a source through Library activity preserves originals, managed copies, and the other library source.',
    );
    await app.click('dialog [aria-label="Close"]');
    await closeDialog();

    await nav('people');
    const rowanBefore = await named('Rowan');
    for (const useSuggestion of [true, false]) {
      const queue = (await groups()).filter((g) => !g.name);
      const group = queue[0];
      assert.ok(group, 'A disposable unnamed face group is available');
      await nameGroup(group.faceId);
      await app.focusText('dialog input', useSuggestion ? 'Row' : '  rOwAn  ');
      if (useSuggestion) await app.click('button[aria-label="Assign to Rowan"]');
      else await app.button('Assign to existing person');
      await closeDialog();
      await expectNamingList(group.faceId, queue.length - 1);
      assert.equal((await named('Rowan')).id, rowanBefore.id);
      const assigned = await app.api('person_faces', { id: rowanBefore.id });
      assert.ok(
        assigned.some((face) => face.id === group.faceId),
        'The chosen group belongs to Rowan',
      );
    }
    assert.equal((await groups()).filter((p) => p.name.trim().toLowerCase() === 'rowan').length, 1);
    assert.ok((await named('Rowan')).count > rowanBefore.count);
    pass(
      'Choosing an existing name suggestion or submitting a case-insensitive match returns to the naming list and merges each group into the existing Rowan identity.',
    );

    await nav('tags');
    await app.ready('document.querySelector(".tag-card")');
    await screenshot('tags');
    const tagName = await app.evaluate('document.querySelector(".tag-card strong").innerText');
    await app.click('.tag-card');
    await app.ready('document.querySelector(".page-head h1")?.innerText===' + quote(tagName));
    await app.click('.photo-tile');
    await app.ready(
      'Array.from(document.querySelectorAll(".photo-tags button")).some(b=>b.innerText.toLowerCase().startsWith(' +
        quote(tagName.toLowerCase()) +
        '))',
    );
    await app.click('.photo-tags button');
    await closeDialog();
    await app.ready(
      'document.querySelector(".back-link")?.innerText==="All tags" && document.querySelector(".photo-tile")',
    );
    await app.focusText(search, tagName);
    await app.ready(
      'document.querySelector(".results-count")&&document.querySelector(".photo-tile")',
    );
    pass(
      'Automatic tags browse and filter real photos, appear in the preview and match a library search.',
    );

    await nav('timeline');
    const watched = path.join(source, 'Coastal walks', 'watch-acceptance.jpg');
    const dog = path.join(source, 'Coastal walks', 'dog.jpg');
    await fs.copyFile(dog, watched);
    await waitFor(
      () => app.evaluate('!!document.querySelector(".photo-tile[title=\'watch-acceptance.jpg\']")'),
      'automatic appearance of external addition',
      90000,
    );
    await fs.unlink(watched);
    await waitFor(
      () =>
        app.evaluate(
          '!document.querySelector(".photo-tile[title=\'watch-acceptance.jpg\']") && document.querySelectorAll(".photo-tile").length===' +
            restored.total,
        ),
      'automatic disappearance of external removal',
      90000,
    );
    pass(
      'External file addition and deletion appear on the mounted timeline via Windows notifications without reloading or requesting a scan.',
    );

    await nav('duplicates');
    await app.ready('document.querySelectorAll(".compare-card").length===2');
    const protectedPaths = await app.evaluate(
      'Array.from(document.querySelectorAll(".compare-card"),b=>b.getAttribute("aria-label").slice(5))',
    );
    assert.equal(protectedPaths.length, 2);
    await app.button('Keep both');
    await app.ready('document.querySelector(".notice")?.innerText.includes("Both copies kept")');
    await nav('timeline');
    const extras = ['alpha', 'bravo'].map((s) =>
      path.join(source, 'Shared copies', 'bulk-dog-' + s + '.jpg'),
    );
    const dogBytes = await fs.readFile(dog);
    const near = path.join(source, 'Shared copies', 'coast-small.jpg'),
      nearBytes = await fs.readFile(near);
    for (const extra of extras) await fs.copyFile(dog, extra);
    await waitFor(
      () =>
        app.evaluate(
          'document.querySelectorAll(".photo-tile").length===' +
            String(restored.total + extras.length) +
            ' && !document.querySelector(".job-bar")',
        ),
      'external duplicate additions',
      90000,
    );
    await nav('duplicates');
    await app.button('Review all exact copies');
    await app.ready('document.querySelector(".bulk-total")?.innerText.includes("2 files")');
    assert.deepEqual(
      (
        await app.evaluate(
          'Array.from(document.querySelectorAll(".bulk-samples li code:first-of-type"),e=>e.innerText)',
        )
      ).sort(),
      [dog, dog].sort(),
    );
    assert.deepEqual(
      (
        await app.evaluate(
          'Array.from(document.querySelectorAll(".bulk-samples li code:last-of-type"),e=>e.innerText)',
        )
      ).sort(),
      [...extras].sort(),
    );
    await app.button('Cancel');
    for (const file of extras) assert.deepEqual(await fs.readFile(file), dogBytes);
    await app.button('Review all exact copies');
    await app.button('Recycle 2 files');
    await app.ready(
      'document.querySelector(".modal-heading h2")?.innerText==="Exact-copy clean-up" && document.querySelector("dialog")?.innerText.includes("0 skipped")',
    );
    await app.click('dialog .modal-actions button', 'Close');
    for (const file of extras) await assert.rejects(fs.access(file), { code: 'ENOENT' });
    assert.deepEqual(await fs.readFile(dog), dogBytes);
    assert.deepEqual(await fs.readFile(near), nearBytes);
    assert.deepEqual(await fs.readFile(protectedPaths[0]), await fs.readFile(protectedPaths[1]));
    pass(
      'Bulk exact preview selects the two newly added copies, cancellation preserves them and confirmation recycles both while keeping the original, near match and protected pair.',
    );
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;

    const family = path.join(scratch, 'Later imports');
    const first = path.join(family, 'First folder'),
      second = path.join(family, 'Second folder');
    await fs.mkdir(first, { recursive: true });
    await fs.mkdir(second);
    const portraits = path.join(__dirname, '..', 'tests', 'fixtures', 'faces');
    await fs.copyFile(path.join(portraits, 'indoors.jpg'), path.join(first, 'first-portrait.jpg'));
    await fs.copyFile(
      path.join(portraits, 'outdoors.jpg'),
      path.join(second, 'later-portrait.jpg'),
    );
    await fs.copyFile(path.join(portraits, 'beach.jpg'), path.join(second, 'another-person.jpg'));
    const importPortraits = async (folder, expected) => {
      await app.ready('document.querySelector(".welcome,.photo-tile")');
      await app.click('[data-import=open]');
      await app.focusText('input[name=source]', folder);
      await app.button('Index folder');
      await closeDialog();
      await waitFor(
        async () => {
          const s = await app.api('status');
          return s.job.state === 'idle' && s.total === expected && !s.job.errors;
        },
        'portrait import',
        90000,
      );
    };
    app = await launch(exe, family);
    await importPortraits(first, 1);
    await nav('people');
    const [firstGroup] = await groups();
    await app.clickWhere(unknownCard(firstGroup.faceId), 'first portrait');
    await app.button('Name person');
    await app.focusText('dialog input', 'Jo');
    await app.button('Save name');
    await closeDialog();
    assert.equal((await named('Jo')).count, 1);
    await expectNamingList(firstGroup.faceId, 0);

    const albumName = 'Days with Jo',
      renamedAlbum = 'Family album';
    const openAlbum = (name) => app.click('.album-card[aria-label="Open ' + name + '"]');
    const expectAlbum = async (name, files) => {
      await app.ready('document.querySelector(".album-detail h1")?.innerText===' + quote(name));
      await app.ready(
        'JSON.stringify(Array.from(document.querySelectorAll(".photo-tile"),e=>e.title).sort())===' +
          quote(JSON.stringify([...files].sort())),
      );
      await app.ready(
        'document.querySelector("[data-album-count]")?.textContent.includes(' +
          quote(files.length + ' photo' + (files.length === 1 ? '' : 's')) +
          ')',
      );
    };
    const chooseJo = () => app.click('dialog label:has(input[aria-label="Jo"])');
    const pickAlbumPhoto = async (action, file) => {
      await app.button(action);
      await app.focusText('input[aria-label="Search photos"]', file);
      await app.click('dialog button[aria-label="Select ' + file + '"]');
      await app.button(action === 'Add photos' ? 'Add to album' : 'Remove from album');
      await closeDialog();
    };
    await nav('albums');
    await app.button('New album');
    await app.focusText('input[name=albumName]', albumName);
    await chooseJo();
    await app.button('Create album');
    await closeDialog();
    await expectAlbum(albumName, ['first-portrait.jpg']);
    const [album] = await app.api('albums');
    assert.equal(album.name, albumName);
    assert.deepEqual(album.personIds, [firstGroup.id]);
    pass(
      'Creating a people album through the form immediately includes the existing matching portrait.',
    );
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;
    app = await launch(exe, family);
    await app.ready('document.querySelector(".photo-tile")');
    await nav('albums');
    await openAlbum(albumName);
    await expectAlbum(albumName, ['first-portrait.jpg']);
    await importPortraits(second, 3);
    await expectAlbum(albumName, ['first-portrait.jpg', 'later-portrait.jpg']);
    pass(
      'The open album acquires a new matching portrait from the second import and excludes the unrelated face without a reload.',
    );
    await nav('people');
    await app.clickWhere(
      'Array.from(document.querySelectorAll(".person-card")).find(b=>b.innerText.includes("Jo"))',
      'Jo after the later import',
    );
    await app.ready('document.querySelectorAll(".photo-tile").length===2');
    assert.deepEqual(
      (
        await app.evaluate('Array.from(document.querySelectorAll(".photo-tile"),b=>b.title)')
      ).sort(),
      ['first-portrait.jpg', 'later-portrait.jpg'],
    );
    assert.equal((await named('Jo')).id, firstGroup.id);
    assert.equal((await groups()).filter((group) => !group.name && group.count === 1).length, 1);
    assert.deepEqual(app.failures, []);
    pass(
      'After a restart a different portrait in a second import automatically joins the previously named Jo group; a different person remains unnamed.',
    );
    await app.click('.photo-tile[title="later-portrait.jpg"]');
    await app.button('People in photo');
    await app.click('.face-choices button', 'Jo');
    await app.click('[data-confirm-recognition-example]');
    const importedPortrait = (await app.api('photos')).items.find(
      (p) => p.name === 'later-portrait.jpg',
    );
    await waitFor(
      async () =>
        (await app.api('photo_people', { id: importedPortrait.id }))[0].canConfirmExample === false,
      'automatic assignment to become an explicit reference',
    );
    await app.click('[aria-label="Close people editor"]');
    await app.click('[aria-label="Close preview"]');
    await closeDialog();
    pass(
      'Explicitly confirming an automatically named face saves it as an example while retaining its photo and album membership.',
    );

    await nav('albums');
    await openAlbum(albumName);
    await pickAlbumPhoto('Add photos', 'another-person.jpg');
    const allPortraits = ['first-portrait.jpg', 'later-portrait.jpg', 'another-person.jpg'];
    await expectAlbum(albumName, allPortraits);
    await app.button('Edit album');
    await app.focusText('input[name=albumName]', renamedAlbum);
    await chooseJo();
    await app.button('Save changes');
    await closeDialog();
    await expectAlbum(renamedAlbum, ['another-person.jpg']);
    pass('A manually added photo survives renaming the album and switching off its person rule.');

    await nav('timeline');
    await app.click('.photo-tile[title="first-portrait.jpg"]');
    await app.button('Add to album');
    await app.click('dialog [data-add-to-album="' + album.id + '"]');
    await app.ready('!document.querySelector(\'dialog[open][aria-label="Add to album"]\')');
    await app.click('[aria-label="Close preview"]');
    await closeDialog();
    await nav('albums');
    await openAlbum(renamedAlbum);
    await expectAlbum(renamedAlbum, ['another-person.jpg', 'first-portrait.jpg']);
    await app.button('Edit album');
    await chooseJo();
    await app.button('Save changes');
    await closeDialog();
    await expectAlbum(renamedAlbum, allPortraits);
    await screenshot('album-detail', '.photo-tile img');
    pass(
      'Adding from the photo preview works in a manual album; a manual photo which also matches a person appears exactly once.',
    );

    await pickAlbumPhoto('Remove photos', 'later-portrait.jpg');
    await expectAlbum(renamedAlbum, ['another-person.jpg', 'first-portrait.jpg']);
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;
    app = await launch(exe, family);
    await app.ready('document.querySelector(".photo-tile")');
    await nav('albums');
    await openAlbum(renamedAlbum);
    await expectAlbum(renamedAlbum, ['another-person.jpg', 'first-portrait.jpg']);
    const [reopened] = await app.api('albums');
    assert.deepEqual(reopened.personIds, [firstGroup.id]);
    await pickAlbumPhoto('Add photos', 'later-portrait.jpg');
    await expectAlbum(renamedAlbum, allPortraits);
    pass(
      'Manual additions, the chosen person and an excluded automatic photo survive a restart; the excluded photo can be added back.',
    );

    const manualAlbum = 'Hand-picked favourites';
    await nav('timeline');
    await app.click('.photo-tile[title="another-person.jpg"]');
    await app.button('Add to album');
    await app.button('New album');
    await app.focusText('dialog[aria-label="Add to album"] input', manualAlbum);
    await app.button('Create and add photo');
    await app.ready(
      'document.querySelector(".album-notice")?.textContent.includes(' + quote(manualAlbum) + ')',
    );
    await app.click('[aria-label="Close preview"]');
    await closeDialog();
    await nav('albums');
    await app.ready('document.querySelectorAll(".album-card").length===2');
    await screenshot('albums', '.album-card img');
    await openAlbum(manualAlbum);
    await expectAlbum(manualAlbum, ['another-person.jpg']);
    await app.button('Add photos');
    await app.click('dialog button[aria-label="Select first-portrait.jpg"]');
    await app.click('dialog button[aria-label="Select later-portrait.jpg"]');
    await app.button('Add to album');
    await closeDialog();
    await expectAlbum(manualAlbum, allPortraits);
    const manual = (await app.api('albums')).find((a) => a.name === manualAlbum);
    assert.deepEqual(manual.personIds, []);
    await app.button('All albums');
    pass(
      'A manual-only album can be created from a photo preview, then receive two more selected photos in one action.',
    );

    await openAlbum(renamedAlbum);
    await app.button('Edit album');
    await app.button('Delete album…');
    await app.button('Delete album');
    await closeDialog();
    await app.ready(
      'document.querySelector("main")?.getAttribute("aria-label")==="Albums" && !document.querySelector(".album-detail") && document.querySelectorAll(".album-card").length===1',
    );
    assert.deepEqual(await app.api('albums'), [manual]);
    await nav('timeline');
    await app.ready('document.querySelectorAll(".photo-tile").length===3');
    for (const [folder, file, fixtureName] of [
      [first, 'first-portrait.jpg', 'indoors.jpg'],
      [second, 'later-portrait.jpg', 'outdoors.jpg'],
      [second, 'another-person.jpg', 'beach.jpg'],
    ]) {
      assert.deepEqual(
        await fs.readFile(path.join(folder, file)),
        await fs.readFile(path.join(portraits, fixtureName)),
      );
    }
    assert.deepEqual(app.failures, []);
    pass(
      'Deleting the disposable people album leaves the other album, all three timeline photos and their original file contents intact.',
    );
    await app.close();
    app = null;

    // A separate collection exercises the complete face-review path using
    // natural SFace results from generated portraits. No database rows are seeded.
    const reviewProfile = path.join(scratch, 'Face suggestions');
    execFileSync(
      interpreter || 'python',
      [path.join(__dirname, 'smoke-fixtures.py'), '--face-review', reviewProfile],
      { windowsHide: true },
    );
    app = await launch(exe, reviewProfile);
    await importPortraits(path.join(reviewProfile, 'First'), 1);
    await nav('people');
    const [originalGroup] = await groups();
    await app.clickWhere(unknownCard(originalGroup.faceId), 'original portrait to name');
    await app.button('Name person');
    await app.focusText('dialog input', 'Jo');
    await app.button('Save name');
    await closeDialog();
    const reviewAlbum = 'Jo’s portraits';
    await nav('albums');
    await app.button('New album');
    await app.focusText('input[name=albumName]', reviewAlbum);
    await chooseJo();
    await app.button('Create album');
    await closeDialog();
    await expectAlbum(reviewAlbum, ['named-portrait.jpg']);
    await importPortraits(path.join(reviewProfile, 'Review'), 3);
    await expectAlbum(reviewAlbum, ['named-portrait.jpg']);
    const pair = (await groups()).find((p) => !p.name && p.count === 2);
    assert.ok(pair, 'Both uncertain portraits initially belong to one unnamed group');
    const records = await app.api('photos');
    const photoId = (file) => records.items.find((p) => p.name === file).id;
    const showSuggestions = async (person = 'Jo') => {
      await nav('timeline');
      await nav('people');
      await app.clickWhere(
        'Array.from(document.querySelectorAll(".person-card")).find(b=>b.querySelector("strong").innerText===' +
          quote(person) +
          ')',
        'named group ' + person,
      );
      await app.button('Find more photos of this person');
      await app.ready(
        'document.querySelector(\'[data-strength-filter="strong"][aria-pressed="true"]\')',
      );
    };
    const chooseStrength = async (tier) => {
      await app.click('[data-strength-filter="' + tier + '"]');
      await app.ready(
        'document.querySelector(' +
          quote('[data-strength-filter="' + tier + '"][aria-pressed="true"]') +
          ')',
      );
    };
    const expectTier = async (tier, count) => {
      await app.ready(
        'document.querySelectorAll("article[data-face-id]").length===' +
          count +
          ' && document.querySelectorAll(' +
          quote('article[data-strength="' + tier + '"]') +
          ').length===' +
          count,
      );
    };
    const reviewCard = (file) => 'article[data-face-id][data-photo-id="' + photoId(file) + '"]';
    await showSuggestions();
    await app.ready(
      'document.querySelector("[data-face-suggestions]")?.innerText.includes("No strong matches right now")',
    );
    await app.ready('!document.querySelector("[data-match-badge]")');
    assert.equal((await app.api('match_suggestion_summary')).totalPending, 0);
    const openRescan = async () => {
      await nav('timeline');
      await nav('people');
      await app.click('[data-rescan-unnamed]');
      await app.ready('document.querySelector("[data-rescan-results]")');
    };
    const joId = (await named('Jo')).id;
    const scanPerson = '[data-rescan-person="' + joId + '"]';
    await openRescan();
    await app.click('[data-rescan-tier="weaker"]');
    await screenshot('rescan-unnamed', scanPerson + ' img');
    await app.click(scanPerson);
    await expectTier('weaker', 2);
    await app.click('[data-back-to-rescan]');
    await app.click('[data-rescan-tier="weaker"]');
    await app.click(scanPerson);
    await expectTier('weaker', 2);
    assert.equal((await named('Jo')).count, 1);
    pass(
      'A rescan compares existing unnamed faces across the library and opens both weaker candidates for review without assigning either.',
    );
    assert.equal(await app.evaluate('!!document.querySelector("[data-accept-all]")'), false);
    await screenshot('face-suggestions', 'article[data-face-id] img');
    await app.click('[aria-label="Open full photo small-print.jpg"]');
    await app.ready(
      'document.querySelector("dialog[open]")?.innerText.includes("small-print.jpg") && document.querySelector("dialog img")?.naturalWidth>0',
    );
    await app.click('[aria-label="Close preview"]');
    await closeDialog();
    await app.click(reviewCard('small-print.jpg') + ' button', 'Confirm');
    await waitFor(
      async () => (await named('Jo')).count === 2,
      'individual confirmation of weaker face',
    );
    await app.ready('document.querySelector("[data-match-badge]")');
    await chooseStrength('strong');
    await app.ready(
      'document.querySelector(' +
        quote(reviewCard('faded-print.jpg') + '[data-strength="strong"]') +
        ')',
    );
    assert.deepEqual(
      (await app.api('person_faces', { id: pair.id })).map((f) => f.photoId),
      [photoId('faded-print.jpg')],
    );
    await waitFor(
      async () => (await app.api('match_suggestion_summary')).totalNew === 0,
      'the displayed strong match to be marked seen',
    );
    await openRescan();
    await app.click(scanPerson);
    await expectTier('strong', 1);
    assert.equal((await app.api('match_suggestion_summary')).totalNew, 0);
    pass(
      'The rescan finds the strong match promoted by a new confirmed example even after it has been seen, without reviving its notification.',
    );
    pass(
      'Two weaker faces stay outside the default view, badge and bulk action. Confirming one individually promotes the other to a strong match.',
    );
    await app.click(reviewCard('faded-print.jpg') + ' [data-ignore-face]');
    await app.ready(
      'document.querySelector("[data-undo-ignore]") && !document.querySelector(".match-card") && !document.querySelector("dialog[open]")',
    );
    assert.equal((await app.api('match_suggestion_summary')).totalPending, 0);
    await app.click('[data-undo-ignore]');
    await app.ready('document.querySelector(' + quote(reviewCard('faded-print.jpg')) + ')');
    assert.equal((await app.api('match_suggestion_summary')).totalPending, 1);
    await app.click(reviewCard('faded-print.jpg') + ' [data-dismiss-photo]');
    await app.ready(
      'document.querySelector("[data-undo-dismiss-photo]") && !document.querySelector("[data-face-id]")',
    );
    assert.equal((await app.api('match_suggestion_summary')).totalPending, 0);
    assert.equal((await app.api('preview_match_batch', { id: (await named('Jo')).id })).count, 0);
    await app.click('[data-undo-dismiss-photo]');
    await app.ready(
      'document.querySelector(' +
        quote(reviewCard('faded-print.jpg') + '[data-strength="strong"]') +
        ')',
    );
    await app.click(reviewCard('faded-print.jpg') + ' [data-dismiss-face]');
    await app.ready(
      'document.querySelector("[data-face-suggestions]")?.innerText.includes("No suggestions right now")',
    );
    const noMatches = await app.api('rescan_unnamed_faces');
    assert.equal(noMatches.strongTotal + noMatches.weakerTotal, 0);
    const openJoProfile = async () => {
      await nav('timeline');
      await nav('people');
      await app.clickWhere(
        'Array.from(document.querySelectorAll(".person-card")).find(b=>b.querySelector("strong").innerText==="Jo")',
        'Jo profile',
      );
      await app.ready('document.querySelector("[data-choose-person-cover]")');
    };
    const automaticCover = (await named('Jo')).faceId;
    const chosenCover = (await app.api('person_faces', { id: joId })).find(
      (f) => f.id !== automaticCover,
    ).id;
    const coverImage = (faceId) =>
      'decodeURIComponent(document.querySelector(".person-avatar")?.src||"").split(/[?#]/)[0].endsWith(' +
      quote('/face/' + faceId) +
      ')';
    await openJoProfile();
    await app.click('[data-choose-person-cover]');
    await app.click('[data-cover-face="' + chosenCover + '"]');
    await screenshot('person-cover', '[data-cover-face] img');
    await app.click('[data-save-cover]');
    await closeDialog();
    await app.ready(coverImage(chosenCover));
    assert.equal((await named('Jo')).coverFaceId, chosenCover);
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;
    app = await launch(exe, reviewProfile);
    await app.ready('document.querySelector(".photo-tile")');
    await nav('people');
    await app.ready(
      'Array.from(document.querySelectorAll(".person-card")).some(c=>c.querySelector("strong")?.innerText==="Jo" && decodeURIComponent(c.querySelector("img").src).split(/[?#]/)[0].endsWith(' +
        quote('/face/' + chosenCover) +
        '))',
    );
    await openJoProfile();
    await app.ready(coverImage(chosenCover));
    await app.click('[data-choose-person-cover]');
    await app.click('[data-cover-automatic]');
    await app.click('[data-save-cover]');
    await closeDialog();
    await app.ready(coverImage(automaticCover));
    assert.equal((await named('Jo')).coverFaceId, null);
    pass(
      'A chosen cover updates the person profile immediately, appears on the People card after restart and can be reset to automatic.',
    );
    await showSuggestions();
    await app.ready(
      'document.querySelector("[data-face-suggestions]")?.innerText.includes("No suggestions right now")',
    );
    assert.equal((await named('Jo')).count, 2);
    assert.equal((await app.api('person_faces', { id: pair.id })).length, 1);
    await nav('albums');
    await openAlbum(reviewAlbum);
    await expectAlbum(reviewAlbum, ['named-portrait.jpg', 'small-print.jpg']);
    pass(
      'Confirmation updates the automatic album and persists across restart. The dismissed face stays unnamed and outside Jo’s suggestions.',
    );
    // This high-confidence import becomes the latest face in the named group.
    // The final print matches neither the first nor the latest face strongly.
    await importPortraits(path.join(reviewProfile, 'Interim'), 4);
    await expectAlbum(reviewAlbum, [
      'named-portrait.jpg',
      'small-print.jpg',
      'outdoor-portrait.jpg',
    ]);
    await importPortraits(path.join(reviewProfile, 'Later'), 5);
    await expectAlbum(reviewAlbum, [
      'named-portrait.jpg',
      'small-print.jpg',
      'outdoor-portrait.jpg',
      'later-print.jpg',
    ]);
    assert.equal((await named('Jo')).count, 4);
    assert.deepEqual(app.failures, []);
    pass(
      'A new import too dissimilar to both first and latest group portraits matches the earlier confirmed example and appears live in the album.',
    );
    await app.close();
    app = null;

    const bulkProfile = path.join(scratch, 'Bulk face review');
    execFileSync(
      interpreter || 'python',
      [path.join(__dirname, 'smoke-fixtures.py'), '--face-review', bulkProfile],
      { windowsHide: true },
    );
    const reviewFolder = path.join(bulkProfile, 'Review');
    const initialFolder = path.join(bulkProfile, 'One suggestion');
    await fs.mkdir(initialFolder);
    const weakFolder = path.join(bulkProfile, 'One weaker match');
    await fs.mkdir(weakFolder);
    await fs.rename(
      path.join(reviewFolder, 'faded-print.jpg'),
      path.join(weakFolder, 'weaker-print.jpg'),
    );
    await fs.copyFile(
      path.join(portraits, 'outdoors.jpg'),
      path.join(initialFolder, 'prior-portrait.jpg'),
    );
    await fs.copyFile(
      path.join(portraits, 'outdoors.jpg'),
      path.join(reviewFolder, 'small-print.jpg'),
    );
    for (let i = 1; i <= 104; i++) {
      await fs.copyFile(
        path.join(reviewFolder, 'small-print.jpg'),
        path.join(reviewFolder, 'test-print-' + i + '.jpg'),
      );
    }
    app = await launch(exe, bulkProfile);
    await importPortraits(path.join(bulkProfile, 'First'), 1);
    await importPortraits(initialFolder, 2);
    const nameSingleFace = async (file, name) => {
      await nav('timeline');
      await app.click('.photo-tile[title="' + file + '"]');
      await app.button('People in photo');
      await app.click('.face-choices button', 'Unnamed person');
      await app.focusText('.choose-name input', name);
      await app.button('Save person');
      await app.ready(
        'document.querySelector(".face-choices")?.innerText.includes(' + quote(name) + ')',
      );
      await app.click('[aria-label="Close people editor"]');
      await app.click('[aria-label="Close preview"]');
      await closeDialog();
    };
    // Naming one face in the viewer leaves the earlier, similar photo available to review.
    await nameSingleFace('named-portrait.jpg', 'Jo');
    const bulkPerson = await named('Jo');
    const reviewLink = '[data-review-person="' + bulkPerson.id + '"]';
    await nav('albums');
    await app.button('New album');
    await app.focusText('input[name=albumName]', reviewAlbum);
    await chooseJo();
    await app.button('Create album');
    await closeDialog();
    await expectAlbum(reviewAlbum, ['named-portrait.jpg']);
    await app.ready('document.querySelector("[data-match-badge]")');
    await nav('people');
    await app.ready(
      'document.querySelector("[data-match-notice]")?.innerText.includes("New suggested matches")',
    );
    await app.click(reviewLink);
    await app.ready(
      'document.querySelectorAll(".match-card").length===1 && !document.querySelector("[data-match-badge]")',
    );
    const firstSeen = await app.evaluate(
      'Number(document.querySelector(".match-card").dataset.faceId)',
    );
    assert.equal((await app.api('match_suggestion_summary')).totalPending, 1);
    await nav('timeline');
    await importPortraits(reviewFolder, 107);
    await importPortraits(weakFolder, 108);
    await app.ready('document.querySelector("[data-match-badge]")');
    await nav('people');
    await app.ready(
      'document.querySelector("[data-match-notice]") && document.querySelector(' +
        quote(reviewLink) +
        ')',
    );
    const counts = () => app.api('match_suggestion_summary');
    assert.deepEqual(await counts(), {
      totalNew: 105,
      totalPending: 106,
      people: [{ id: bulkPerson.id, newCount: 105, count: 106 }],
    });
    await screenshot('new-match-notice');
    pass(
      'The live People badge clears when the first suggestion is shown. A later import brings it back with 105 new matches and keeps the earlier suggestion pending.',
    );
    await app.click(reviewLink);
    await expectTier('strong', 16);
    const shown = await app.evaluate(
      'Array.from(document.querySelectorAll(".match-card"),e=>Number(e.dataset.faceId))',
    );
    const stillNew = 105 - shown.filter((id) => id !== firstSeen).length;
    await waitFor(
      async () => (await counts()).totalNew === stillNew,
      'only displayed suggestions to be marked seen',
    );
    assert.equal((await counts()).totalPending, 106);
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;
    app = await launch(exe, bulkProfile);
    await app.ready('document.querySelector("[data-match-badge]")');
    assert.equal((await counts()).totalNew, stillNew);
    await nav('people');
    await app.click(reviewLink);
    await app.ready('document.querySelectorAll(".match-card").length===16');
    const nextShown = await app.evaluate(
      'Array.from(document.querySelectorAll(".match-card"),e=>Number(e.dataset.faceId))',
    );
    assert.ok(
      nextShown.every((id) => id !== firstSeen && !shown.includes(id)),
      'The notice opens remaining unseen matches',
    );
    await waitFor(
      async () => (await counts()).totalNew === stillNew - nextShown.length,
      'newly displayed faces to be marked seen',
    );
    await chooseStrength('weaker');
    await expectTier('weaker', 1);
    assert.equal(
      await app.evaluate('document.querySelector(".match-card-body>strong").textContent'),
      'weaker-print.jpg',
    );
    assert.equal(await app.evaluate('!!document.querySelector("[data-accept-all]")'), false);
    await chooseStrength('strong');
    await expectTier('strong', 16);
    await app.click('[data-accept-all]');
    await app.ready('document.querySelector("dialog[open]")?.innerText.includes("106")');
    await screenshot('accept-all-matches');
    await app.button('Cancel');
    await closeDialog();
    assert.equal((await named('Jo')).count, 1);
    assert.equal((await counts()).totalPending, 106);
    pass(
      'After a restart the notice opens the next 16 unseen faces. Cancelling the full 106-match preview leaves every candidate pending.',
    );
    await openRescan();
    await app.click('[data-rescan-person="' + bulkPerson.id + '"]');
    const browsed = new Set();
    for (let page = 0; page < 7; page++) {
      await expectTier('strong', page === 6 ? 10 : 16);
      const pageIds = await app.evaluate(
        'Array.from(document.querySelectorAll(".match-card"),card=>Number(card.dataset.faceId))',
      );
      assert.ok(pageIds.every((id) => !browsed.has(id)));
      pageIds.forEach((id) => browsed.add(id));
      if (page < 6) {
        await app.click('[data-match-next]');
        await app.ready(
          'document.querySelector(".match-card") && Number(document.querySelector(".match-card").dataset.faceId)!==' +
            pageIds[0],
        );
      }
    }
    assert.equal(browsed.size, 106);
    assert.equal((await named('Jo')).count, 1);
    await app.click('[data-match-prev]');
    await expectTier('strong', 16);
    pass(
      'The rescan review can browse all 106 ranked faces across seven pages without having to accept or dismiss a match.',
    );
    await app.click('[data-accept-all]');
    await app.click('[data-confirm-match-batch]');
    await closeDialog();
    await waitFor(async () => (await named('Jo')).count === 107, 'all strong faces accepted');
    await app.ready(
      'document.querySelector("[data-face-suggestions]")?.innerText.includes("No strong matches right now") && !document.querySelector("[data-match-badge]")',
    );
    assert.deepEqual(await counts(), { totalNew: 0, totalPending: 0, people: [] });
    const weakPhoto = (await app.api('photos', { limit: 200 })).items.find(
      (p) => p.name === 'weaker-print.jpg',
    );
    assert.ok(weakPhoto, 'The weaker portrait remains available');
    assert.equal((await app.api('photo_people', { id: weakPhoto.id }))[0].name, '');
    await nav('albums');
    await openAlbum(reviewAlbum);
    await app.ready(
      'document.querySelector("[data-album-count]")?.textContent.includes("107 photos")',
    );
    const [bulkAlbum] = await app.api('albums');
    const members = await app.api('photos', { album: bulkAlbum.id, limit: 200 });
    assert.deepEqual(
      members.items.map((p) => p.name).sort(),
      ['named-portrait.jpg', 'prior-portrait.jpg', ...(await fs.readdir(reviewFolder))].sort(),
    );
    assert.deepEqual(app.failures, []);
    pass(
      'Accept all strong matches confirms 106 faces across pages and leaves the weaker face unnamed. The automatic album contains exactly the expected 107 photos.',
    );
    await nav('people');
    await app.button('Recently accepted');
    await app.click('.receipt-title');
    await app.ready('document.querySelectorAll(".history-item").length===48');
    const [receipt] = (await app.api('recently_accepted')).items;
    assert.equal(receipt.count, 106);
    await app.click('.history-item .photo');
    await app.button('People in photo');
    await app.click('.face-choices button', 'Jo');
    await app.focusText('.choose-name input', 'Casey');
    await app.button('Save person');
    await app.ready('document.querySelector(".face-choices")?.innerText.includes("Casey")');
    await app.click('[aria-label="Close people editor"]');
    await app.click('[aria-label="Close preview"]');
    await app.ready(
      'document.querySelector(".history-items")?.innerText.includes("Changed since acceptance")',
    );
    await app.button('Undo face');
    await app.ready('document.querySelector(".history-items")?.innerText.includes("Undone")');
    await app.button('Undo batch');
    await app.button('Undo 104 matches');
    await closeDialog();
    await app.ready(
      'document.querySelector(".receipt")?.innerText.includes("No remaining changes to undo")',
    );
    assert.equal((await named('Casey')).count, 1);
    assert.equal((await named('Jo')).count, 1);
    pass(
      'Recently accepted can correct one face from its full photo, undo one acceptance and undo the remaining batch without changing the corrected face.',
    );
    await app.button('All people');
    const bystander = (await groups()).find((p) => !p.name && p.count >= 105);
    assert.ok(bystander, 'The large group can be dismissed in one action');
    await app.clickWhere(
      unknownCard(bystander.faceId) +
        '.closest(".unknown-card").querySelector(".group-actions button:last-child")',
      'Dismiss bystander',
    );
    await app.ready('!(' + unknownCard(bystander.faceId) + ')');
    assert.equal((await app.api('status')).total, 108);
    assert.equal((await app.api('hidden_people'))[0].count, bystander.count);
    await app.button('Dismissed people');
    await app.button('Restore person');
    await app.button('All people');
    await app.ready('document.querySelector(".unknown-card")');
    assert.equal((await app.api('hidden_people')).length, 0);
    pass(
      'Dismissing a bystander removes the group from Needs a name, keeps every original in the library and restores the group through Dismissed people.',
    );
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;

    const ambiguousProfile = path.join(scratch, 'Ambiguous faces');
    execFileSync(
      interpreter || 'python',
      [path.join(__dirname, 'smoke-fixtures.py'), '--ambiguous-faces', ambiguousProfile],
      { windowsHide: true },
    );
    const openAmbiguousFixture = async (profile) => {
      app = await launch(exe, profile);
      await importPortraits(path.join(ambiguousProfile, 'References'), 2);
      await nameSingleFace('first-reference.jpg', 'Frankie');
      await nameSingleFace('second-reference.jpg', 'Ellis');
      await importPortraits(path.join(ambiguousProfile, 'Pair'), 3);
      await importPortraits(path.join(ambiguousProfile, 'Later'), 4);
      const photographs = (await app.api('photos')).items;
      const pairId = photographs.find((p) => p.name === 'two-faces.jpg').id;
      const companionId = photographs.find((p) => p.name === 'another-frame.jpg').id;
      const pairFaces = await app.api('photo_people', { id: pairId });
      assert.equal(pairFaces.length, 2);
      const companion = (await app.api('photo_people', { id: companionId }))[0];
      const ignored = pairFaces.find((f) => f.personId === companion.personId);
      assert.ok(
        ignored,
        'One detected face belongs to the same unnamed group as the separate portrait',
      );
      return { companion, ignored, sibling: pairFaces.find((f) => f.faceId !== ignored.faceId) };
    };
    const { companion, ignored, sibling } = await openAmbiguousFixture(ambiguousProfile);
    const faceCard = (id) => 'article[data-face-id="' + id + '"]';
    const expectedIds = (ids) => ids.sort((left, right) => left - right);
    const expectWeakerCards = async (ids) => {
      await expectTier('weaker', ids.length);
      const shown = await app.evaluate(
        'Array.from(document.querySelectorAll(".match-card"),e=>Number(e.dataset.faceId))',
      );
      assert.deepEqual(expectedIds(shown), expectedIds([...ids]));
    };
    const checkWeakerCards = async (person, ids) => {
      await showSuggestions(person);
      await app.ready(
        'document.querySelector("[data-face-suggestions]")?.innerText.includes("No strong matches right now")',
      );
      await chooseStrength('weaker');
      await expectWeakerCards(ids);
    };
    const twoFaceFile = path.join(ambiguousProfile, 'Pair', 'two-faces.jpg');
    const twoFaceBytes = await fs.readFile(twoFaceFile);
    await checkWeakerCards('Ellis', [ignored.faceId, sibling.faceId, companion.faceId]);
    await checkWeakerCards('Frankie', [ignored.faceId, sibling.faceId, companion.faceId]);
    await app.click(faceCard(ignored.faceId) + ' [data-ignore-face]');
    await expectTier('weaker', 2);
    assert.equal(await app.evaluate('!!document.querySelector("dialog[open]")'), false);
    await app.click('[data-undo-ignore]');
    await expectTier('weaker', 3);
    await app.click(faceCard(ignored.faceId) + ' [data-ignore-face]');
    await expectTier('weaker', 2);
    await checkWeakerCards('Ellis', [sibling.faceId, companion.faceId]);
    await app.close();
    app = null;
    app = await launch(exe, ambiguousProfile);
    await app.ready('document.querySelector(".photo-tile")');
    await checkWeakerCards('Ellis', [sibling.faceId, companion.faceId]);
    await checkWeakerCards('Frankie', [sibling.faceId, companion.faceId]);
    assert.ok((await groups()).some((p) => !p.name && p.id === companion.personId));
    assert.equal((await app.api('status')).total, 4);
    assert.deepEqual(await fs.readFile(twoFaceFile), twoFaceBytes);
    pass(
      'One click ignores a detection for both possible people. Undo restores it, and ignoring it again survives restart. The other face in the photo, a second member of its group and all original photos remain.',
    );
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;

    const dismissProfile = path.join(scratch, 'Dismissed photos');
    const dismissFixture = await openAmbiguousFixture(dismissProfile);
    const firstFace = dismissFixture.ignored.faceId,
      secondFace = dismissFixture.sibling.faceId,
      otherPhotoFace = dismissFixture.companion.faceId;
    const originalSuggestions = [firstFace, secondFace, otherPhotoFace];
    await checkWeakerCards('Frankie', originalSuggestions);
    await app.click(faceCard(firstFace) + ' [data-dismiss-photo]');
    await expectWeakerCards([otherPhotoFace]);
    await app.click('[data-undo-dismiss-photo]');
    await expectWeakerCards(originalSuggestions);

    await app.click(faceCard(firstFace) + ' [data-dismiss-face]');
    await expectWeakerCards([secondFace, otherPhotoFace]);
    await app.click(faceCard(secondFace) + ' [data-dismiss-photo]');
    await expectWeakerCards([otherPhotoFace]);
    await app.click('[data-undo-dismiss-photo]');
    await expectWeakerCards([secondFace, otherPhotoFace]);
    await app.click(faceCard(secondFace) + ' [data-dismiss-photo]');
    await expectWeakerCards([otherPhotoFace]);
    await checkWeakerCards('Ellis', originalSuggestions);
    pass(
      'Dismissing the photo clears both face cards for one person. Undo restores the eligible cards and respects an earlier individual face dismissal.',
    );

    const copyFolder = path.join(dismissProfile, 'Second copy');
    await fs.mkdir(copyFolder, { recursive: true });
    await fs.copyFile(twoFaceFile, path.join(copyFolder, 'renamed-group-photo.jpg'));
    await nav('timeline');
    await importPortraits(copyFolder, 5);
    const copiedPhoto = (await app.api('photos')).items.find(
      (p) => p.name === 'renamed-group-photo.jpg',
    );
    const copiedFaces = await app.api('photo_people', { id: copiedPhoto.id });
    assert.equal(copiedFaces.length, 2);
    await app.close();
    app = null;
    app = await launch(exe, dismissProfile);
    await app.ready('document.querySelector(".photo-tile")');
    await checkWeakerCards('Frankie', [otherPhotoFace]);
    await checkWeakerCards('Ellis', [...originalSuggestions, ...copiedFaces.map((f) => f.faceId)]);
    assert.equal((await app.api('status')).total, 5);
    assert.deepEqual(await fs.readFile(twoFaceFile), twoFaceBytes);
    pass(
      'After a renamed exact copy is imported and the app restarts, the dismissed photo and its copy stay out of both match tiers for Frankie. Ellis can still review both photos.',
    );
    assert.deepEqual(app.failures, []);
    await app.close();
    app = null;

    const evidenceProfile = path.join(scratch, 'Supported examples');
    execFileSync(
      interpreter || 'python',
      [path.join(__dirname, 'smoke-fixtures.py'), '--supported-review', evidenceProfile],
      { windowsHide: true },
    );
    app = await launch(exe, evidenceProfile);
    await app.ready('document.querySelector(".photo-tile")');
    await openRescan();
    await app.click('[data-open-supported]');
    await app.click('[data-rescan-person="1"]');
    await expectTier('supported', 1);
    await app.ready('document.querySelectorAll("[data-reference-face]").length===3');
    assert.equal(await app.evaluate('!!document.querySelector("[data-accept-all]")'), false);
    assert.equal((await app.api('preview_match_batch', { id: 1 })).count, 0);
    assert.equal((await app.api('match_suggestion_summary')).totalNew, 0);
    await screenshot('supported-by-examples', '[data-reference-face] img');
    await app.click('[data-reference-photo="1"]');
    await app.ready(
      'document.querySelector("dialog[open]")?.innerText.includes("reference-1.jpg")',
    );
    await app.click('[aria-label="Close preview"]');
    await app.click('[data-dismiss-face]');
    await waitFor(
      async () => (await app.api('rescan_unnamed_faces')).supportedTotal === 0,
      'dismissed suggestion to leave the shortlist',
    );
    assert.equal((await app.api('photo_people', { id: 4 }))[0].name, '');
    assert.deepEqual(app.failures, []);
    pass(
      'Three distinct confirmed reference photos support an individual review below the strong cutoff. Each original opens, bulk excludes it and a dismissal removes it from the next scan.',
    );
    log.passed = true;
  } catch (err) {
    log.passed = false;
    log.error = String(err.stack || err);
    if (app) {
      await screenshot('failure').catch(() => {});
      log.screen = await app.evaluate('document.body.innerText').catch(() => null);
      log.status = await app.api('status').catch(() => null);
    }
    throw err;
  } finally {
    if (app) await app.close();
    await fs.writeFile(path.join(output, 'desktop-smoke.json'), JSON.stringify(log, null, 2));
    console.log('Smoke report and PNGs: ' + output);
  }
}
module.exports = { launch, waitFor, quote, delay };
if (require.main === module)
  main().catch((err) => {
    console.error(err.stack || err);
    process.exitCode = 1;
  });
