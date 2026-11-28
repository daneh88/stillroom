// Windows: node scripts/smoke-media.cjs <Stillroom.exe> [results folder]
// Uses headless Chrome or Edge as a phone on loopback. All libraries are disposable.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { spawn } = require('node:child_process');
const { launch, waitFor, quote } = require('./smoke-desktop.cjs');

async function uploadFromMobile(session, file, scratch, output) {
  const candidates = [
    process.env.STILLROOM_QA_BROWSER,
    path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe'),
  ].filter(Boolean);
  let executable;
  for (const item of candidates)
    if (await fs.stat(item).catch(() => false)) {
      executable = item;
      break;
    }
  assert.ok(executable, 'Install Chrome or Edge, or set STILLROOM_QA_BROWSER');
  const profile = path.join(scratch, 'Phone browser');
  const url = session.urls[0];
  assert.equal(new URL(url).hostname, '127.0.0.1');
  const browser = spawn(
    executable,
    [
      '--headless',
      '--disable-background-networking',
      '--no-first-run',
      '--remote-debugging-port=0',
      '--user-data-dir=' + profile,
      url,
    ],
    { windowsHide: true, stdio: 'ignore' },
  );
  let ws;
  try {
    const port = await waitFor(
      async () =>
        Number(
          (await fs.readFile(path.join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0],
        ),
      'disposable phone browser',
    );
    const page = await waitFor(
      async () =>
        (await (await fetch('http://127.0.0.1:' + port + '/json/list')).json()).find(
          (p) => p.type === 'page' && p.url.startsWith(url),
        ),
      'phone upload page',
    );
    ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      ws.onopen = resolve;
      ws.onerror = reject;
    });
    let sequence = 0;
    const pending = new Map();
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.id) pending.get(data.id)?.(data);
    };
    function cdp(method, params = {}) {
      return new Promise((resolve, reject) => {
        const id = ++sequence,
          timer = setTimeout(() => reject(Error(method + ' timed out')), 15000);
        pending.set(id, (r) => {
          clearTimeout(timer);
          pending.delete(id);
          r.error ? reject(Error(r.error.message)) : resolve(r.result);
        });
        ws.send(JSON.stringify({ id, method, params }));
      });
    }
    const evalPhone = async (expression) =>
      (await cdp('Runtime.evaluate', { expression, returnByValue: true })).result.value;
    await cdp('Emulation.setDeviceMetricsOverride', {
      width: 390,
      height: 844,
      deviceScaleFactor: 1,
      mobile: true,
    });
    await waitFor(() => evalPhone('!!document.querySelector("#files")'), 'mobile form');
    const tree = await cdp('DOM.getDocument'),
      input = await cdp('DOM.querySelector', { nodeId: tree.root.nodeId, selector: '#files' });
    await cdp('DOM.setFileInputFiles', { nodeId: input.nodeId, files: [file] });
    await evalPhone(
      'document.querySelector("#code").value=' +
        quote(session.code) +
        ';document.querySelector("form").requestSubmit()',
    );
    await waitFor(
      () => evalPhone('document.querySelector("#status").innerText==="Sent 1 file."'),
      'mobile upload completed',
    );
    await evalPhone('document.querySelector("#code").value=""');
    const shot = await cdp('Page.captureScreenshot', { format: 'png' });
    await fs.writeFile(path.join(output, 'phone-upload.png'), Buffer.from(shot.data, 'base64'));
    ws.send(JSON.stringify({ id: ++sequence, method: 'Browser.close' }));
  } finally {
    ws?.close();
    if (browser.exitCode === null)
      await waitFor(() => browser.exitCode !== null, 'disposable browser exit', 2500).catch(() =>
        browser.kill(),
      );
  }
}

