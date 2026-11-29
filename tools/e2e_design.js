#!/usr/bin/env node
// 设计稿量化验收：量「两态之间 / 深浅两版之间」元素几何，差 > 容差就报红。
//
// 为什么要有这支：设计稿反复栽在「对齐」和「两态一致性」上，人眼和自检表都漏。
// 真实事故（2026-11-28，`designs/④页-输出到-两种状态.html` 的早期版本）：稿子说
// 「两态行高都是 29，不跳」，量容器确实没动，但加了清空叉之后**行内元素整体下沉 2.5px**
// —— 设计那边量的是框，不是内容。这支工具量的是指定元素自己的 rect，两态一比就露。
//
// 用法（参数式，不写死稿子）：
//
//   node tools/e2e_design.js --url "designs/④页-输出到-两种状态.html" \
//     --selectors ".outdir-row,#m-outdir,#btn-outdir,#m-outdir-clear" \
//     --step '跟偏好:.ck-bar [data-state="follow"]' \
//     --step '已指定:.ck-bar [data-state="set"]' \
//     --frame ".frame"
//
//   --step 名称:选择器        点击该元素（第一个匹配）后量一次
//   --step 名称:js:<代码>     执行一段 JS 后量一次（切主题、填值这类）
//   --frame 选择器            每个匹配的 frame 各量一份（深浅两版就靠它）；
//                             坐标一律相对所在 frame 的左上角，跨 frame 也能比
//   --diff within|cross|all|pairs:a-b,c-d|elements
//        within（默认）：同一 frame 内，相邻两步比 —— 验「两态一致」
//        cross：同一步骤下，相邻两个 frame 比 —— 验「深浅一致」
//        all：全部两两比；pairs：显式指定快照序号（序号 = 步序 × 帧数 + 帧序）
//        elements：同一个快照里，选择器按顺序两两比（A vs B、C vs D…）——
//                  「复核与装帧等宽」这种是跨元素，不是跨态，走这个
//   --tolerance 0.5           差超过它报红
//   --props top,left,height   要比的属性。默认 top,left,height —— **宽度默认不比**：
//                             两态里内容增删（比如清除叉出现）本来就会挤压输入框宽度，
//                             那是设计行为，拿来报红会把真问题淹掉。四样始终都量进快照，
//                             要比宽度就写 --props top,left,width,height。
//   --size 1600x900           视口
//   --settle 300              每步之后等多久（给 CSS transition 落定）
//   --wait 选择器             先等这个元素出现再开始
//   --json                    另外输出一份机器可读的报告
//   --full                    全列（差为 0 的行也打）
//
// 自检：
//   node tools/e2e_design.js --self-test
//     造两份夹具（一份故意错位、一份正确），证明工具「坏稿会红、好稿会绿」。
//
// 只读：打开稿子用 file://，不写被量的文件；临时夹具写在系统临时目录。
const { spawn } = require('child_process');
const os = require('os');
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

const DEFAULT_CHROME = 'D:\\software\\CentBrowser\\Application\\chrome.exe';
const PROPS = ['top', 'left', 'width', 'height'];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function chromePath() {
  const env = process.env.CHROME;
  if (env && fs.existsSync(env)) return env;
  if (fs.existsSync(DEFAULT_CHROME)) return DEFAULT_CHROME;
  throw new Error('找不到浏览器：请设 CHROME=D:\\software\\CentBrowser\\Application\\chrome.exe');
}

function toUrl(p) {
  if (/^(file|https?):/i.test(p)) return p;
  return pathToFileURL(path.resolve(p)).href;
}

// ---------------------------------------------------------------------------
// 参数
// ---------------------------------------------------------------------------

