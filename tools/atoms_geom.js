#!/usr/bin/env node
// 按 0.5.0 原子表量全站，输出表外取值。
//
// 用法：
//   node tools/atoms_geom.js <页面 URL> [--json=<输出路径>]
//   node tools/atoms_geom.js file:///G:/wish_project/txt2epub/designs/界面版式统一-三稿.html
//
// 表值（2026-11-29 开发者整表过）：
//   字号 11 / 12 / 13.5 / 15 / 26；展示级 29 / 30 / 34 / 36 / 44
//   主按钮 46 / 次级 42 / 文字按钮 20 / 全宽 54
//   圆角 0 / 2 / 50%；勾 16
//   动作条 left 28 / right 28 / bottom 14
//
// 页面要求：一个 .ck-cell[data-draft="a"][data-row="浅"] 里放一个 1040×760 的
// .frame；同结构另有 [data-row="深"] 供深浅互比。没有稿台时也可以直接量
// 单帧页面（自动退化为只量一帧、不做深浅互比）。
//
// 浏览器：默认找系统 Chrome；装在别处就设 CHROME（本机 CentBrowser 的路径见 docs）。
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const args = process.argv.slice(2);
const URL_ = args.find(a => !a.startsWith("--"));
const JSON_OUT = (args.find(a => a.startsWith("--json=")) || "").split("=").slice(1).join("=");
if (!URL_) {
  console.error("用法: node tools/atoms_geom.js <页面 URL> [--json=路径]");
  process.exit(2);
}
const fsPath = URL_.startsWith("file://") ? decodeURIComponent(URL_.replace(/^file:\/\//, "")).replace(/\//g, path.sep).replace(/^[\\/]+/, "") : "";
if (fsPath && !fs.existsSync(fsPath) && !/^https?:/.test(URL_)) {
  console.error("页面不存在：" + fsPath);
  process.exit(2);
}

const CHROME = process.env.CHROME || [
  process.env.PROGRAMFILES && path.join(process.env.PROGRAMFILES, "Google/Chrome/Application/chrome.exe"),
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "D:/software/CentBrowser/Application/chrome.exe",
  "/usr/bin/google-chrome",
].filter(Boolean).find(p => fs.existsSync(p)) || "chrome";

const PORT = 9500 + Math.floor(Math.random() * 300);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const child = spawn(CHROME, ["--headless=new", "--disable-gpu", "--no-sandbox",
  "--no-first-run", "--no-default-browser-check", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--remote-debugging-port=" + PORT,
  "--user-data-dir=" + path.join(os.tmpdir(), "huoban-atoms-geom"),
  "--window-size=1920,1400", "about:blank"], { stdio: "ignore" });

const VIEWS = ["drop", "busy", "result", "review", "meta", "done", "error", "about", "prefs"];

// 每一屏参与「深浅互比」的关键元素（同一选择器在两帧里一一对应）。
const KEY = {
  drop: [".drop-title", ".pagetop", ".chrome", ".marks"],
  busy: [".prayer-title", ".prayer-line", ".busy-cancel"],
  result: [".pagetop", ".r-title", ".r-figs", ".actions", "#btn-discard", "#btn-review", "#btn-epub"],
  review: [".pagetop", "#b-dir", ".sk-head", ".sk-bar", "#b-list", ".actions", "#btn-accept"],
  meta: [".pagetop", ".cover-frame", ".title-input", ".pair", "#m-azw3-row", ".outdir-row", ".more", ".actions", "#btn-build"],
  done: [".pagetop", ".done-title", ".done-kv", ".actions", "#btn-again", "#btn-done-read", "#btn-done-open"],
  error: [".pagetop", ".err-title", ".err-body", ".err-more", ".actions", "#btn-back"],
  about: [".ab-mark", ".ab-ver", ".ab-footerButton", ".ab-footer"],
  prefs: [".pf-title", ".pf-fmt", ".pf-chk", ".pf-pick", ".pf-del", ".pf-back"],
};

const FONT_STEPS = [11, 12, 13.5, 15, 26];
const DISPLAY = [29, 30, 34, 36, 44];
const ACTION_RIGHT = 1012, ACTION_BOTTOM = 746;

const measureExpr = (KEYLIST) => `(function(){
  var frame = document.querySelector('.ck-cell[data-draft="a"][data-row="浅"] .frame');
  if (!frame) { frame = document.querySelector('.frame'); }
  if (!frame) { return JSON.stringify({error:"找不到 .frame"}); }
  var fr = frame.getBoundingClientRect();
  var vis = function(e){ return !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length); };
  function rect(e){ var r=e.getBoundingClientRect(); return {l:+(r.left-fr.left).toFixed(2), t:+(r.top-fr.top).toFixed(2),
    r:+(r.right-fr.left).toFixed(2), b:+(r.bottom-fr.top).toFixed(2), w:+r.width.toFixed(2), h:+r.height.toFixed(2)}; }
  var out = {fonts:[], radii:[], buttons:[], ticks:[], actions:{}, errors:[]};

  // 1. 字号：所有可见、直接带文字的节点
  Array.prototype.forEach.call(frame.querySelectorAll("*"), function(e){
    if (!vis(e)) return;
    if (e.closest(".bg-stage, .busy-stage, .ctx-menu")) return;
    var direct = "";
    Array.prototype.forEach.call(e.childNodes, function(n){ if (n.nodeType === 3) direct += n.nodeValue; });
    direct = direct.trim();
    if (!direct) return;
    var cs = getComputedStyle(e);
    var m = cs.fontSize.match(/^([0-9.]+)px$/);
    if (!m) return;
    out.fonts.push({sel:(e.id?"#"+e.id:e.tagName.toLowerCase()+"."+(e.className||"").toString().split(" ")[0]),
      size:+m[1], text:direct.slice(0,14), anime:e.closest(".bg-blk")?"bg":""});
  });

  // 2. 圆角：所有可见、有边或底的块
  Array.prototype.forEach.call(frame.querySelectorAll("*"), function(e){
    if (!vis(e)) return;
    if (e.closest(".bg-stage, .busy-stage")) return;
    var cs = getComputedStyle(e);
    out.radii.push({sel:(e.id?"#"+e.id:e.tagName.toLowerCase()+"."+(e.className||"").toString().split(" ")[0]),
      radius:cs.borderTopLeftRadius, w:+e.getBoundingClientRect().width.toFixed(1),
      h:+e.getBoundingClientRect().height.toFixed(1)});
  });

  // 3. 动作条
  [["result","#view-result"],["review","#view-review"],["meta","#view-meta"],["done","#view-done"],["error","#view-error"]].forEach(function(p){
    var v = frame.querySelector(p[1]);
    if (!v || !vis(v)) return;
    var bar = v.querySelector(".actions");
    if (!bar) { out.errors.push(p[0]+" 没有 .actions"); return; }
    var br = rect(bar), btns = [];
    Array.prototype.forEach.call(bar.querySelectorAll("button"), function(b){
      if (!vis(b)) return;
      btns.push({id:b.id||b.className, r:rect(b).r, b:rect(b).b, w:rect(b).w, h:rect(b).h});
    });
    out.actions[p[0]] = {bar:br, buttons:btns};
  });

  // 4. 按钮与勾
  Array.prototype.forEach.call(frame.querySelectorAll(".actions button, .cover-actions button, .outdir-row .quiet, .pf-del, .pf-fmt, .busy-cancel, .tick16"), function(e){
    if (!vis(e)) return;
    out.buttons.push({sel:(e.id?"#"+e.id:"."+(e.className||"").toString().split(" ")[0]), r:rect(e)});
  });

  // 5. 关键元素（深浅互比用）
  out.keys = [];
  ${JSON.stringify(KEYLIST)}.forEach(function(sel){
    var e = frame.querySelector(sel);
    out.keys.push(e && vis(e) ? rect(e) : null);
  });
  return JSON.stringify(out);
})()`;

const KEY_JS = JSON.stringify(KEY);

(async () => {
  let list = null;
  for (let i = 0; i < 80; i++) {
    try { const r = await fetch("http://127.0.0.1:" + PORT + "/json/list"); list = await r.json(); if (list && list.length) break; } catch (e) {}
    await sleep(250);
  }
  if (!list) throw new Error("chrome 没起来");
  const page = list.find(t => t.type === "page");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0; const pending = new Map();
  ws.onmessage = ev => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } };
  const send = (method, params) => new Promise(res => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params: params || {} })); });

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1400, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: URL_ + (URL_.includes("?") ? "&" : "?") + "t=" + Date.now() });
  await sleep(1000);
  // 量测时把稿台缩放到 1:1，否则 getBoundingClientRect 会带上 0.52 的缩放
  await send("Runtime.evaluate", { expression: `document.documentElement.style.setProperty("--k","1");` });
  await sleep(250);

  const hasBoard = await send("Runtime.evaluate", { expression: `!!document.querySelector('.ck-cell[data-draft="a"]')`, returnByValue: true });
  const board = !!(hasBoard && hasBoard.result && hasBoard.result.value);

  const fmt = v => (Math.round(v * 100) / 100).toFixed(2);
  const issues = [];
  const report = { url: URL_, board, views: {}, outOfTable: [] };

  for (const view of VIEWS) {
    await send("Runtime.evaluate", { expression: `document.querySelectorAll(".frame").forEach(function(f){f.setAttribute("data-view","${view}")});` });
    await sleep(180);
    const r = await send("Runtime.evaluate", { expression: measureExpr(KEY[view]), returnByValue: true });
    if (!r || !r.result || typeof r.result.value !== "string") {
      issues.push(view + "：求值失败（页面没打开？）");
      continue;
    }
    const o = JSON.parse(r.result.value);
    if (o.error) { issues.push(view + "：" + o.error); continue; }
    report.views[view] = o;

    // 字号
    o.fonts.forEach(f => {
      if (!(FONT_STEPS.includes(f.size) || DISPLAY.includes(f.size))) {
        report.outOfTable.push({view, kind: "字号", sel: f.sel, value: f.size, text: f.text});
      }
    });
    // 圆角
    o.radii.forEach(r0 => {
      if (!["0px", "2px", "50%"].includes(r0.radius)) {
        report.outOfTable.push({view, kind: "圆角", sel: r0.sel, value: r0.radius});
      }
    });
    // 动作条
    ["result", "review", "meta", "done", "error"].forEach(k => {
      if (!o.actions[k]) return;
      const b = o.actions[k].bar;
      if (Math.abs(b.r - ACTION_RIGHT) > 0.5) report.outOfTable.push({view: k, kind: "动作条右缘", value: b.r, want: ACTION_RIGHT});
      if (Math.abs(b.b - ACTION_BOTTOM) > 0.5) report.outOfTable.push({view: k, kind: "动作条底", value: b.b, want: ACTION_BOTTOM});
    });
  }

  // 深浅互比（同一 draft、同一屏，逐选择器比）
  const DARK = `(function(){
    var l = document.querySelector('.ck-cell[data-draft="a"][data-row="浅"] .frame');
    var d = document.querySelector('.ck-cell[data-draft="a"][data-row="深"] .frame');
    if (!l || !d) return JSON.stringify({skip:true});
    return JSON.stringify({skip:false});
  })()`;
  const dk = await send("Runtime.evaluate", { expression: DARK, returnByValue: true });
  const dark = JSON.parse(dk.result.value);
  report.darkDiffs = [];
  if (!dark.skip) {
    for (const view of VIEWS) {
      await send("Runtime.evaluate", { expression: `document.querySelectorAll(".frame").forEach(function(f){f.setAttribute("data-view","${view}")});` });
      await sleep(120);
      const expr = `(function(){
        var out = [];
        var a = document.querySelector('.ck-cell[data-draft="a"][data-row="浅"] .frame');
        var b = document.querySelector('.ck-cell[data-draft="a"][data-row="深"] .frame');
        function R(f, sel){ var e=f.querySelector(sel); if(!e) return null;
          return {l:e.offsetLeft, t:e.offsetTop, w:e.offsetWidth, h:e.offsetHeight}; }
        (${KEY_JS})[${JSON.stringify(view)}].forEach(function(sel){
          var x=R(a,sel), y=R(b,sel);
          if (!x || !y) return;
          out.push({sel:sel, dl:+(x.l-y.l).toFixed(2), dt:+(x.t-y.t).toFixed(2), dw:+(x.w-y.w).toFixed(2), dh:+(x.h-y.h).toFixed(2)});
        });
        return JSON.stringify(out);
      })()`;
      const rr = await send("Runtime.evaluate", { expression: expr, returnByValue: true });
      const arr = JSON.parse(rr.result.value);
      arr.forEach(x => {
        if (Math.max(Math.abs(x.dl), Math.abs(x.dt), Math.abs(x.dw), Math.abs(x.dh)) > 0.5) {
          report.darkDiffs.push({view, ...x});
        }
      });
    }
  }

  console.log("页面：" + (board ? "稿台（三稿 × 深浅）" : "单帧"));
  if (issues.length) {
    console.log("\n量测本身的问题：" + issues.length + " 条");
    issues.forEach(x => console.log("  ✗ " + x));
  }
  console.log("\n一、表外取值：" + report.outOfTable.length + " 条");
  if (report.outOfTable.length) {
    report.outOfTable.slice(0, 40).forEach(x => console.log("  ✗ [" + x.view + "] " + x.kind + " = " + x.value + (x.want !== undefined ? "（表值 " + x.want + "）" : "") + "  " + (x.sel || "") + " " + (x.text || "")));
    if (report.outOfTable.length > 40) console.log("  … 共 " + report.outOfTable.length + " 条，见 --json");
  } else {
    console.log("  ✓ 没有表外取值");
  }

  console.log("\n二、深浅互比（同一稿、同一屏，逐元素 l/t/w/h 差 >0.5 才报）：" + report.darkDiffs.length + " 条");
  report.darkDiffs.slice(0, 20).forEach(x => console.log("  ✗ [" + x.view + "] " + x.sel + "  dl=" + x.dl + " dt=" + x.dt + " dw=" + x.dw + " dh=" + x.dh));

  console.log("\n三、关键尺寸");
  const R = report.views.result && report.views.result.actions.result;
  if (R) console.log("  ② 动作条 right=" + fmt(R.bar.r) + " bottom=" + fmt(R.bar.b));
  const MR = report.views.meta && report.views.meta.actions.meta;
  if (MR) console.log("  ④ 动作条 right=" + fmt(MR.bar.r) + " bottom=" + fmt(MR.bar.b));
  const DR = report.views.done && report.views.done.actions.done;
  if (DR) console.log("  ⑤ 动作条 right=" + fmt(DR.bar.r) + " bottom=" + fmt(DR.bar.b));
  const widths = {};
  ["a", "b", "c"].forEach(k => { widths[k] = null; });
  // 三稿并排按钮宽（只在稿台上量）
  if (board) {
    for (const k of ["a", "b", "c"]) {
      await send("Runtime.evaluate", { expression: `document.querySelectorAll(".frame").forEach(function(f){f.setAttribute("data-view","result")});` });
      const w = await send("Runtime.evaluate", { expression: `(function(){
        var c=document.querySelector('.ck-cell[data-draft="${k}"][data-row="浅"] .frame');
        function W(sel){var e=c.querySelector(sel); if(!e) return null; var r=e.getBoundingClientRect(); return +r.width.toFixed(2);}
        return JSON.stringify({review:W('#btn-review'), epub:W('#btn-epub')});
      })()`, returnByValue: true });
      const o = JSON.parse(w.result.value);
      console.log("  稿 " + k + " 复核=" + o.review + " 装帧=" + o.epub + " 差=" + (o.review === null || o.epub === null ? "—" : (o.review - o.epub).toFixed(2)));
    }
  }

  console.log("\n四、结论：" + (report.outOfTable.length === 0 && report.darkDiffs.length === 0 ? "✓ 表外 0 条，深浅几何一致" : "✗ 见上"));

  if (JSON_OUT) fs.writeFileSync(JSON_OUT, JSON.stringify(report, null, 2), "utf8");
  ws.close(); child.kill();
  process.exit(report.outOfTable.length === 0 && report.darkDiffs.length === 0 ? 0 : 1);
})().catch(e => { console.error(e); child.kill(); process.exit(1); });