async function main() {
  const exe = path.resolve(process.argv[2]);
  const scratch = await fs.mkdtemp(path.join(os.tmpdir(), 'Stillroom-media-QA-'));
  const output = path.resolve(process.argv[3] || path.join(scratch, 'results'));
  const mediaFolder = path.join(scratch, 'Movies'),
    inbox = path.join(scratch, 'Inbox');
  for (const folder of [output, mediaFolder, inbox]) await fs.mkdir(folder, { recursive: true });
  const fixture = path.resolve(__dirname, '../tests/fixtures');
  await fs.copyFile(path.join(fixture, 'movies/paired.mov'), path.join(mediaFolder, 'Live.mov'));
  await fs.copyFile(path.join(fixture, 'faces/indoors.jpg'), path.join(mediaFolder, 'Live.jpg'));
  await fs.copyFile(path.join(fixture, 'movies/short.mp4'), path.join(mediaFolder, 'short.mp4'));
  const upload = path.join(scratch, 'Phone portrait.jpg');
  await fs.copyFile(path.join(fixture, 'faces/beach.jpg'), upload);
  process.env.STILLROOM_PHONE_LOOPBACK = '1';
  let app;
  const log = { checks: [], scratch };
  const pass = (message) => {
    log.checks.push(message);
    console.log(message);
  };
  try {
    app = await launch(exe, scratch);
    await app.ready('document.querySelector("[data-import=open]")');
    await app.click('[data-import=open]');
    // When this suite follows others the first click can land before the window
    // settles. Note it and press Import once more rather than failing the run.
    try {
      await app.ready('document.querySelector("dialog[open] input[name=source]")');
    } catch {
      console.log('Import dialog did not open on the first click; clicking again.');
      await app.click('[data-import=open]');
    }
    await app.focusText('input[name=source]', mediaFolder);
    await app.button('Index folder');
    await waitFor(
      async () => {
        const s = await app.api('status');
        return s.total === 2 && s.job.state === 'idle' && !s.job.errors;
      },
      'video-aware import',
      90000,
    );
    const photos = (await app.api('photos')).items;
    assert.deepEqual(photos.map((p) => p.name).sort(), ['Live.jpg', 'short.mp4']);
    await app.click('.photo-tile[title="short.mp4"]');
    await app.ready('!!document.querySelector("video")');
    await app.evaluate(
      'document.querySelector("video").muted=true;document.querySelector("video").play().then(()=>true)',
    );
    await app.ready(
      'document.querySelector("video").videoWidth===160 && document.querySelector("video").currentTime>0.1',
    );
    await app.evaluate('const v=document.querySelector("video");v.pause();v.currentTime=1.5');
    await app.ready(
      '!document.querySelector("video").seeking && Math.abs(document.querySelector("video").currentTime-1.5)<.1',
    );
    await app.shot(path.join(output, 'movie.png'));
    pass(
      'Indexed H.264 MP4, played real frames and sought to 1.5 seconds in the installed WebView.',
    );
    await app.click('[aria-label="Close preview"]');
    await app.click('.photo-tile[title="Live.jpg"]');
    await app.click('.motion-btn');
    await app.ready(
      'document.querySelector("video")?.videoWidth===160 && document.querySelector("video").currentTime>0.05',
    );
    await app.ready('!document.querySelector("video") && document.querySelector(".motion-btn")');
    pass(
      'Paired Apple-marked H.264 MOV with its still, played the motion and returned to the still at the end.',
    );
    await app.click('[aria-label="Close preview"]');
    await app.click('[data-import=open]');
    await app.button('From phone');
    await app.focusText('input[name=phoneDestination]', inbox);
    await app.button('Start transfer');
    const session = await waitFor(async () => {
      const s = await app.api('phone_status');
      return s.active && s;
    }, 'phone inbox');
    await uploadFromMobile(session, upload, scratch, output);
    await app.ready(
      'document.querySelector("dialog[open]")?.innerText.includes("1 file received")',
    );
    await app.button('Stop transfer');
    await app.ready('document.querySelector("input[name=phoneDestination]")');
    assert.equal((await app.api('phone_status')).active, false);
    await assert.rejects(fetch(session.urls[0]));
    assert.deepEqual(
      await fs.readFile(path.join(inbox, path.basename(upload))),
      await fs.readFile(upload),
    );
    await app.click('dialog[open] button[aria-label=Close]');
    await app.ready('!!document.querySelector(\'.photo-tile[title="Phone portrait.jpg"]\')');
    pass(
      'Started a temporary session, sent a file through the mobile browser form, observed the desktop count and timeline update, and stopped the receiver.',
    );
    assert.deepEqual(app.failures, []);
    log.passed = true;
  } catch (error) {
    log.passed = false;
    log.error = String(error.stack || error);
    if (app) {
      await app.shot(path.join(output, 'failure.png')).catch(() => {});
      log.screen = await app.evaluate('document.body.innerText').catch(() => null);
      if (await app.evaluate('!!document.querySelector("video")').catch(() => false))
        log.decode = await app.evaluate('document.querySelector("video").error?.message');
    }
    throw error;
  } finally {
    if (app) await app.close();
    await fs.writeFile(path.join(output, 'media-smoke.json'), JSON.stringify(log, null, 2));
  }
}
main().catch((error) => {
  console.error(error.stack);
  process.exitCode = 1;
});