function parseArgs(argv) {
  const out = {
    url: '', selectors: [], steps: [], frame: '', diff: 'within',
    tolerance: 0.5, props: ['top', 'left', 'height'],
    size: '1600x900', settle: 300, wait: '',
    json: false, full: false, selfTest: false, name: '',
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => {
      const v = argv[++i];
      if (v === undefined) throw new Error(a + ' 后面缺值');
      return v;
    };
    if (a === '--url') out.url = next();
    else if (a === '--selectors') out.selectors = next().split(',').map((s) => s.trim()).filter(Boolean);
    else if (a === '--props') {
      const ps = next().split(',').map((s) => s.trim()).filter(Boolean);
      for (const p of ps) {
        if (!PROPS.includes(p)) throw new Error('--props 只认 top/left/width/height：' + p);
      }
      out.props = ps;
    }
    else if (a === '--step') {
      const raw = next();
      const cut = raw.indexOf(':');
      if (cut <= 0) throw new Error('--step 要写成「名称:选择器」或「名称:js:代码」：' + raw);
      out.steps.push({ name: raw.slice(0, cut), body: raw.slice(cut + 1) });
    }
    else if (a === '--frame') out.frame = next();
    else if (a === '--diff') out.diff = next();
    else if (a === '--tolerance') out.tolerance = Number(next());
    else if (a === '--size') out.size = next();
    else if (a === '--settle') out.settle = Number(next());
    else if (a === '--wait') out.wait = next();
    else if (a === '--name') out.name = next();
    else if (a === '--json') out.json = true;
    else if (a === '--full') out.full = true;
    else if (a === '--self-test') out.selfTest = true;
    else throw new Error('不认识的参数：' + a);
  }
  return out;
}

// ---------------------------------------------------------------------------
// 页面：起 Chrome + CDP
// ---------------------------------------------------------------------------

async function withPage(opts, fn) {
  const chrome = chromePath();
  const port = 9300 + Math.floor(Math.random() * 400);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'e2e-design-'));
  const [w, h] = String(opts.size).split('x').map(Number);
  const child = spawn(chrome, [
    '--headless=new',
    '--remote-debugging-port=' + port,
    '--user-data-dir=' + profile,
    '--disable-gpu',
    '--no-sandbox',
    '--no-first-run',
    '--no-default-browser-check',
    '--hide-scrollbars',
    '--force-device-scale-factor=1',
    '--window-size=' + (w || 1600) + ',' + (h || 900),
    opts.url,
  ], { stdio: 'ignore' });

  let ws = null;
  try {
    let target = null;
    for (let i = 0; i < 100; i++) {
      try {
        const res = await fetch('http://127.0.0.1:' + port + '/json/list');
        const list = await res.json();
        target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) break;
      } catch (e) { /* 还没起来 */ }
      await sleep(200);
    }
    if (!target) throw new Error('Chrome 没起来（端口 ' + port + '）');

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
      if (!r || !r.result) throw new Error('求值失败：' + String(expr).slice(0, 160));
      if (r.result.exceptionDetails) {
        throw new Error('页面里抛错：' + JSON.stringify(r.result.exceptionDetails).slice(0, 500));
      }
      return r.result.result.value;
    };

    await send('Page.enable');
    await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', {
      width: w || 1600, height: h || 900, deviceScaleFactor: 1, mobile: false,
    });
    // 页面地址直接作为 Chrome 的启动参数给 —— 这条最稳：走 CDP 的 Page.navigate
    // 在这台机器上试过，file:// 中文路径的稿子有时根本不生效（返回成功、页面仍是
    // about:blank）。启动参数交给浏览器自己开，没有这个问题。
    const targetUrl = decodeURI(opts.url);
    for (let i = 0; i < 200; i++) {
      const href = await js('location.href');
      if (href && decodeURI(href) === targetUrl) break;
      await sleep(100);
    }
    const landed = await js('location.href');
    if (!landed || decodeURI(landed) !== targetUrl) {
      throw new Error('页面没打开：想开 ' + opts.url + '，实际停在 ' + String(landed));
    }
    // 等页面加载完（有些稿子很大，1.6MB 那种）。
    for (let i = 0; i < 300; i++) {
      const st = await js('document.readyState');
      if (st === 'complete') break;
      await sleep(100);
    }
    if (opts.wait) {
      for (let i = 0; i < 100; i++) {
        const found = await js('!!document.querySelector(' + JSON.stringify(opts.wait) + ')');
        if (found) break;
        await sleep(100);
      }
    }
    await sleep(opts.settle);

    return await fn(js);
  } finally {
    try { if (ws) ws.close(); } catch (e) { /* 忽略 */ }
    try { child.kill(); } catch (e) { /* 忽略 */ }
    try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) { /* 忽略 */ }
  }
}

