#!/usr/bin/env node
/* `test_gui.py` `_rendered_dom` 的共用驱动：
 * --server：常驻一个 Chrome，按 stdin JSON 行请求为每次调用新建独立标签页、跑完关闭标签页，stdout 只回 JSON 行。
 * --once  ：与原单次行为一致——临时起一个 Chrome，直连首个 page 目标跑完即杀进程。
 * 两种模式共用 runOnPage，保证 DOM 钩子、模拟 pywebview、动画等待与错误收集完全一致。
 */
const fs = require('fs');
const path = require('path');
const net = require('net');
const os = require('os');
const { spawn } = require('child_process');
const { pathToFileURL } = require('url');
const readline = require('readline');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

const INJECT_HOOKS = `
  window.__setView=setView;
  window.__render=render;
  window.__renderReview=renderReview;
  window.__renderMeta=renderMeta;
  window.__renderDone=renderDone;
  window.__showError=showError;
  window.__coverCap=coverCap;
  window.__requestCoverPreview=requestCoverPreview;
  window.__getCoverState=function(){ return state.coverState; };
  window.__getRv=function(){ return state.rv; };
  window.__getDropVars=function(){ return {bloomSeated: state.bloomSeated, dropClearTimer: state.dropClearTimer}; };
  window.__setAzw3Tick=function (value) { state.azw3Tick = value; };
  window.__openOverwrite=openOverwrite;
  window.__closeOverwrite=closeOverwrite;
  window.__setCurrentJob=function (value) { state.currentJob = value; };
  window.__setActiveJobId=function (value) { state.activeJobId = value; };
  window.__startBuild=startBuild;
  window.__poll=poll;
  window.__startImport=startImport;
  window.__getBgVars=function () { return {bgFeed: state.bgFeed, bgFeedSeq: state.bgFeedSeq}; };
  window.__setPrefOutdir=function (value) { state.prefState.outdir = value; drawPrefOutdir(); };
  window.__setPrefChk=setPrefChk;
  function stopPolling() {`;

const MOCK_SCRIPT = `
      try { localStorage.clear(); } catch (e) {}
      window.__calls=[];
      window.__registeredListeners=[];
      (function () {
        var origAdd = EventTarget.prototype.addEventListener;
        EventTarget.prototype.addEventListener = function (type, fn, options) {
          if (this && this.id) { window.__registeredListeners.push({id: this.id, type: type}); }
          return origAdd.call(this, type, fn, options);
        };
      })();
      window.pywebview={api:{
        app_info:async()=>window.__appInfo||{}, prefs_load:async()=>({prefs:{}}), prefs_save:async p=>{window.__calls.push({method:'prefs_save',args:[p]});if(window.__prefsSaveReject){throw new Error('disk full');}return{ok:true};},
        preview_cover:async(job,opts)=>{window.__calls.push({method:'preview_cover',args:[job,opts]});return{};},
        pick_dir:async(...a)=>{window.__calls.push({method:'pick_dir',args:a});return{path:''};}, pick_file:async()=>{window.__calls.push({method:'pick_file'});return{path:''};},
        paste_text:async()=>({text:window.__pasteText||""}),
        import_excerpt:async ()=> {
          const result = window.__excerptResult || {drop: [], merge: []};
          const delay = window.__excerptDelay || 0;
          if (delay) { await new Promise(resolve => setTimeout(resolve, delay)); }
          return result;
        },
        review_detail:async()=>({left:[],right:[]}), review_more:async()=>({rows:[],more:false}),
        about_links:async()=>({links:{}}),
        job_poll:async(...a)=>{window.__calls.push({method:'job_poll',args:a});return window.__jobPollResult||{done:true,payload:{}};},
        force_import:async(...a)=>{window.__calls.push({method:'force_import',args:a});return{job_id:'x'};},
        build_epub:async(...a)=>{window.__calls.push({method:'build_epub',args:a});return{job_id:'x'};},
        import_file:async()=>({job_id:'x'})
      }};
    `;

const tmpRoot = () => process.env.TEMP || process.env.TMP || '.';

