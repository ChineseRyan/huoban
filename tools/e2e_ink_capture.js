// 4 倍截图取墨迹中线：给 e2e_ink.py 用的浏览器侧。
//
// 它只做三件事：把页面驱动到目标屏、量指定元素的 rect、按 rect 用
// `Page.captureScreenshot{scale:4}` 各截一张图存盘。像素分析在 Python 侧做
// （Pillow 已在项目依赖里）。
//
// 用法（由 tools/e2e_ink.py 调起，不单独用）：
//   node tools/e2e_ink_capture.js <页面URL> <输出目录> <样本TXT路径> [--target=meta|prefs] [--mutate]
//
//   --target=meta   ④ 页「输出到」那一行：输出到 / 跟随偏好 / 选目录（默认）
//   --target=prefs  偏好页「输出到」那一行：路径文字 + 右侧小箭头（深浅各一组）
//   --mutate        反证用：在内存里把那一行的排版弄坏（只注入 <style>，不写盘）
const { spawn } = require('child_process');
const os = require('os');
const fs = require('fs');
const path = require('path');

const CHROME = process.env.CHROME || '';
const args = process.argv.slice(2);
const positional = args.filter((a) => !a.startsWith('--'));
const [URL_, OUTDIR, SAMPLE] = positional;
const TARGET = (args.find((a) => a.startsWith('--target=')) || '--target=meta').split('=')[1];
const MUTATE = args.includes('--mutate');
// 等价样式改写：把 var() 形式的字号/行高/字族用等价的字面值再声明一遍。
// 渲染应当逐像素相同（验收「换等价样式写法必须绿」）。
const EQUIV = args.includes('--equiv');
if (!URL_ || !OUTDIR || !SAMPLE) {
  console.error('用法: node e2e_ink_capture.js <URL> <输出目录> <样本路径> [--target=meta|prefs] [--mutate]');
  process.exit(2);
}
if (!CHROME || !fs.existsSync(CHROME)) {
  console.error('找不到浏览器：请设 CHROME');
  process.exit(2);
}
fs.mkdirSync(OUTDIR, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9500 + Math.floor(Math.random() * 300);
const PROFILE = fs.mkdtempSync(path.join(os.tmpdir(), 'e2e-ink-'));

// 85 字级长路径：让偏好页那一行走「省略显示」，同时保持 `.pf-pth` 字号档。
const LONG_PATH = 'D:\\我的文档\\书稿备份\\2026年长篇合集\\网文精校\\第一批' +
  '\\已通过三审的稿子\\最终定稿版\\上传用\\按书名分好\\活板成品输出目录';

const HELPERS = `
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
`;

const SCENARIO_META = `(async function(){
  var SAMPLE = ${JSON.stringify(SAMPLE)};
  ${HELPERS}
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

const SCENARIO_PREFS = `(async function(){
  ${HELPERS}
  // 三个状态共用这一行：未配目录（15px serif「与书稿放在一起」）、长路径浅色、长路径深色。
  // 每次换完都回到首页再进偏好页，让 drawPrefs 按新值重画、省略重新算。
  window.__setOutdir = async function(v){
    await fetch('/api', {method:'POST', headers:{'content-type':'application/json'},
      body: JSON.stringify({method:'prefs_save', args:[{outdir: v, format: 'epub'}]})});
    var back = document.getElementById('pf-back');
    if (back) { back.click(); await sleep(400); }
    document.getElementById('btn-prefs').click();
    await until(function(){ return view() === 'prefs'; }, 15000, '偏好页');
    await sleep(1400);
  };
  document.documentElement.setAttribute('data-dark', '0');
  await window.__setOutdir('');   // 一、未配目录
  return 'ok';
})()`;

const MEASURE_META = `(function(){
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

const MEASURE_PREFS = `(function(){
  function rect(sel){
    var el = document.querySelector(sel);
    if (!el) { return null; }
    var r = el.getBoundingClientRect();
    var st = getComputedStyle(el);
    return { top: r.top, left: r.left, width: r.width, height: r.height,
             bottom: r.bottom, right: r.right,
             fontSize: st.fontSize, lineHeight: st.lineHeight, paddingTop: st.paddingTop };
  }
  var v = document.querySelector('#pf-outdir-v');
  var arrow = document.querySelector('#pf-outdir .chev');
  return {
    vw: innerWidth, vh: innerHeight, dpr: devicePixelRatio,
    text: rect('#pf-outdir-v'),
    chev: rect('#pf-outdir .chev'),
    textContent: v ? v.textContent : null,
    chevContent: arrow ? arrow.textContent : null,
    dark: document.documentElement.getAttribute('data-dark'),
    row: rect('#pf-outdir')
  };
})()`;

// 图标墨迹场景：只驱动状态，截图由外层按选择器裁。
// 判据在 Python 侧：每个图标区域着色像素 > 0；交互态必须比初始态多。
const SCENARIO_ICONS = `(async function(){
  ${HELPERS}
  // 文件选择框由桥的桩代替，点「输出到」就直接拿到这个路径。
  window.__pickDir = 'D:\\\\w249\\\\图标墨迹验收';
  var back = document.getElementById('pf-back');
  if (back) { back.click(); await sleep(300); }
  document.documentElement.setAttribute('data-dark', '0');
  return 'ok';
})()`;

const ICON_STEPS = [
  // [状态名, 选择器, 动作, 截图 pad]
  ['theme-drop', '#btn-theme', null, 6],
  ['seal-drop', '#btn-prefs', null, 6],
  ['chev-prefs', '#pf-chev', 'open-prefs', 3],
  ['fonts-on-path', '#pf-fonts .box svg path', 'fonts-on', 2],
  ['fonts-off-path', '#pf-fonts .box svg path', 'fonts-off', 2],
  ['single-on-path', '#pf-single .box svg path', 'single-on', 2],
  ['single-off-path', '#pf-single .box svg path', 'single-off', 2],
  ['clear-shown-svg', '#pf-outdir-clear svg', 'clear-shown', 3],
  ['clear-hidden-svg', '#pf-outdir-clear svg', 'clear-hidden', 3],
];

const ICON_ACTIONS = {
  'open-prefs': "(function(){document.getElementById('btn-prefs').click();return 1;})()",
  'fonts-on': "(function(){var b=document.getElementById('pf-fonts');if(!b.classList.contains('on'))b.click();return b.className;})()",
  'fonts-off': "(function(){var b=document.getElementById('pf-fonts');if(b.classList.contains('on'))b.click();return b.className;})()",
  'single-on': "(function(){var b=document.getElementById('pf-single');if(!b.classList.contains('on'))b.click();return b.className;})()",
  'single-off': "(function(){var b=document.getElementById('pf-single');if(b.classList.contains('on'))b.click();return b.className;})()",
  'clear-shown': "(function(){document.getElementById('pf-outdir').click();return 1;})()",
  'clear-hidden': "(function(){document.getElementById('pf-outdir-clear').click();return 1;})()",
};

// 字体前置检查：**量墨迹之前**先确认包内 Noto Serif SC 真的加载了。
// 字体缺失时字会回落到系统字体（CI 的 windows runner 上就是这样），墨迹中线必然变，
// 那时量出来的数与判据都不再代表发布版；必须报 skipped，不能报 passed，也不能当成
// failed（开发者 2026-12-02 定的口径）。检测走 document.fonts（真加载状态），
// 不看文件在不在。
const FONT_PROBE = `(async function(){
  var fam = '13.5px "Noto Serif SC"';
  var out = {
    supported: !!(document.fonts && document.fonts.load && document.fonts.check),
    status: document.documentElement.getAttribute('data-font-status') || '',
    check: false, load: 0, loaded: 0, error: 0, declared: [], loadErr: ''
  };
  if (!out.supported) { return out; }
  try { await document.fonts.ready; } catch (e) { out.loadErr = String(e); }
  try {
    var faces = await document.fonts.load(fam, '测试汉字');
    out.load = (faces || []).length;
  } catch (e) { out.loadErr = String(e && e.message ? e.message : e); }
  try { out.check = !!document.fonts.check(fam, '测试汉字'); } catch (e) {
    out.loadErr = out.loadErr || String(e);
  }
  try {
    document.fonts.forEach(function(f){
      if (/Noto\\s*Serif\\s*SC/i.test(f.family)) {
        out.declared.push({family: f.family, status: f.status});
        if (f.status === 'loaded') { out.loaded += 1; }
        if (f.status === 'error') { out.error += 1; }
      }
    });
  } catch (e) { /* 忽略 */ }
  out.status = document.documentElement.getAttribute('data-font-status') || out.status || '';
  return out;
})()`;

const MUTATE_META = "(function(){var s=document.createElement('style');s.id='e2e-mutate';"
  + "s.textContent='#view-meta #m-outdir{padding-top:7px !important;padding-bottom:2px !important;}';"
  + "document.head.appendChild(s);return 'ok';})()";
const MUTATE_PREFS = "(function(){var s=document.createElement('style');s.id='e2e-mutate';"
  + "s.textContent='#pf-outdir-v{padding-top:4px !important;}';"
  + "document.head.appendChild(s);return 'ok';})()";
const MUTATE_ICONS = "(function(){var s=document.createElement('style');s.id='e2e-mutate';"
  + "s.textContent='.pf-chk .box svg path, .pf-clear svg path{opacity:0 !important;}';"
  + "document.head.appendChild(s);return 'ok';})()";
// 等价改写：用字面值重声明 var() 已经算出来的同一组值（不改任何渲染结果）。
const EQUIV_JS = "(function(){var old=document.getElementById('e2e-equiv');if(old){old.remove();}"
  + "var v=document.querySelector('#pf-outdir-v');if(!v){return 'no-v';}"
  + "var st=getComputedStyle(v);var s=document.createElement('style');"
  + "s.id='e2e-equiv';s.textContent='#pf-outdir-v{font-size:'+st.fontSize+';line-height:'+st.lineHeight"
  + "+';font-family:'+st.fontFamily+';letter-spacing:'+st.letterSpacing+';}';"
  + "document.head.appendChild(s);return 'ok';})()";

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

    // 字体前置检查：必须在任何截图/量测之前。缺字体 → 只写 skip 结果、不截图。
    // 判据只认「@font-face 那个 face 真的 loaded」：实测 Chrome 的
    // document.fonts.check() 在字体 404、face.status='error' 时**仍返回 true**，
    // 拿它当判据会假绿（旧版产品侧的 data-font-status 就是这么误报的）。
    const font = await js(FONT_PROBE);
    const fontOk = !!(font && font.supported && font.loaded > 0 && font.load > 0
      && font.error === 0);
    console.log('[font] ' + JSON.stringify(font));

    if (!fontOk && TARGET !== 'icons') {
      // icons 只量 SVG 图标，不依赖字体；meta/prefs 量的是字的墨迹中线，字体不对就不该量。
      const reason = '缺字体：内置 Noto Serif SC 未加载（已回落到系统字体），墨迹中线不可信';
      const out = { ok: false, skipped: true, target: TARGET, skip_reason: reason, font };
      fs.writeFileSync(path.join(OUTDIR, 'rects.json'), JSON.stringify(out, null, 2), 'utf8');
      console.log(JSON.stringify({ ok: true, skipped: true, target: TARGET, reason }, null, 2));
      return;
    }

    const scen = await js(TARGET === 'prefs' ? SCENARIO_PREFS
      : TARGET === 'icons' ? SCENARIO_ICONS : SCENARIO_META);
    if (scen !== 'ok') throw new Error('场景没跑完：' + scen);

    if (MUTATE && TARGET !== 'icons') {
      await js(TARGET === 'prefs' ? MUTATE_PREFS : MUTATE_META);
      await sleep(500);
    }

    if (TARGET === 'prefs') {
      // 三个状态各量一次、各截一组：未配目录 / 长路径浅色 / 长路径深色。
      // CSS 只认 html[data-dark]，直接改属性即可。
      const LONG = JSON.stringify(LONG_PATH);
      const plan = [
        { name: 'empty', outdir: '', dark: false, desc: '未配目录（与书稿放在一起）' },
        { name: 'light', outdir: LONG, dark: false, desc: '长路径·浅色' },
        { name: 'dark', outdir: LONG, dark: true, desc: '长路径·深色' },
      ];
      const out = { target: TARGET, mutate: MUTATE, equiv: EQUIV, states: {}, meta: null, font };
      for (const st of plan) {
        await js('window.__setOutdir(' + JSON.stringify(st.outdir) + ')');
        await js("document.documentElement.setAttribute('data-dark','"
          + (st.dark ? '1' : '0') + "')");
        await sleep(320);   // 颜色有 100ms 过渡
        if (EQUIV) { await js(EQUIV_JS); }
        const m = await js(MEASURE_PREFS);
        out.meta = { vw: m.vw, vh: m.vh, dpr: m.dpr };
        const shots = { text: { rect: m.text, pad: 3 }, chev: { rect: m.chev, pad: 4 } };
        const items = {};
        for (const [name, spec] of Object.entries(shots)) {
          const r = spec.rect;
          if (!r) { items[name] = null; continue; }
          const x = Math.max(0, r.left - spec.pad);
          const y = Math.max(0, r.top - spec.pad);
          const w = Math.min(m.vw - x, r.width + spec.pad * 2);
          const h = Math.min(m.vh - y, r.height + spec.pad * 2);
          const clip = { x, y, width: w, height: h, scale: 4 };
          const shot = await send('Page.captureScreenshot', {
            format: 'png', clip, captureBeyondViewport: false,
          });
          if (!shot || !shot.result || !shot.result.data) {
            throw new Error('截图失败：' + st.name + '-' + name);
          }
          const file = path.join(OUTDIR, st.name + '_' + name + '.png');
          fs.writeFileSync(file, Buffer.from(shot.result.data, 'base64'));
          items[name] = { file, clip, rect: r };
        }
        out.states[st.name] = {
          desc: st.desc,
          items,
          textContent: m.textContent,
          chevContent: m.chevContent,
          textFont: m.text ? { fontSize: m.text.fontSize, lineHeight: m.text.lineHeight } : null,
          chevFont: m.chev ? { fontSize: m.chev.fontSize, lineHeight: m.chev.lineHeight } : null,
          row: m.row,
          dark: m.dark,
        };
      }
      fs.writeFileSync(path.join(OUTDIR, 'rects.json'), JSON.stringify(out, null, 2), 'utf8');
      console.log(JSON.stringify({ ok: true, out: OUTDIR, target: TARGET, mutate: MUTATE, equiv: EQUIV }, null, 2));
    } else if (TARGET === 'icons') {
      const out = { target: TARGET, mutate: MUTATE, states: {}, font };
      if (MUTATE) { await js(MUTATE_ICONS); await sleep(300); }
      async function snap(name, sel, pad) {
        const info = await js("(function(){var el=document.querySelector(" + JSON.stringify(sel) + ");"
          + "if(!el)return {found:false};var r=el.getBoundingClientRect();"
          + "var st=getComputedStyle(el);return {found:true,l:r.left,t:r.top,w:r.width,h:r.height,"
          + "opacity:st.opacity,visibility:st.visibility,display:st.display,"
          + "stroke:st.stroke,color:st.color,background:st.backgroundColor};})()");
        if (!info.found) { out.states[name] = { sel, found: false }; return; }
        if (info.w <= 0 || info.h <= 0 || info.visibility === 'hidden'
            || info.display === 'none' || info.opacity === '0') {
          out.states[name] = { sel, found: true, rect: info, zero: true };
          return;
        }
        const x = Math.max(0, info.l - pad);
        const y = Math.max(0, info.t - pad);
        const w = Math.min(1040 - x, info.w + pad * 2);
        const h = Math.min(760 - y, info.h + pad * 2);
        const clip = { x, y, width: w, height: h, scale: 4 };
        const shot = await send('Page.captureScreenshot', {
          format: 'png', clip, captureBeyondViewport: false,
        });
        if (!shot || !shot.result || !shot.result.data) {
          throw new Error('截图失败：' + name);
        }
        const file = path.join(OUTDIR, 'icon_' + name + '.png');
        fs.writeFileSync(file, Buffer.from(shot.result.data, 'base64'));
        out.states[name] = { sel, found: true, rect: info, clip, file };
      }
      for (const [name, sel, action, pad] of ICON_STEPS) {
        if (action) {
          await js(ICON_ACTIONS[action]);
          await sleep(action === 'open-prefs' ? 900 : 450);
        }
        await snap(name, sel, pad);
      }
      fs.writeFileSync(path.join(OUTDIR, 'icons.json'), JSON.stringify(out, null, 2), 'utf8');
      console.log(JSON.stringify({ ok: true, out: OUTDIR, target: TARGET, mutate: MUTATE }, null, 2));
    } else {
      const meta = await js(MEASURE_META);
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
        url: URL_, target: 'meta', mutate: MUTATE, meta, items, itemsOld, font,
      }, null, 2), 'utf8');
      console.log(JSON.stringify({ ok: true, out: OUTDIR, target: 'meta', mutate: MUTATE }, null, 2));
    }
  } finally {
    try { if (ws) ws.close(); } catch (e) { /* 忽略 */ }
    try { child.kill(); } catch (e) { /* 忽略 */ }
    try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) { /* 忽略 */ }
  }
})().catch((e) => {
  console.error('✗ ' + (e && e.message ? e.message : e));
  process.exit(1);
});