// ---------------------------------------------------------------------------
// 量一次
// ---------------------------------------------------------------------------

function measureExpr(selectors, frameSel) {
  return `(() => {
    const SEL = ${JSON.stringify(selectors)};
    const FR = ${JSON.stringify(frameSel || '')};
    function frameName(f, i) {
      const d = f.getAttribute('data-dark');
      const view = f.getAttribute('data-view') || '';
      const VIEW = { result: '结果页', meta: '确认页', prefs: '偏好页', done: '完成页',
                     review: '复核页', drop: '首屏', about: '关于页', error: '错误页' };
      let name = d === '1' ? '深色' : (d === '0' ? '浅色' : '');
      if (!name) {
        const lab = f.getAttribute('data-label') || f.getAttribute('aria-label') || f.id;
        name = lab || ('帧' + (i + 1));
      }
      // 同一份稿里可能有「浅色·结果页」「浅色·确认页」两帧，只靠深浅会重名。
      if (view) name += '·' + (VIEW[view] || view);
      return name;
    }
    const frames = FR ? Array.from(document.querySelectorAll(FR)) : [];
    const scopes = frames.length
      ? frames.map((f, i) => ({ el: f, name: frameName(f, i) }))
      : [{ el: null, name: '页面' }];
    const out = [];
    scopes.forEach(function (s) {
      const o = s.el ? s.el.getBoundingClientRect() : { top: 0, left: 0 };
      const row = { frame: s.name, rects: {} };
      SEL.forEach(function (sel) {
        const el = s.el ? s.el.querySelector(sel) : document.querySelector(sel);
        if (!el) { row.rects[sel] = null; return; }
        const st = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        const visible = !(el.hidden || st.display === 'none' || st.visibility === 'hidden'
                          || (r.width === 0 && r.height === 0));
        // 不可见就记 null，**不能记 0**：记 0 会让两态对比凭空多出一个几百像素的差
        // （hidden 元素的 rect 是 0×0、左上角 0,0）。对比时 null 一律跳过。
        if (!visible) { row.rects[sel] = null; return; }
        row.rects[sel] = {
          top: +(r.top - o.top).toFixed(2),
          left: +(r.left - o.left).toFixed(2),
          width: +r.width.toFixed(2),
          height: +r.height.toFixed(2),
          visible: true,
        };
      });
      out.push(row);
    });
    return out;
  })()`;
}

async function applyStep(js, step) {
  let expr;
  if (step.body.startsWith('js:')) {
    expr = '(async () => { ' + step.body.slice(3) + ' })()';
  } else {
    expr = `(() => {
      const el = document.querySelector(${JSON.stringify(step.body)});
      if (!el) throw new Error('找不到要点的元素：' + ${JSON.stringify(step.body)});
      el.scrollIntoView({ block: 'center' });
      el.click();
      return 'clicked';
    })()`;
  }
  await js(expr);
}

/** 跑完全部步骤，返回快照数组（步序主序 × 帧次序）。 */
async function collect(opts) {
  return withPage(opts, async (js) => {
    const snaps = [];
    for (let si = 0; si < opts.steps.length; si++) {
      const step = opts.steps[si];
      await applyStep(js, step);
      await sleep(opts.settle);
      await js('window.scrollTo(0, 0); "ok"');
      const rows = await js(measureExpr(opts.selectors, opts.frame));
      for (const row of rows) {
        snaps.push({
          index: snaps.length,
          stepIndex: si,
          step: step.name,
          frame: row.frame,
          rects: row.rects,
        });
      }
    }
    return snaps;
  });
}

// ---------------------------------------------------------------------------
// 对比
// ---------------------------------------------------------------------------