function writeTempHtml(sourcePath, tag) {
  let html = fs.readFileSync(sourcePath, 'utf8');
  html = html.replace('<head>', '<head><base href="file:///G:/wish_project/txt2epub/gui/">');
  html = html.replace('function stopPolling() {', INJECT_HOOKS);
  const tmp = path.join(tmpRoot(), 'w222-dom-page-' + process.pid + '-' + tag + '.html');
  fs.writeFileSync(tmp, html);
  return tmp;
}

async function startChrome(chrome, label) {
  const freePort = () => new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const port = server.address().port;
      server.close(() => resolve(port));
    });
  });
  let child = null;
  let profile = null;
  let list = null;
  let port = null;
  for (let attempt = 0; attempt < 3 && !list; attempt++) {
    port = await freePort();
    profile = fs.mkdtempSync(path.join(tmpRoot(), 'w222-chrome-'));
    child = spawn(chrome, ['--headless=new', '--disable-gpu', '--no-sandbox', '--remote-debugging-port=' + port, '--user-data-dir=' + profile, 'about:blank'], {stdio: 'ignore'});
    for (let i = 0; i < 150; i++) {
      try {
        list = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
        if (list.length) break;
      } catch (_) {}
      await sleep(100);
    }
    if (!list) { child.kill(); child = null; profile = null; }
  }
  if (!list) throw new Error('chrome 没起来 (' + label + ')');
  return {child, profile, port};
}

function stopChrome(proc) {
  if (!proc || !proc.child) return;
  try { proc.child.kill(); } catch (_) {}
}

async function runOnPage(wsUrl, req, tag) {
  const tmp = writeTempHtml(req.sourcePath, tag);
  const errors = [];
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = event => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) { pending.get(message.id)(message); pending.delete(message.id); }
    else if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails);
    else if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') errors.push(message.params.args);
  };
  const send = (method, params) => new Promise(resolve => {
    const callId = ++id;
    pending.set(callId, resolve);
    ws.send(JSON.stringify({id: callId, method, params: params || {}}));
  });
  const js = async expression => {
    const result = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (result.result && result.result.exceptionDetails) throw new Error(JSON.stringify(result.result.exceptionDetails));
    return result.result && result.result.result ? result.result.result.value : undefined;
  };

  try {
    await send('Page.enable');
    await send('Runtime.enable');
    if (req.scheme) {
      await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: req.scheme}]});
    }
    if (req.viewport) {
      const parts = String(req.viewport).split('x').map(Number);
      await send('Emulation.setDeviceMetricsOverride', {width: parts[0], height: parts[1], deviceScaleFactor: 1, mobile: false});
    }
    await send('Page.addScriptToEvaluateOnNewDocument', {source: MOCK_SCRIPT});
    await send('Page.navigate', {url: pathToFileURL(tmp).href});
    for (let i = 0; i < 100; i++) {
      if (await js('document.readyState') === 'complete') break;
      await sleep(50);
    }
    await js('document.fonts.ready');
    await js(req.renderCall);
    for (let i = 0; i < 60; i++) {
      const running = await js('document.getAnimations ? document.getAnimations().filter(function(a){return a.playState==="running" && (!a.effect || a.effect.getTiming().iterations !== Infinity);}).length : 0');
      if (!running) break;
      await sleep(25);
    }
    if (req.hover) {
      const target = await js('(function(){var e=document.querySelector(' + JSON.stringify(req.hover) + ');if(!e)return null;var r=e.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()');
      if (target) {
        await send('Input.dispatchMouseEvent', {type: 'mouseMoved', x: target.x, y: target.y});
        if (req.unhover) {
          for (let i = 0; i < 30; i++) {
            const running = await js('document.getAnimations ? document.getAnimations().filter(function(a){return a.playState==="running";}).length : 0');
            if (running) break;
            await sleep(10);
          }
          await send('Input.dispatchMouseEvent', {type: 'mouseMoved', x: 1, y: 1});
        }
        for (let i = 0; i < 60; i++) {
          const running = await js('document.getAnimations ? document.getAnimations().filter(function(a){return a.playState==="running";}).length : 0');
          if (!running) break;
          await sleep(25);
        }
      }
    }
    const value = await js('(function(){' + req.check + '})()');
    if (errors.length) return {code: 1, stdout: '', stderr: JSON.stringify(errors)};
    return {code: 0, stdout: JSON.stringify(value || {}), stderr: ''};
  } catch (err) {
    return {code: 1, stdout: '', stderr: String(err && err.stack ? err.stack : err)};
  } finally {
    try { ws.close(); } catch (_) {}
  }
}

