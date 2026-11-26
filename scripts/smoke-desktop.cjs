// Windows: node scripts/smoke-desktop.cjs <installed Stillroom.exe> [output-folder] [python.exe]
// Node 22+ and a Python interpreter with Pillow. Test photos and data are isolated per run.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const {spawn, execFileSync} = require('node:child_process');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const quote = JSON.stringify;

async function waitFor(check, label, timeout = 20000) {
  const start = Date.now();
  let reason;
  do {
    try {
      const ok = await check();
      if (ok) return ok;
    } catch (err) { reason = err.message; }
    await delay(120);
  } while (Date.now() - start < timeout);
  throw Error('Timed out waiting for ' + label + (reason ? ' (' + reason + ')' : ''));
}

async function freePort() {
  const server = net.createServer();
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}

async function launch(exe, scratch) {
  const port = await freePort();
  const child = spawn(exe, [], {stdio:'ignore', windowsHide:true, env:{...process.env,
    STILLROOM_DATA_DIR: path.join(scratch, 'Catalogue'),
    WEBVIEW2_USER_DATA_FOLDER: path.join(scratch, 'WebView2'),
    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: '--remote-debugging-port=' + port,
  }});
  let launchError;
  child.on('error', err => { launchError = err; });
  let ws;
  const close = async () => {
    ws?.close();
    if (!child.pid || child.exitCode !== null || child.signalCode) return;
    try {
      execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
        '(Get-Process -Id ' + Number(child.pid) + ' -ErrorAction Stop).CloseMainWindow()'],
        {windowsHide:true, timeout:8000, stdio:'ignore'});
      await waitFor(() => child.exitCode !== null || child.signalCode, 'test window to close', 8000);
    } catch {
      if (child.exitCode === null && !child.signalCode) child.kill();
      await waitFor(() => child.exitCode !== null || child.signalCode, 'test process exit');
    }
  };
  try {
    const page = await waitFor(async () => {
      if (launchError) throw launchError;
      if (child.exitCode !== null) throw Error('Stillroom exited; check for another open instance.');
      const pages = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
      return pages.find(p => p.type === 'page' && /tauri\.localhost/.test(p.url));
    }, 'packaged WebView2 target', 45000);
    ws = new WebSocket(page.webSocketDebuggerUrl);
    const pending = new Map(), failures = [];
    let sequence = 0;
    ws.onmessage = event => {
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
        if (['http:', 'https:'].includes(url.protocol) &&
            !['tauri.localhost','ipc.localhost','stillmedia.localhost'].includes(url.hostname)) {
          failures.push('Unexpected WebView network request to ' + url.origin);
        }
      }
    };
    await new Promise((resolve,reject) => { ws.onopen=resolve; ws.onerror=reject; });
    const send = (method, params={}) => new Promise((resolve,reject) => {
      const id = ++sequence;
      const timeout = setTimeout(() => {pending.delete(id); reject(Error(method + ' timed out'));}, 25000);
      pending.set(id, reply => {
        clearTimeout(timeout);
        if (reply.error) reject(Error(reply.error.message)); else resolve(reply.result);
      });
      ws.send(JSON.stringify({id,method,params}));
    });
    const evaluate = async expression => {
      const out = await send('Runtime.evaluate', {expression,awaitPromise:true,returnByValue:true});
      if (out.exceptionDetails) throw Error(out.exceptionDetails.exception?.description || out.exceptionDetails.text);
      return out.result.value;
    };
    await send('Runtime.enable');
    await send('Page.enable');
    await send('Network.enable');
    await send('Emulation.setDeviceMetricsOverride',{width:1440,height:900,deviceScaleFactor:1,mobile:false});
    const select = (selector, content) =>
      'Array.from(document.querySelectorAll(' + quote(selector) + ')).find(e=>e.getClientRects().length && !e.disabled' +
      (content === undefined ? '' : ' && e.innerText.trim()===' + quote(content)) + ')';
    const clickWhere = async (expr, label) => {
      const point = await waitFor(() => evaluate('(()=>{const e=' + expr +
        '; if(!e)return null; e.scrollIntoView({block:"nearest",behavior:"instant"});const r=e.getBoundingClientRect();' +
        'const x=r.left+r.width/2,y=r.top+r.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:null})()'), label);
      await send('Input.dispatchMouseEvent',{type:'mousePressed',...point,button:'left',clickCount:1});
      await send('Input.dispatchMouseEvent',{type:'mouseReleased',...point,button:'left',clickCount:1});
    };
    const click = (selector, content) => clickWhere(select(selector,content), content || selector);
    const button = label => click('button',label);
    const focusText = async (selector, value) => {
      await click(selector);
      await evaluate('document.activeElement.select()');
      await send('Input.insertText',{text:value});
    };
    const api = (method, params={}) => evaluate('window.__TAURI_INTERNALS__.invoke("api",' + quote({method, params}) + ')');
    const ready = expression => waitFor(() => evaluate(expression), expression);
    const shot = async (destination, selector) => {
      await evaluate('document.fonts.ready.then(()=>true)');
      if (selector) await ready('(()=>{const a=Array.from(document.querySelectorAll(' + quote(selector) +
        ')).filter(e=>{const r=e.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight});return a.length>0&&a.every(e=>e.complete&&e.naturalWidth>0)})()');
      await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:0,y:0});
      await evaluate('new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))');
      const img = await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false,fromSurface:true});
      await fs.writeFile(destination,Buffer.from(img.data,'base64'));
    };
    return {click, clickWhere, button, focusText, ready, evaluate, api, shot, close, failures};
  } catch (err) { await close(); throw err; }
}