function pairList(mode, snaps) {
  const pairs = [];
  const steps = Array.from(new Set(snaps.map((s) => s.stepIndex)));
  const frames = Array.from(new Set(snaps.map((s) => s.frame)));
  const byKey = (si, fr) => snaps.find((s) => s.stepIndex === si && s.frame === fr);
  const push = (a, b) => { if (a && b) pairs.push([a, b]); };

  if (mode.startsWith('pairs:')) {
    const spec = mode.slice(6);
    for (const part of spec.split(',')) {
      const [x, y] = part.split('-').map((n) => Number(n.trim()));
      if (!Number.isFinite(x) || !Number.isFinite(y)) {
        throw new Error('pairs 写法不对：' + spec);
      }
      push(snaps[x], snaps[y]);
    }
    return pairs;
  }
  if (mode === 'within') {
    for (const fr of frames) {
      for (let i = 1; i < steps.length; i++) push(byKey(steps[i - 1], fr), byKey(steps[i], fr));
    }
    return pairs;
  }
  if (mode === 'cross') {
    for (const si of steps) {
      for (let i = 1; i < frames.length; i++) push(byKey(si, frames[i - 1]), byKey(si, frames[i]));
    }
    return pairs;
  }
  if (mode === 'all') {
    for (let i = 0; i < snaps.length; i++) {
      for (let j = i + 1; j < snaps.length; j++) pairs.push([snaps[i], snaps[j]]);
    }
    return pairs;
  }
  throw new Error('--diff 只认 within / cross / all / pairs:a-b,c-d');
}

function comparePair(a, b, selectors, props, tol) {
  const rows = [];
  for (const sel of selectors) {
    for (const prop of props) {
      const ra = a.rects[sel];
      const rb = b.rects[sel];
      const va = ra ? ra[prop] : null;
      const vb = rb ? rb[prop] : null;
      let diff = null;
      let bad = false;
      let note = '';
      if (va === null || vb === null) {
        if (va === null && vb === null) note = '两侧都没这个元素';
        else if (va === null) note = '前一侧不可见';
        else note = '后一侧不可见';
      } else {
        diff = Number((vb - va).toFixed(2));
        bad = Math.abs(diff) > tol;
      }
      rows.push({ selector: sel, prop, a: va, b: vb, diff, bad, note });
    }
  }
  return rows;
}

/** 同一快照内，两个选择器之间比（「复核 与 装帧 等宽」这种就是它）。 */
function compareElements(snap, selA, selB, props, tol) {
  const rows = [];
  const ra = snap.rects[selA];
  const rb = snap.rects[selB];
  for (const prop of props) {
    const va = ra ? ra[prop] : null;
    const vb = rb ? rb[prop] : null;
    let diff = null;
    let bad = false;
    let note = '';
    if (va === null || vb === null) {
      if (va === null && vb === null) note = '两个元素都没有';
      else if (va === null) note = selA + ' 不可见';
      else note = selB + ' 不可见';
    } else {
      diff = Number((vb - va).toFixed(2));
      bad = Math.abs(diff) > tol;
    }
    rows.push({ selector: selA + '  vs  ' + selB, prop, a: va, b: vb, diff, bad, note });
  }
  return rows;
}

// ---------------------------------------------------------------------------
// 打印
// ---------------------------------------------------------------------------

function fmtNum(v) {
  return v === null || v === undefined ? '—' : (Math.abs(v) < 0.005 ? '0.00' : v.toFixed(2));
}

