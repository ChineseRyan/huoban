// 4 倍截图取墨迹中线：给 e2e_ink.py 用的浏览器侧。
//
// 它只做三件事：把页面驱动到 ④ 页、量指定元素的 rect、按 rect 用
// `Page.captureScreenshot{scale:4}` 各截一张图存盘。像素分析在 Python 侧做
// （Pillow 已在项目依赖里）。
//
// 用法（由 tools/e2e_ink.py 调起，不单独用）：
//   node tools/e2e_ink_capture.js <页面URL> <输出目录> <样本TXT路径>
const { spawn } = require('child_process');
const os = require('os');
const fs = require('fs');
const path = require('path');

const CHROME = process.env.CHROME || 'D:\\software\\CentBrowser\\Application\\chrome.exe';
const [URL_, OUTDIR, SAMPLE] = process.argv.slice(2);
if (!URL_ || !OUTDIR || !SAMPLE) {
  console.error('用法: node e2e_ink_capture.js <URL> <输出目录> <样本路径>');
  process.exit(2);
}
fs.mkdirSync(OUTDIR, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9500 + Math.floor(Math.random() * 300);
const PROFILE = fs.mkdtempSync(path.join(os.tmpdir(), 'e2e-ink-'));

const SCENARIO = `(async function(){
  var SAMPLE = ${JSON.stringify(SAMPLE)};
  function sleep(ms){ return new Promise(function(r){ setTimeout(r, ms); }); }
  function view(){ return document.body.getAttribute('data-view'); }
  function $(id){ return document.getElementById(id); }
  async function until(fn, ms, label){
    var t0 = Date.now();
    while (Date.now() - t0 < ms){
      var v = null;
      try { v = fn(); } catch (e) {}
      if (v) { return v; }
      await sleep(80);
    }
    throw new Error('超时：' + label + '（当前 ' + view() + '）');
  }
  window.__onDropPath(SAMPLE);
  await until(function(){ return view() === 'result'; }, 180000, '结果页');
  await sleep(400);
  $('btn-review').click();
  await until(function(){ return view() === 'review'; }, 20000, '复核页');
  await sleep(400);
  $('btn-accept').click();
  await until(function(){ return view() === 'meta'; }, 60000, '④ 页');
  await until(function(){ return (window.__calls.app_info || 0) >= 1; }, 20000, 'app_info');
  await sleep(800);
  window.scrollTo(0, 0);
  // 「更多选项」默认是折叠的（details 关着），outdir 行这时不渲染 —— 必须先展开。
  var more = document.querySelector('#view-meta .more');
  if (more && !more.open) { more.open = true; }
  await sleep(500);
  // ④ 页是「内容区自己滚、动作条不动」：展开后整行仍可能在滚动区外，
  // 滚到中间再量、再截。
  var row = document.querySelector('#view-meta .outdir-row');
  if (row) { row.scrollIntoView({ block: 'center' }); }
  await sleep(450);
  return 'ok';
})()`;

const MEASURE = `(function(){
  function rect(sel){
    var el = document.querySelector(sel);
    if (!el) { return null; }
    var r = el.getBoundingClientRect();
    return { top: r.top, left: r.left, width: r.width, height: r.height,
             bottom: r.bottom, right: r.right };
  }
  return {
    vw: innerWidth, vh: innerHeight, dpr: devicePixelRatio,
    label: rect('#view-meta .outdir-row label'),
    input: rect('#view-meta #m-outdir'),
    btn: rect('#view-meta #btn-outdir'),
    row: rect('#view-meta .outdir-row'),
    text: document.querySelector('#view-meta .outdir-row label').textContent,
    placeholder: document.querySelector('#view-meta #m-outdir').placeholder,
    btnText: document.querySelector('#view-meta #btn-outdir').textContent
  };
})()`;

(async () => {
  const child = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--no-first-run',
    '--no-default-browser-check', '--hide-scrollbars',
    '--force-device-scale-factor=1',
    '--window-size=1040,760',
    '--remote-debugging-port=' + PORT,
    '--user-data-dir=' + PROFILE,
    'about:blank',
  ], { stdio: 'ignore' });

  let ws = null;
  try {
    let target = null;
    for (let i = 0; i < 100; i++) {
      try {
        const r = await fetch('http://127.0.0.1:' + PORT + '/json/list');
        const list = await r.json();
        target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) break;
      } catch (e) { /* 等 */ }
      await sleep(200);
    }
    if (!target) throw new Error('Chrome 没起来');

    ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((res, rej) => {
      ws.addEventListener('open', res);
      ws.addEventListener('error', rej);
    });
    let seq = 0;
    const pending = new Map();
    ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
    });
    const send = (method, params) => new Promise((res) => {
      const id = ++seq;
      pending.set(id, res);
      ws.send(JSON.stringify({ id, method, params: params || {} }));
    });
    const js = async (expr) => {
      const r = await send('Runtime.evaluate', {
        expression: expr, awaitPromise: true, returnByValue: true,
      });
      if (!r || !r.result) throw new Error('求值失败');
      if (r.result.exceptionDetails) {
        throw new Error('页面抛错：' + JSON.stringify(r.result.exceptionDetails).slice(0, 600));
      }
      return r.result.result.value;
    };

    await send('Page.enable');
    await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', {
      width: 1040, height: 760, deviceScaleFactor: 1, mobile: false,
    });
    await send('Page.navigate', { url: URL_ });
    // 等页面真的导航过去（about:blank 的 readyState 也是 complete，不能只看它）。
    for (let i = 0; i < 200; i++) {
      const href = await js('location.href');
      if (href && decodeURI(href) === decodeURI(URL_)) break;
      await sleep(100);
    }
    for (let i = 0; i < 300; i++) {
      const st = await js('document.readyState');
      if (st === 'complete') break;
      await sleep(100);
    }
    await sleep(500);

    const scen = await js(SCENARIO);
    if (scen !== 'ok') throw new Error('场景没跑完：' + scen);

    const meta = await js(MEASURE);
    // 诊断用：整屏一张，确认页面到底长什么样
    {
      const full = await send('Page.captureScreenshot', { format: 'png' });
      if (full && full.result && full.result.data) {
        fs.writeFileSync(path.join(OUTDIR, 'full.png'), Buffer.from(full.result.data, 'base64'));
      }
    }
    const shots = {
      label: { rect: meta.label, pad: 2, cropBottom: 0 },
      input: { rect: meta.input, pad: 2, cropBottom: 0 },
      input_text: { rect: meta.input, pad: 2, cropBottom: 4 },
      btn: { rect: meta.btn, pad: 2, cropBottom: 0 },
    };
    async function shootAll(prefix) {
      const out = {};
      for (const [name, spec] of Object.entries(shots)) {
        const r = spec.rect;
        if (!r) { out[name] = null; continue; }
        const x = Math.max(0, r.left - spec.pad);
        const y = Math.max(0, r.top - spec.pad);
        const w = Math.min(meta.vw - x, r.width + spec.pad * 2);
        const h = Math.min(meta.vh - y, r.height + spec.pad * 2);
        const clip = { x, y, width: w, height: h - spec.cropBottom, scale: 4 };
        const shot = await send('Page.captureScreenshot', {
          format: 'png', clip, captureBeyondViewport: false,
        });
        if (!shot || !shot.result || !shot.result.data) {
          throw new Error('截图失败：' + prefix + name);
        }
        const file = path.join(OUTDIR, prefix + name + '.png');
        fs.writeFileSync(file, Buffer.from(shot.result.data, 'base64'));
        out[name] = { file, clip, rect: r, pad: spec.pad, cropBottom: spec.cropBottom };
      }
      return out;
    }

    // 第一组：当前实现（padding: 4px 0 5px）
    const items = await shootAll('');

    // 第二组：把 padding 临时改回改前的 `3px 0 6px`（只改内存内联样式，不落盘），
    // 这样两组是同一页面、同一视口、同一时刻的 A/B，比跨版本对照硬。
    await js("(function(){var el=document.querySelector('#view-meta #m-outdir');"
      + "el.style.padding='3px 0 6px';return 'ok';})()");
    await sleep(400);
    const itemsOld = await shootAll('old_');
    await js("(function(){var el=document.querySelector('#view-meta #m-outdir');"
      + "el.style.padding='';return 'ok';})()");

    fs.writeFileSync(path.join(OUTDIR, 'rects.json'), JSON.stringify({
      url: URL_, meta, items, itemsOld,
    }, null, 2), 'utf8');
    console.log(JSON.stringify({ ok: true, out: OUTDIR, meta }, null, 2));
  } finally {
    try { if (ws) ws.close(); } catch (e) { /* 忽略 */ }
    try { child.kill(); } catch (e) { /* 忽略 */ }
    try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) { /* 忽略 */ }
  }
})().catch((e) => {
  console.error('✗ ' + (e && e.message ? e.message : e));
  process.exit(1);
});