async function main() {
  const [executable, outputPath, interpreter] = process.argv.slice(2);
  if (process.platform !== 'win32' || !executable) throw Error('Usage: node smoke-desktop.cjs <installed Stillroom.exe> [output-folder] [python.exe]');
  const exe = path.resolve(executable);
  await fs.access(exe);
  const scratch = await fs.mkdtemp(path.join(os.tmpdir(), 'Stillroom-QA-'));
  const output = outputPath ? path.resolve(outputPath) : path.join(scratch,'screenshots');
  const source = path.join(scratch,'Photographs');
  await fs.mkdir(output,{recursive:true});
  const fixture = JSON.parse(execFileSync(interpreter || 'python', [path.join(__dirname,'smoke-fixtures.py'),source], {encoding:'utf8',windowsHide:true}));
  const log = {scratch, output, checks:[]};
  const pass = message => {log.checks.push(message); console.log(message);};
  let app;
  const screenshot = (name,selector) => app.shot(path.join(output,name+'.png'),selector);
  const nav = async name => {
    await app.click('[data-nav='+name+']');
    await app.ready('document.querySelector("main")?.getAttribute("aria-label")===' + quote(name[0].toUpperCase()+name.slice(1)));
  };
  const closeDialog = () => app.ready('!document.querySelector("dialog[open]")');
  const groups = () => app.api('people');
  const named = async name => (await groups()).find(p=>p.name===name);
  const unknownCard = faceId => 'Array.from(document.querySelectorAll(".unknown-main")).find(b=>' +
    'decodeURIComponent(b.querySelector("img").src).split(/[?#]/)[0].endsWith("/face/'+Number(faceId)+'"))';
  try {
    app = await launch(exe,scratch);
    await app.ready('document.querySelector(".welcome")');
    assert.equal((await app.api('status')).total,0);
    await screenshot('first-launch','.welcome img');
    await app.click('[data-import=open]');
    await app.focusText('input[name=source]',source);
    await app.button('Index folder');
    await closeDialog();
    const status = await waitFor(async () => {
      const s = await app.api('status');
      return s.total===fixture.total && s.job.state==='idle' && s;
    }, 'real import and bundled face analysis', 120000);
    assert.equal(status.job.errors,0,status.job.message);
    assert.equal(status.roots[0].path.toLowerCase(),source.toLowerCase());
    assert.equal(status.exact,2);
    assert.ok(status.similar>=1);
    await app.ready('document.querySelectorAll(".photo-tile").length==='+fixture.total);
    await app.ready('!document.querySelector(".job-bar") && document.querySelector(".library-button small")?.innerText.includes(" photos")');
    await screenshot('timeline','.photo-tile img');
    pass('Empty first launch, import through the visible path field, thumbnail decoding and timeline.');

    const search='input[aria-label="Search your library"]';
    await app.focusText(search,'harbour');
    await app.ready('document.querySelectorAll(".photo-tile").length===2');
    await app.click('[title="harbour.jpg"]');
    await app.ready('Array.from(document.querySelectorAll("dialog img")).some(i=>i.complete&&i.naturalWidth>100)');
    await app.ready('document.querySelector("dialog")?.innerText.includes("harbour.jpg")');
    await screenshot('preview','dialog img');
    await app.click('[aria-label="Close preview"]');
    pass('Filename search and full-photo preview with real JPEG and metadata.');

    await nav('folders');
    await app.ready('document.querySelectorAll(".folder-card").length===4');
    await screenshot('folders','.folder-card img');
    assert.ok(await app.evaluate(`Array.from(document.querySelectorAll(".folder-card")).every(card=>{
      const cover=card.querySelector(".folder-cover"), image=cover.querySelector("img");
      const bottom=["clip","hidden"].includes(getComputedStyle(cover).overflowY)
        ? cover.getBoundingClientRect().bottom : image.getBoundingClientRect().bottom;
      return bottom<=card.querySelector(".folder-info").getBoundingClientRect().top+1;
    })`),'Folder cover must leave its caption legible');
    await app.clickWhere('Array.from(document.querySelectorAll(".folder-card")).find(b=>b.innerText.includes("Coastal walks"))','physical folder');
    await app.ready('document.querySelector(".folder-detail") && document.querySelectorAll(".photo-tile").length===6');
    pass('Physical folder browse and its six original photographs.');

    await nav('people');
    const allPhotos=(await app.api('photos',{limit:100})).items;
    const byName=Object.fromEntries(allPhotos.map(p=>[p.name,p]));
    const byPhoto=new Map();
    for (const group of await groups()) {
      for (const face of await app.api('person_faces',{id:group.id})) byPhoto.set(face.photoId,group);
    }
    const repeat=byPhoto.get(byName['indoors.jpg'].id);
    assert.equal(repeat?.id,byPhoto.get(byName['outdoors.jpg'].id)?.id);
    assert.equal(repeat.count,2);
    for (const [file,name] of [['indoors.jpg','Rowan'],['beach.jpg','Maya'],['ada.jpg','Ada']]) {
      const group=byPhoto.get(byName[file].id);
      await app.clickWhere(unknownCard(group.faceId),'unnamed group '+file);
      await app.button('Name person');
      await app.focusText('dialog input',name);
      await app.button('Save name');
      await closeDialog();
      await waitFor(()=>named(name),'saved name '+name);
      await app.button('All people');
    }
    await app.ready('document.querySelectorAll(".person-card").length===3');
    await screenshot('people','.person-card img, .unknown-card img');
    await app.clickWhere('Array.from(document.querySelectorAll(".person-card")).find(b=>b.innerText.includes("Rowan"))','Rowan');
    await app.click('.face-review summary');
    await app.button('Separate');
    await app.button('Separate face');
    await closeDialog();
    await waitFor(async()=> (await named('Rowan'))?.count===1,'split reflected in catalogue');
    await app.button('All people');
    const splitGroup=(await groups()).find(g=>!g.name && ![...byPhoto.values()].some(old=>g.id===old.id));
    assert.ok(splitGroup);
    await app.clickWhere(unknownCard(splitGroup.faceId),'separated face group');
    await app.button('Merge');
    await app.ready('document.querySelector("dialog select")');
    await app.evaluate('(()=>{const s=document.querySelector("dialog select");s.value=' + quote(String(repeat.id)) + ';s.dispatchEvent(new Event("change",{bubbles:true}));return true})()');
    await app.button('Merge groups');
    await closeDialog();
    await waitFor(async()=> (await named('Rowan'))?.count===2,'merge reflected in catalogue');
    await app.focusText(search,'Rowan');
    await app.ready('document.querySelector(".results-count")?.innerText.includes("2 results")');
    pass('People grouping across two portraits, naming, split, merge and person-name search.');

    await nav('duplicates');
    await app.ready('document.querySelectorAll(".compare-card").length===2');
    assert.equal(await app.evaluate('document.querySelectorAll(".compare-card[aria-pressed=true]").length'),0);
    assert.ok(await app.evaluate('Array.from(document.querySelectorAll(".review-actions button")).find(b=>b.innerText.includes("Recycle"))?.disabled'));
    await screenshot('duplicates','.compare-card img');
    await app.clickWhere('Array.from(document.querySelectorAll(".tabs button")).find(b=>b.innerText.includes("Similar photos"))','similar photos');
    await app.ready('document.querySelector(".pair-heading")?.innerText.includes("Visually similar")');
    await app.button('Keep both');
    await app.ready('document.querySelector(".notice")?.innerText.includes("Both copies kept")');
    await app.clickWhere('Array.from(document.querySelectorAll(".tabs button")).find(b=>b.innerText.includes("Exact copies"))','exact copies');
    await app.ready('document.querySelector(".pair-heading")?.innerText.includes("Identical file")');
    await app.clickWhere('Array.from(document.querySelectorAll(".compare-card")).find(b=>!b.getAttribute("aria-label").includes("-extra.jpg"))','retain original');
    await app.button('Recycle other copy');
    await app.ready('document.querySelectorAll(".file-decision code").length===2');
    const [discard,retain]=await app.evaluate('Array.from(document.querySelectorAll(".file-decision code"),e=>e.textContent.trim())');
    // Only the disposable extra created by this run may pass the confirmation.
    assert.equal(path.dirname(discard),path.join(source,'Shared copies'));
    assert.ok(['harbour-extra.jpg','fields-extra.jpg'].includes(path.basename(discard)));
    assert.equal(path.dirname(retain),path.join(source,'Village life'));
    const original=await fs.readFile(retain);
    assert.deepEqual(await fs.readFile(discard),original);
    await app.button('Move to Recycle Bin');
    await closeDialog();
    await assert.rejects(fs.access(discard),{code:'ENOENT'});
    assert.deepEqual(await fs.readFile(retain),original);
    await waitFor(async()=> (await app.api('status')).total===fixture.total-1,'recycle reflected in library');
    pass('Similar review, keep both, exact review, verified disposable copy sent to Recycle Bin, original preserved.');
    assert.deepEqual(app.failures,[]);
    await app.close();app=null;
    app=await launch(exe,scratch);
    await app.ready('document.querySelector(".photo-tile")');
    const restored=await app.api('status');
    assert.equal(restored.total,fixture.total-1);
    assert.equal(restored.exact,1);
    assert.equal(restored.similar,status.similar-1);
    assert.equal((await named('Rowan')).count,2);
    await app.ready('document.querySelectorAll(".photo-tile").length==='+restored.total);
    pass('Independent application restart retains indexed files, duplicate decisions and named face groups.');
    const camera = path.join(scratch,'Camera'), managed=path.join(scratch,'Organised');
    const cameraFile=path.join(camera,'postcard.jpg');
    await fs.mkdir(camera);
    await fs.mkdir(managed);
    await fs.copyFile(path.join(source,'Village life','harbour.jpg'),cameraFile);
    const sourceBytes=await fs.readFile(cameraFile);
    await app.click('[data-import=open]');
    await app.clickWhere('Array.from(document.querySelectorAll(".import-choices button")).find(b=>b.innerText.includes("Create dated folders"))','copy mode');
    await app.focusText('input[name=source]',camera);
    await app.focusText('input[name=destination]',managed);
    await app.button('Copy and index');
    await closeDialog();
    await waitFor(async()=>{
      const s=await app.api('status');
      return s.job.state==='idle' && s.total===restored.total+1 && !s.job.errors;
    },'dated copy import');
    assert.deepEqual(await fs.readFile(path.join(managed,'2025','09','13','postcard.jpg')),sourceBytes);
    assert.deepEqual(await fs.readFile(cameraFile),sourceBytes);
    pass('Dated copy import through the desktop form preserves both source and destination bytes.');
    await app.click('.library-button');
    await app.clickWhere('Array.from(document.querySelectorAll(".sources>div")).find(row=>row.querySelector("code")?.textContent===' +
      quote(camera) + ')?.querySelector("button")','remove disposable source');
    await app.ready('document.querySelector(".remove-confirm code")?.textContent===' + quote(camera));
    await app.button('Remove source');
    await waitFor(async()=>{
      const s=await app.api('status');
      return s.total===restored.total && s.roots.length===1 && s.roots[0].path===source;
    },'removed source leaves earlier library intact');
    assert.deepEqual(await fs.readFile(cameraFile),sourceBytes);
    assert.deepEqual(await fs.readFile(path.join(managed,'2025','09','13','postcard.jpg')),sourceBytes);
    pass('Removing a source through Library activity preserves originals, managed copies, and the other library source.');
    assert.deepEqual(app.failures,[]);
    log.passed=true;
  } catch (err) {
    log.passed=false;log.error=String(err.stack||err);
    if(app) {
      await screenshot('failure').catch(()=>{});
      log.screen=await app.evaluate('document.body.innerText').catch(()=>null);
      log.status=await app.api('status').catch(()=>null);
    }
    throw err;
  } finally {
    if(app) await app.close();
    await fs.writeFile(path.join(output,'desktop-smoke.json'),JSON.stringify(log,null,2));
    console.log('Smoke report and PNGs: '+output);
  }
}
main().catch(err=>{console.error(err.stack||err);process.exitCode=1;});