/** `--diff elements`：同一快照里，选择器按顺序两两比（A vs B、C vs D…）。 */
function printElements(title, snaps, selectors, props, tol, full) {
  const pairs = [];
  for (let i = 0; i + 1 < selectors.length; i += 2) pairs.push([selectors[i], selectors[i + 1]]);
  if (!pairs.length) throw new Error('--diff elements 至少要给两个选择器（两两配对）');
  console.log('\n=== ' + title + ' ===');
  console.log('比对的属性：' + props.join(' / ') + ' · 容差 ' + tol + 'px'
    + ' · 配对：' + pairs.map((p) => p[0] + ' vs ' + p[1]).join('；'));
  let badTotal = 0, rowsTotal = 0;
  for (const snap of snaps) {
    let body = '';
    let rowsInSnap = 0;
    let badInSnap = 0;
    for (const [sa, sb] of pairs) {
      const rows = compareElements(snap, sa, sb, props, tol);
      rowsTotal += rows.length;
      rowsInSnap += rows.length;
      const bad = rows.filter((r) => r.bad);
      badInSnap += bad.length;
      badTotal += bad.length;
      const moved = rows.filter((r) => r.diff !== null && Math.abs(r.diff) > 0.004);
      if (!moved.length) continue;
      for (const r of rows) {
        const show = full || (r.diff !== null && Math.abs(r.diff) > 0.004) || r.bad || r.note;
        if (!show) continue;
        body += '| `' + sa + '` vs `' + sb + '` | ' + r.prop + ' | ' + fmtNum(r.a) + ' | '
          + fmtNum(r.b) + ' | ' + (r.diff === null ? '—' : (r.diff > 0 ? '+' : '') + r.diff.toFixed(2))
          + ' | ' + (r.bad ? '**红**' : (r.note ? '跳过' : 'ok'))
          + (r.note ? ' ' + r.note : '') + ' |\n';
      }
    }
    console.log('\n── ' + snap.step + '·' + snap.frame + ' ──');
    if (!body) {
      console.log('   ' + rowsInSnap + ' 项全部一致');
      continue;
    }
    console.log('\n| 元素对 | 属性 | 前者 | 后者 | 差 | 判定 |');
    console.log('|---|---|---|---|---|---|');
    process.stdout.write(body);
  }
  console.log('\n汇总：' + snaps.length + ' 个快照、' + rowsTotal + ' 项，'
    + badTotal + ' 项超过 ' + tol + 'px');
  return badTotal;
}

function printReport(title, pairs, selectors, props, tol, full) {
  console.log('\n=== ' + title + ' ===');
  console.log('比对的属性：' + props.join(' / ') + ' · 容差 ' + tol + 'px');
  let badTotal = 0, rowsTotal = 0, pairsWithDiff = 0;
  for (const [a, b] of pairs) {
    const rows = comparePair(a, b, selectors, props, tol);
    rowsTotal += rows.length;
    const bad = rows.filter((r) => r.bad);
    const moved = rows.filter((r) => r.diff !== null && Math.abs(r.diff) > 0.004);
    badTotal += bad.length;
    if (moved.length) pairsWithDiff++;
    console.log('\n── ' + a.step + '·' + a.frame + '  →  ' + b.step + '·' + b.frame + ' ──');
    const skipped = rows.filter((r) => r.diff === null);
    if (!moved.length && !bad.length) {
      console.log('   ' + (rows.length - skipped.length) + ' 项全部 0.00px'
        + (skipped.length ? '（另有 ' + skipped.length + ' 项一侧不可见，跳过）' : ''));
      continue;
    }
    console.log('\n| 选择器 | 属性 | ' + a.step + '·' + a.frame + ' | '
      + b.step + '·' + b.frame + ' | 差 | 判定 |');
    console.log('|---|---|---|---|---|---|');
    for (const r of rows) {
      const show = full || (r.diff !== null && Math.abs(r.diff) > 0.004) || r.bad || r.note;
      if (!show) continue;
      const mark = r.bad ? '**红**' : (r.note ? '跳过' : 'ok');
      const note = r.note ? ' ' + r.note : '';
      console.log('| `' + r.selector + '` | ' + r.prop + ' | ' + fmtNum(r.a) + ' | '
        + fmtNum(r.b) + ' | ' + (r.diff === null ? '—' : (r.diff > 0 ? '+' : '') + r.diff.toFixed(2))
        + ' | ' + mark + note + ' |');
    }
  }
  console.log('\n汇总：' + pairs.length + ' 对快照、' + rowsTotal + ' 项，'
    + pairsWithDiff + ' 对有位移，' + badTotal + ' 项超过 ' + tol + 'px');
  return badTotal;
}

// ---------------------------------------------------------------------------
// 自检夹具：一份故意错位、一份正确
// ---------------------------------------------------------------------------