async function runServer(chrome) {
  const proc = await startChrome(chrome, 'server');
  const cleanup = () => {
    stopChrome(proc);
    if (proc.profile) { try { fs.rmSync(proc.profile, {recursive: true, force: true}); } catch (_) {} }
  };
  process.on('exit', cleanup);
  process.on('SIGTERM', () => { cleanup(); process.exit(0); });
  process.on('SIGINT', () => { cleanup(); process.exit(0); });

  let seq = 0;
  const handle = async line => {
    if (!line.trim()) return;
    let req;
    try { req = JSON.parse(line); } catch (e) {
      process.stdout.write(JSON.stringify({id: -1, code: 1, stdout: '', stderr: String(e)}) + '\n');
      return;
    }
    seq += 1;
    try {
      const created = await (await fetch('http://127.0.0.1:' + proc.port + '/json/new?about:blank', {method: 'PUT'})).json();
      const res = await runOnPage(created.webSocketDebuggerUrl, req, 's' + seq);
      try { await fetch('http://127.0.0.1:' + proc.port + '/json/close/' + created.id); } catch (_) {}
      process.stdout.write(JSON.stringify({id: req.id, ...res}) + '\n');
    } catch (e) {
      process.stdout.write(JSON.stringify({id: req.id, code: 1, stdout: '', stderr: String(e && e.stack ? e.stack : e)}) + '\n');
    }
  };

  let chain = Promise.resolve();
  const rl = readline.createInterface({input: process.stdin});
  rl.on('line', line => { chain = chain.then(() => handle(line)); });
  rl.on('close', () => { chain.then(() => { cleanup(); process.exit(0); }); });
}

async function runOnce(chrome, argv) {
  const proc = await startChrome(chrome, 'once');
  let list = null;
  for (let attempt = 0; attempt < 20 && !list; attempt++) {
    try {
      const got = await (await fetch('http://127.0.0.1:' + proc.port + '/json/list')).json();
      if (got && got.length) { list = got; break; }
    } catch (_) {}
    await sleep(50);
  }
  try {
    if (!list) throw new Error('page target 未找到');
    const target = list.find(item => item.type === 'page') || list[0];
    const req = {
      sourcePath: argv[0], renderCall: argv[1], check: argv[2], hover: argv[4] || '',
      viewport: argv[5] || '', unhover: argv[6] === '1', needsFonts: argv[7] === '1', scheme: argv[8] || '',
    };
    const res = await runOnPage(target.webSocketDebuggerUrl, req, 'once');
    if (res.stderr) process.stderr.write(res.stderr + '\n');
    if (res.stdout) process.stdout.write(res.stdout + '\n');
    process.exitCode = res.code;
  } finally {
    stopChrome(proc);
    if (proc.profile) { try { fs.rmSync(proc.profile, {recursive: true, force: true}); } catch (_) {} }
  }
}

(async () => {
  const mode = process.argv[2];
  if (mode === '--server') {
    await runServer(process.argv[3]);
  } else if (mode === '--once') {
    // --once <sourcePath> <renderCall> <check> <chrome> <hover> <viewport> <unhover> <needsFonts> <scheme>
    const a = process.argv.slice(3);
    const chrome = a[3];
    await runOnce(chrome, a);
  } else {
    throw new Error('usage: dom_session.js --server <chrome> | --once <sourcePath> <renderCall> <check> <chrome> ...');
  }
})().catch(error => {
  process.stderr.write(String(error && error.stack ? error.stack : error) + '\n');
  process.exit(1);
});