const FIXTURE_HEAD = `<!doctype html><meta charset="utf-8">
<style>
  body { margin: 0; font: 14px/1.4 "Microsoft YaHei", sans-serif; }
  .row { display: flex; align-items: center; gap: 6px; height: 29px; width: 520px; margin: 40px; }
  #m-outdir { flex: 1; height: 20px; }
  #btn-outdir { width: 64px; height: 20px; }
  #m-outdir-clear { width: 26px; height: 26px; display: none; }
  .row.set #m-outdir-clear { display: inline-flex; }
  .ck-bar button { margin: 8px 40px; }
`;

const FIXTURE_BAD = FIXTURE_HEAD + `
  /* 故意错位：加了叉之后整行内容下沉 2.5px（真稿栽的就是这个） */
  .row.set #m-outdir, .row.set #btn-outdir { position: relative; top: 2.5px; }
</style>
<div class="ck-bar">
  <button data-state="follow">一态</button><button data-state="set">二态</button>
</div>
<div class="row" id="row">
  <label>输出到</label><input id="m-outdir"><button id="m-outdir-clear">x</button><button id="btn-outdir">选目录</button>
</div>
<script>
  var row = document.getElementById('row');
  var clr = document.getElementById('m-outdir-clear');
  document.querySelectorAll('[data-state]').forEach(function (b) {
    b.addEventListener('click', function () {
      row.classList.toggle('set', b.dataset.state === 'set');
      clr.hidden = b.dataset.state !== 'set';
    });
  });
</script>`;

const FIXTURE_GOOD = FIXTURE_HEAD + `
  /* 正确实现：叉的显隐不改变别的东西的位置 */
</style>
<div class="ck-bar">
  <button data-state="follow">一态</button><button data-state="set">二态</button>
</div>
<div class="row" id="row">
  <label>输出到</label><input id="m-outdir"><button id="m-outdir-clear">x</button><button id="btn-outdir">选目录</button>
</div>
<script>
  var row = document.getElementById('row');
  var clr = document.getElementById('m-outdir-clear');
  document.querySelectorAll('[data-state]').forEach(function (b) {
    b.addEventListener('click', function () {
      row.classList.toggle('set', b.dataset.state === 'set');
      clr.hidden = b.dataset.state !== 'set';
    });
  });
</script>`;

const FIXTURE_SPEC = (name) => ({
  name,
  selectors: ['.row', '#m-outdir', '#btn-outdir', '#m-outdir-clear'],
  props: ['top', 'left', 'height'],
  frame: '',
  steps: [
    { name: '一态', body: '[data-state="follow"]' },
    { name: '二态', body: '[data-state="set"]' },
  ],
  diff: 'within',
  tolerance: 0.5,
  settle: 250,
  wait: '.row',
  size: '800x600',
});

function quietCollect(spec) {
  // 自检不打印明细，只拿红项数：临时把 console.log 收起来。
  const saved = console.log;
  console.log = () => {};
  return collect(spec).finally(() => { console.log = saved; });
}

function maxAbsDiff(a, b, selectors, props) {
  const rows = comparePair(a, b, selectors, props, 0);
  return rows.reduce((m, r) => (r.diff === null ? m : Math.max(m, Math.abs(r.diff))), 0);
}

async function selfTest() {
  console.log('=== 自检：坏稿必须红、好稿必须绿 ===');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'e2e-design-fixture-'));
  const good = path.join(dir, 'good.html');
  const bad = path.join(dir, 'bad.html');
  fs.writeFileSync(good, FIXTURE_GOOD, 'utf8');
  fs.writeFileSync(bad, FIXTURE_BAD, 'utf8');
  let ok = true;
  try {
    const badSpec = FIXTURE_SPEC('故意错位');
    badSpec.url = toUrl(bad);
    const badSnaps = await quietCollect(badSpec);
    const pairs = pairList(badSpec.diff, badSnaps);
    const worst = pairs.reduce(
      (m, [a, b]) => Math.max(m, maxAbsDiff(a, b, badSpec.selectors, badSpec.props)), 0);
    const redHit = worst > badSpec.tolerance;
    console.log((redHit ? '  ok   ' : '  FAIL ')
      + '坏稿被抓到：最大位移 ' + worst.toFixed(2) + 'px（容差 ' + badSpec.tolerance + 'px）');
    ok = ok && redHit;

    const goodSpec = FIXTURE_SPEC('正确');
    goodSpec.url = toUrl(good);
    const goodSnaps = await quietCollect(goodSpec);
    const gpairs = pairList(goodSpec.diff, goodSnaps);
    const gworst = gpairs.reduce(
      (m, [a, b]) => Math.max(m, maxAbsDiff(a, b, goodSpec.selectors, goodSpec.props)), 0);
    const greenHit = gworst <= goodSpec.tolerance;
    console.log((greenHit ? '  ok   ' : '  FAIL ')
      + '好稿不误报：最大位移 ' + gworst.toFixed(2) + 'px');
    ok = ok && greenHit;

    // 不可见元素必须被跳过，不能当 0 算出一个假差值。
    const clr = goodSpec.selectors[3];
    const skipped = gpairs.every(([a, b]) => {
      const row = comparePair(a, b, [clr], goodSpec.props, 0)[0];
      return row.diff === null;
    });
    console.log((skipped ? '  ok   ' : '  FAIL ') + '两态里一侧隐藏的清空叉被跳过（不拿 0 算差）');
    ok = ok && skipped;
  } finally {
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) { /* 忽略 */ }
  }
  console.log('\n自检 ' + (ok ? '通过' : '不通过'));
  return ok ? 0 : 1;
}

// ---------------------------------------------------------------------------
// main
// ---------------------------------------------------------------------------

async function main() {
  const argv = process.argv.slice(2);
  if (!argv.length || argv.includes('--help') || argv.includes('-h')) {
    console.log(fs.readFileSync(__filename, 'utf8').split('// ----')[0].split('\n')
      .filter((l) => l.startsWith('//')).map((l) => l.slice(3)).join('\n'));
    return 0;
  }
  const opts = parseArgs(argv);
  if (opts.selfTest) return selfTest();

  if (!opts.url) throw new Error('缺 --url');
  if (!opts.selectors.length) throw new Error('缺 --selectors');
  if (!opts.steps.length) throw new Error('缺 --step（至少一个）');

  // 路径 → file:// URL。中文与 ④ 这种字符都会被百分号编码；不转的话 Chrome 会
  // 把 `designs\④页-…html` 当相对地址，直接落到 chrome-error://chromewebdata/。
  opts.url = toUrl(opts.url);

  const snaps = await collect(opts);
  const title = (opts.name || path.basename(opts.url).replace(/\?.*$/, ''))
    + ' · diff=' + opts.diff;

  if (opts.diff === 'elements') {
    const bad = printElements(title, snaps, opts.selectors, opts.props, opts.tolerance, opts.full);
    if (opts.json) {
      const pairs = [];
      for (let i = 0; i + 1 < opts.selectors.length; i += 2) {
        pairs.push([opts.selectors[i], opts.selectors[i + 1]]);
      }
      const items = snaps.map((s) => ({
        step: s.step,
        frame: s.frame,
        rows: pairs.map(([a, b]) => ({
          pair: [a, b], items: compareElements(s, a, b, opts.props, opts.tolerance),
        })),
      }));
      console.log('\n' + JSON.stringify({ url: opts.url, snaps, elements: items }, null, 2));
    }
    return bad ? 1 : 0;
  }

  const pairs = pairList(opts.diff, snaps);
  if (!pairs.length) {
    console.log('没有可比的快照对：检查 --frame 与 --diff');
    return 1;
  }
  const bad = printReport(title, pairs, opts.selectors, opts.props, opts.tolerance, opts.full);

  if (opts.json) {
    const rows = [];
    for (const [a, b] of pairs) {
      rows.push({
        a: { step: a.step, frame: a.frame },
        b: { step: b.step, frame: b.frame },
        items: comparePair(a, b, opts.selectors, opts.props, opts.tolerance),
      });
    }
    console.log('\n' + JSON.stringify({ url: opts.url, snaps, pairs: rows }, null, 2));
  }
  return bad ? 1 : 0;
}

main().then((code) => process.exit(code === undefined ? 0 : code))
  .catch((e) => { console.error('✗ ' + (e && e.message ? e.message : e)); process.exit(2); });
