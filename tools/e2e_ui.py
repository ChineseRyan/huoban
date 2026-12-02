"""端到端界面验收：真 Chrome + 真 js_api（HTTP 桥）驱动 gui/ui.html。

用法：
    python tools/e2e_ui.py --sample /path/to/sample.txt --chrome /path/to/chrome
    python tools/e2e_ui.py --only tick
    # 也可用环境变量：HUOBAN_E2E_SAMPLE、CHROME

为什么不用静态断言：本批要验的是「偏好页改完 → ④ 页立刻跟」「④ 页留空 → 听偏好」
这类跨模块联动。静态 grep 只能证明代码里写了某个调用，证明不了点一下真的变。

怎么做的：
  1. 起一个本地 HTTP 桥，把 `gui.api.Api` 的 js_api 方法暴露成 `POST /api`；
  2. 把 `gui/ui.html` 原文读进内存（**不改盘上文件**），注入 pywebview 桩与场景脚本；
  3. headless Chrome 打开 `http://127.0.0.1:<port>/ui.html`，场景脚本自己驱动界面
     （`window.__onDropPath` 拖书、点按钮），跑完 POST /result；
  4. Python 侧判定并打印报表。

隔离：`HUOBAN_PREFS_PATH` / `HUOBAN_WORK_ROOT` 都指向本次临时目录；
输入样本是复制到临时目录的副本，真实样本目录一个字节都不碰。

只读约定：本脚本不改 `huoban/`、`gui/` 下任何文件；产物一律落临时目录。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

LONG_PATH = (
    r"D:\我的文档\书稿备份\2026年长篇合集\网文精校\第一批\已通过三审的稿子"
    r"\最终定稿版\上传用\按书名分好\活板成品输出目录"
)


# ---------------------------------------------------------------------------
# 浏览器
# ---------------------------------------------------------------------------


def find_chrome(explicit: str | os.PathLike | None = None) -> str:
    """浏览器只认显式参数或 CHROME，不再夹带某台开发机的安装路径。"""
    raw = explicit or os.environ.get("CHROME")
    if not raw:
        raise SystemExit("找不到浏览器：请用 --chrome 指定，或设置 CHROME 环境变量")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise SystemExit(f"浏览器文件不存在：{path}（请用 --chrome 或 CHROME 指定）")
    return str(path)


def find_sample(explicit: str | os.PathLike | None = None) -> Path:
    """样本只认显式参数或 HUOBAN_E2E_SAMPLE，避免公开脚本泄露真实书名。"""
    raw = explicit or os.environ.get("HUOBAN_E2E_SAMPLE")
    if not raw:
        raise SystemExit(
            "找不到样本：请用 --sample 指定，或设置 HUOBAN_E2E_SAMPLE 环境变量",
        )
    path = Path(raw).expanduser()
    if not path.is_file():
        raise SystemExit(f"样本文件不存在：{path}（请用 --sample 或 HUOBAN_E2E_SAMPLE 指定）")
    return path


# ---------------------------------------------------------------------------
# HTTP 桥：把 js_api 暴露成 HTTP
# ---------------------------------------------------------------------------


class Bridge:
    """一次场景运行的全部状态。"""

    def __init__(self) -> None:
        self.ui_html = ""
        self.scenario = ""
        self.env: dict = {}
        self.api = None
        self.result = None
        self.event = threading.Event()
        self.calls: list[str] = []
        # 记「带参数的调用」，供场景判「界面到底送了什么」。
        # 只记这几个：build_epub 的 meta 是字体勾那条用例的核心证据，
        # prefs_save 用来确认偏好确实被改过。别的调用参数太大（封面 base64），不记。
        self.records: list[dict] = []
        # 时间控制：场景可以把 job_poll 压住，让「处理中」那一屏多停一会儿，
        # 以便采到字模。**只影响轮询节奏，不伪造任何数据**：放行后仍走真 pipeline。
        self.hold_polls = False
        # 最近一次带 glyphs 的 job_poll 载荷（界面真的收到的那一份）。
        self.glyph_payload: dict | None = None
        self.lock = threading.Lock()

    def page(self) -> str:
        inject = _stub_script(self.env) + self.scenario
        # 只在内存里插桩，盘上的 ui.html 不动。
        return self.ui_html.replace("</body>", inject + "\n</body>", 1)

    def call_api(self, method: str, args: list) -> dict:
        if not isinstance(method, str) or not method.isidentifier() or method.startswith("_"):
            return {"__error__": f"拒绝调用：{method!r}"}
        fn = getattr(self.api, method, None)
        if not callable(fn):
            return {"__error__": f"没有这个方法：{method}"}
        with self.lock:
            self.calls.append(method)
            if method in ("build_epub", "prefs_save", "import_file"):
                self.records.append({"method": method, "args": args})
        if method == "job_poll" and self.hold_polls:
            # 压住轮询：界面停在处理中那一屏，字模才有时间长出来。
            return {"done": False, "error": "", "error_detail": "",
                    "error_title": "", "payload": None, "can_continue": False}
        try:
            out = fn(*args)
        except Exception:  # noqa: BLE001 —— 桥要把异常送回页面，不能打断服务
            return {"__error__": traceback.format_exc(limit=3)}
        if method == "job_poll" and isinstance(out, dict):
            payload = out.get("payload")
            if isinstance(payload, dict) and payload.get("glyphs"):
                self.glyph_payload = payload
        if out is None:
            return {}
        return out


class Handler(BaseHTTPRequestHandler):
    bridge: Bridge = None  # 由 run_scenario 注入

    def log_message(self, fmt, *args):  # noqa: D401 —— 静音，不污染报表
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802 —— BaseHTTPRequestHandler 的约定
        if self.path in ("/", "/ui.html"):
            self._send(200, self.bridge.page().encode("utf-8"), "text/html; charset=utf-8")
            return
        # 内嵌 `@font-face` 字体（ui.html 相对 `../fonts/...`）：同源发字体文件，
        # 让测试浏览器也加载包内字体，不依赖本机系统字体。不改盘上任何文件。
        if self.path.startswith("/fonts/"):
            name = self.path[len("/fonts/"):].split("?", 1)[0].lstrip("/").replace("\\", "/")
            fonts_root = (ROOT / "fonts").resolve()
            target = (fonts_root / name).resolve()
            if target.is_file() and (target == fonts_root or fonts_root in target.parents):
                self._send(200, target.read_bytes(), "font/otf")
                return
        self._json(404, {"__error__": "not found"})

    def do_POST(self):  # noqa: N802
        try:
            n = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(n) if n else b""
            if self.path == "/api":
                req = json.loads(raw.decode("utf-8") or "{}")
                self._json(200, self.bridge.call_api(req.get("method"), req.get("args") or []))
                return
            if self.path == "/result":
                self.bridge.result = json.loads(raw.decode("utf-8"))
                self.bridge.event.set()
                self._json(200, {"ok": True})
                return
            if self.path == "/control":
                req = json.loads(raw.decode("utf-8") or "{}")
                if "hold" in req:
                    self.bridge.hold_polls = bool(req["hold"])
                self._json(200, {"ok": True, "hold": self.bridge.hold_polls})
                return
            self._json(404, {"__error__": "not found"})
        except Exception:  # noqa: BLE001
            self._json(500, {"__error__": traceback.format_exc(limit=3)})


# ---------------------------------------------------------------------------
# 桩与场景的共同前缀
# ---------------------------------------------------------------------------


def _stub_script(env: dict) -> str:
    payload = json.dumps(env, ensure_ascii=False)
    return f"""
<script>
(function(){{
  window.__E2E = {payload};
  window.__calls = {{}};
  // 数一次调用：场景据此判断「后端应答到了没有」。
  function count(k){{ window.__calls[k] = (window.__calls[k] || 0) + 1; }}
  function call(method, args){{
    count(method);
    return fetch('/api', {{
      method: 'POST',
      headers: {{'content-type': 'application/json'}},
      body: JSON.stringify({{method: method, args: args || []}})
    }}).then(function(r){{ return r.json(); }}).then(function(j){{
      if (j && j.__error__) {{ throw new Error(j.__error__); }}
      return j;
    }});
  }}
  // 弹原生对话框的方法由场景决定返回值：真程序里它们会卡住，这里必须桩掉。
  var fixed = {{
    pick_file: function(){{ return Promise.resolve(window.__pickFile ? {{path: window.__pickFile}} : {{path: ''}}); }},
    pick_dir: function(){{ return Promise.resolve(window.__pickDir ? {{path: window.__pickDir}} : {{path: ''}}); }},
    reveal_in_explorer: function(){{ return Promise.resolve({{ok: true}}); }},
    open_file: function(){{ return Promise.resolve({{ok: true}}); }},
    open_url: function(){{ return Promise.resolve({{ok: true}}); }}
  }};
  var impl = new Proxy(fixed, {{
    get: function(t, k){{
      if (k in t) {{ return t[k]; }}
      return function(){{ return call(String(k), Array.prototype.slice.call(arguments)); }};
    }}
  }});
  window.pywebview = {{ api: impl }};
  // 真程序里这个事件由 pywebview 注入后触发；界面靠它初始化。
  window.addEventListener('load', function(){{
    setTimeout(function(){{ window.dispatchEvent(new Event('pywebviewready')); }}, 0);
  }});
}})();
</script>
"""


_COMMON = r"""
<script>
(function(){
  var E = window.__E2E;
  function sleep(ms){ return new Promise(function(r){ setTimeout(r, ms); }); }
  function view(){ return document.body.getAttribute('data-view'); }
  function $(id){ return document.getElementById(id); }
  function api(m, args){
    return fetch('/api', {method:'POST', headers:{'content-type':'application/json'},
      body: JSON.stringify({method:m, args:args || []})}).then(function(r){ return r.json(); });
  }
  async function until(fn, ms, label){
    var t0 = Date.now();
    while (Date.now() - t0 < ms){
      var v = null;
      try { v = fn(); } catch (e) {}
      if (v) { return v; }
      await sleep(80);
    }
    throw new Error('超时：' + label + '（当前视图 ' + view() + '）');
  }
  async function importBook(path){
    window.__onDropPath(path);
    await until(function(){ return view() === 'result'; }, 180000, '导入完成进结果页');
    await sleep(250);
  }
  async function gotoMeta(){
    if (view() === 'result'){
      var b = $('btn-review');
      if (b && !b.disabled){ b.click(); }
      await until(function(){ return view() === 'review'; }, 20000, '复核页');
      await sleep(500);
    }
    if (view() !== 'meta'){
      var acc = $('btn-accept');
      if (acc){ acc.click(); }
    }
    await until(function(){ return view() === 'meta'; }, 60000, '④ 元数据页');
    // renderMeta 里的 azw3 勾是异步取 app_info 才算出来的，等它落地。
    await until(function(){ return (window.__calls.app_info || 0) >= 1; }, 20000, 'app_info 回来');
    await sleep(350);
  }
  function tickState(){
    var box = $('m-azw3'), row = $('m-azw3-row');
    var r = box.getBoundingClientRect();
    var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    var hit = (cx > 0 && cy > 0) ? document.elementFromPoint(cx, cy) : null;
    return {
      checked: box.checked,
      locked: !!(row && row.classList.contains('is-fixed')),
      ariaDisabled: box.getAttribute('aria-disabled'),
      inputCursor: getComputedStyle(box).cursor,
      rowCursor: row ? getComputedStyle(row).cursor : null,
      inputPointerEvents: getComputedStyle(box).pointerEvents,
      inputDisabled: box.disabled,
      hitTag: hit ? hit.tagName : null,
      hitId: hit ? (hit.id || '') : '',
      visible: r.width > 0 && r.height > 0
    };
  }
  async function clickInput(){
    $('m-azw3').click();
    await sleep(150);
    return tickState();
  }
  async function clickLabel(){
    $('m-azw3-row').click();
    await sleep(150);
    return tickState();
  }
  // 墨迹中线：canvas 度量字形（ascent/descent）+ 行盒内基线位置。
  //
  // 两种口径都算，是为了能对着比：
  //   new —— 行高取真实值（line-height 为 normal 时用 fontBoundingBox 的上下界，
  //           这正是浏览器算 normal 行高的依据），文本取节点真实的 textContent；
  //   legacy —— 复刻 backups/fonts-outdir-20261128/measure_chev.js 的算法：
  //           行高按 fs*1.2、文本另给一句固定文案。旧报告的数字就是这套算出来的。
  function inkMid(node, opts){
    opts = opts || {};
    var st = getComputedStyle(node);
    var text = opts.text || node.textContent || '';
    var fs = parseFloat(st.fontSize);
    var cv = document.createElement('canvas').getContext('2d');
    cv.font = (st.fontStyle || 'normal') + ' ' + (st.fontWeight || '400') + ' '
      + fs + 'px ' + st.fontFamily;
    var m = cv.measureText(text);
    var asc = m.actualBoundingBoxAscent, desc = m.actualBoundingBoxDescent;
    var fbA = m.fontBoundingBoxAscent, fbD = m.fontBoundingBoxDescent;
    var lh;
    if (opts.legacy){
      lh = parseFloat(st.lineHeight) || fs * 1.2;
    } else {
      lh = (st.lineHeight === 'normal') ? (fbA + fbD) : parseFloat(st.lineHeight);
      if (!isFinite(lh) || lh <= 0) { lh = fs * 1.2; }
    }
    var baseline = (lh - (asc + desc)) / 2 + asc;   // 行盒内基线
    var mid = baseline - (asc - desc) / 2;          // 墨迹中线（相对行盒顶）
    var box = node.getBoundingClientRect();
    var bt = parseFloat(st.borderTopWidth) || 0;
    var pt = parseFloat(st.paddingTop) || 0;
    return {
      text: text, fs: fs, lh: lh, asc: asc, desc: desc,
      mid: box.top + bt + pt + mid,
      boxTop: box.top, boxH: box.height,
      boxMid: box.top + box.height / 2
    };
  }
  async function post(res){
    await fetch('/result', {method:'POST', body: JSON.stringify(res)});
  }
"""


# ---------------------------------------------------------------------------
# 场景一：④ 页那个勾跟偏好（含偏好页三档可达性）
# ---------------------------------------------------------------------------


SCENARIO_TICK = _COMMON + r"""
  async function reach(){
    await api('prefs_save', [{format: 'epub'}]);
    if (view() !== 'prefs'){
      $('btn-prefs').click();
      await until(function(){ return view() === 'prefs'; }, 10000, '偏好页');
    }
    await sleep(600);
    function snap(tag){
      return {
        tag: tag,
        epubOn: $('pf-fmt-epub').classList.contains('on'),
        azw3On: $('pf-fmt-azw3').classList.contains('on')
      };
    }
    async function saved(){
      var r = await api('prefs_load');
      return (r && r.prefs) ? r.prefs.format : null;
    }
    async function click(id, tag){
      $(id).click();
      await sleep(500);
      var s = snap(tag);
      s.saved = await saved();
      return s;
    }
    // 裁定口径（2026-11-28 开发者定）：
    //   · 只剩一块亮着时，点它自己 → **不动**（既不灭，也不跳到另一块）；
    //   · 两块都亮时，点任一块 → 能切走（灭掉它，留另一块）；
    //   · 换档要两步：先点亮另一块，再点灭原来那块。
    var steps = [snap('起始：只有 EPUB 亮')];
    steps[0].saved = await saved();
    steps.push(await click('pf-fmt-epub', '只剩 EPUB 亮时点它自己（应不动）'));
    steps.push(await click('pf-fmt-azw3', '点亮 AZW3（两块都亮）'));
    steps.push(await click('pf-fmt-epub',
      '两块都亮时点 EPUB（应灭掉它，只剩 AZW3）'));
    steps.push(await click('pf-fmt-azw3', '只剩 AZW3 亮时点它自己（应不动）'));
    steps.push(await click('pf-fmt-epub', '点亮 EPUB（两块都亮）'));
    steps.push(await click('pf-fmt-azw3',
      '两块都亮时点 AZW3（应灭掉它，只剩 EPUB）'));
    return steps;
  }

  async function pages(){
    var out = [];
    var cases = [
      {fmt: 'epub', checked: false, locked: false},
      {fmt: 'epub+azw3', checked: true, locked: false},
      {fmt: 'azw3', checked: true, locked: true}
    ];
    for (var i = 0; i < cases.length; i++){
      var c = cases[i];
      await api('prefs_save', [{format: c.fmt}]);
      await importBook(E.sample);
      await gotoMeta();
      var before = tickState();
      var afterBox = await clickInput();
      // 再点一次方块：可取消档应翻回原值，锁定档应纹丝不动。
      var afterBox2 = await clickInput();
      var afterLabel = await clickLabel();
      out.push({case: c, before: before, afterBox: afterBox,
                afterBox2: afterBox2, afterLabel: afterLabel});
    }
    return out;
  }

  (async function(){
    try {
      var reachSteps = await reach();
      var pageCases = await pages();
      await post({__ok: true, reach: reachSteps, pages: pageCases});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""


# ---------------------------------------------------------------------------
# 场景二：④ 页「输出到」留空听偏好 / 手动填就以填的为准
# ---------------------------------------------------------------------------


SCENARIO_OUTDIR = _COMMON + r"""
  async function buildAndWait(label){
    $('btn-build').click();
    // 覆盖确认弹窗不算「打包成功」：本场景两趟落点不同，不该触发；真触发了
    // 就让超时把它暴露出来（比默默判过强）。
    await until(function(){ return view() === 'done' || view() === 'error'; },
                420000, label);
    return {view: view(), errorBody: (function(){
      var b = $('err-body');
      return (view() === 'error' && b) ? b.textContent.slice(0, 400) : '';
    })()};
  }

  (async function(){
    try {
      // 第一趟：偏好配了目录，④ 页一个字不填。
      await api('prefs_save', [{format: 'epub', outdir: E.prefdir}]);
      await importBook(E.sample);
      await gotoMeta();
      var firstEmpty = $('m-outdir').value;
      var firstNote = ($('more-note') && $('more-note').textContent) || '';
      var firstRun = await buildAndWait('第一次打包（偏好目录）');
      var firstDone = {
        title: $('d-title') ? $('d-title').textContent : '',
        azw3RowHidden: $('d-azw3-row') ? $('d-azw3-row').hidden : null,
        azw3Text: $('d-azw3') ? $('d-azw3').textContent : ''
      };

      // 第二趟：④ 页手动填另一个目录，偏好仍指第一趟那个。
      await api('prefs_save', [{format: 'epub', outdir: E.prefdir}]);
      await importBook(E.sample);
      await gotoMeta();
      $('m-outdir').value = E.bookdir;
      $('m-outdir').dispatchEvent(new Event('input', {bubbles: true}));
      var secondValue = $('m-outdir').value;
      var secondRun = await buildAndWait('第二次打包（单本目录）');
      var secondDone = {
        title: $('d-title') ? $('d-title').textContent : ''
      };

      await post({
        __ok: true,
        first: {outdirField: firstEmpty, moreNote: firstNote,
                run: firstRun, done: firstDone},
        second: {outdirField: secondValue, run: secondRun, done: secondDone}
      });
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""


# ---------------------------------------------------------------------------
# 场景三：偏好页「输出到」箭头垂直居中（深浅两版）
# ---------------------------------------------------------------------------


SCENARIO_CHEV = _COMMON + r"""
  // 四种组合都量：文案有/无长路径 × 箭头 top 用 CSS 的 -2px / 临时改 0。
  // 「临时改 0」只在内存里改内联样式，不写盘、不改产品文件，用来复现改前基线。
  async function measureAll(){
    var v = $('pf-outdir-v');
    var chev = document.querySelector('#pf-outdir .chev');
    var pick = document.querySelector('#pf-outdir');
    var out = {pickAlign: getComputedStyle(pick).alignItems,
               pickDisplay: getComputedStyle(pick).display,
               pathShown: v.textContent, states: {}};
    function one(mode){
      var t = inkMid(v);
      var c = inkMid(chev);
      var tl = inkMid(v, {legacy: true, text: t.text});
      var cl = inkMid(chev, {legacy: true, text: '\u2039'});
      return {
        text: t, chev: c,
        inkDiff: c.mid - t.mid,
        boxDiff: c.boxMid - t.boxMid,
        legacyInkDiff: cl.mid - tl.mid,
        legacyTextLh: tl.lh, legacyChevLh: cl.lh
      };
    }
    chev.style.top = '';            // 用 CSS 里那一条（当前是 -2px）
    await sleep(120);
    out.states.css = one();
    chev.style.top = '0px';         // 复现没有那一条时的位置
    await sleep(120);
    out.states.zero = one();
    chev.style.top = '';            // 还给 CSS，别把页面留在改过的状态
    await sleep(120);
    return out;
  }

  (async function(){
    try {
      var out = {empty: null, long: null};
      // 一、偏好没配目录：显示「与书稿放在一起」（15px、serif）。
      await api('prefs_save', [{format: 'epub', outdir: ''}]);
      if (view() !== 'prefs'){ $('btn-prefs').click(); }
      await until(function(){ return view() === 'prefs'; }, 10000, '偏好页');
      await sleep(900);
      out.empty = await measureAll();
      out.empty.expectedText = $('pf-outdir-v').textContent;
      // 二、偏好配了长路径：显示省略版（12.5px、sans）。
      await api('prefs_save', [{format: 'epub', outdir: E.longpath}]);
      $('pf-back').click();
      await until(function(){ return view() === 'drop'; }, 8000, '退出偏好页');
      $('btn-prefs').click();
      await until(function(){ return view() === 'prefs'; }, 10000, '重新进偏好页');
      await sleep(900);
      for (var i = 0; i < 2; i++){
        var theme = i === 0 ? 'light' : 'dark';
        document.documentElement.setAttribute('data-dark', theme === 'dark' ? '1' : '0');
        await sleep(260);
        if (theme === 'light'){ out.long = await measureAll(); }
        else { out.long_dark = await measureAll(); }
      }
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""


SCENARIOS = {
    "tick": SCENARIO_TICK,
    "outdir": SCENARIO_OUTDIR,
    "chev": SCENARIO_CHEV,
    "prefclear": None,     # 见下方定义
    "metaoutdir": None,
    "buttons": None,
}


# ---------------------------------------------------------------------------
# 场景四：偏好页「输出到」红叉（#W29 落地）
# ---------------------------------------------------------------------------


SCENARIO_PREFCLEAR = _COMMON + r"""
  function prefSnap(){
    var v = $('pf-outdir-v');
    var chev = document.querySelector('#pf-outdir .chev');
    var clr = $('pf-outdir-clear');
    var cr = clr ? clr.getBoundingClientRect() : null;
    return {
      text: v ? v.textContent : '',
      textClass: v ? v.className : '',
      chevText: chev ? chev.textContent : '',
      chevVisible: !!(chev && chev.getBoundingClientRect().width > 0),
      chevTop: chev ? +chev.getBoundingClientRect().top.toFixed(2) : null,
      clearHidden: clr ? clr.hidden : null,
      clearVisible: !!(cr && cr.width > 0),
      clearW: cr ? +cr.width.toFixed(2) : null,
      clearH: cr ? +cr.height.toFixed(2) : null,
      clearColor: clr ? getComputedStyle(clr).color : '',
      clearTop: cr && cr.width > 0 ? +cr.top.toFixed(2) : null
    };
  }
  function probeSeal(){
    var cs = getComputedStyle(document.documentElement);
    var clr = $('pf-outdir-clear');
    return {
      dark: document.documentElement.getAttribute('data-dark'),
      rootSeal: (cs.getPropertyValue('--seal') || '').trim(),
      clearColor: clr ? getComputedStyle(clr).color : null
    };
  }
  async function prefState(){
    var r = await api('prefs_load');
    return r && r.prefs ? r.prefs : null;
  }
  (async function(){
    try {
      var out = {};
      await api('prefs_save', [{format: 'epub', outdir: E.prefdir}]);
      window.__pickDir = E.bookdir;
      $('btn-prefs').click();
      await until(function(){ return view() === 'prefs'; }, 10000, '偏好页');
      await sleep(800);
      out.withDir = prefSnap();
      out.withDirPrefs = await prefState();
      // 印色深浅两档都量：CSS 只认 html[data-dark]，直接改属性即可让 getComputedStyle 重算。
      // 注意 `button` 上有 `transition: color 100ms` —— 改完属性要等过渡落定再读，否则读到的是旧色。
      var before = document.documentElement.getAttribute('data-dark');
      document.documentElement.setAttribute('data-dark', '0');
      await sleep(250);
      out.probeLight = probeSeal();
      document.documentElement.setAttribute('data-dark', '1');
      await sleep(250);
      out.probeDark = probeSeal();
      document.documentElement.setAttribute('data-dark', before || '0');
      // 点红叉：应把偏好 outdir 置空、叉消失、箭头仍常驻
      $('pf-outdir-clear').click();
      await sleep(900);
      out.afterClear = prefSnap();
      out.afterClearPrefs = await prefState();
      // 再点「选目录」把目录设回来：叉应当回来
      $('pf-outdir').click();
      await sleep(900);
      out.afterPick = prefSnap();
      out.afterPickPrefs = await prefState();
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""


# ---------------------------------------------------------------------------
# 场景五：④ 页「输出到」两态（有值 / 空）
# ---------------------------------------------------------------------------


SCENARIO_METAOUTDIR = _COMMON + r"""
  function rowSnap(){
    var row = document.querySelector('#view-meta .outdir-row');
    var inp = $('m-outdir'), clr = $('m-outdir-clear'), btn = $('btn-outdir');
    var rr = row ? row.getBoundingClientRect() : null;
    var ir = inp.getBoundingClientRect();
    var cr = clr.getBoundingClientRect();
    var br = btn.getBoundingClientRect();
    var clearOn = cr.width > 0;
    return {
      rowH: rr ? +rr.height.toFixed(2) : null,
      rowTop: rr ? +rr.top.toFixed(2) : null,
      inpTop: +ir.top.toFixed(2), inpH: +ir.height.toFixed(2),
      inpLeft: +ir.left.toFixed(2), inpRight: +ir.right.toFixed(2),
      inpValue: inp.value, placeholder: inp.placeholder,
      clearHidden: clr.hidden, clearVisible: clearOn,
      clearW: +cr.width.toFixed(2), clearH: +cr.height.toFixed(2),
      clearLeft: +cr.left.toFixed(2), clearRight: +cr.right.toFixed(2),
      clearTop: clearOn ? +cr.top.toFixed(2) : null,
      btnLeft: +br.left.toFixed(2), btnTop: +br.top.toFixed(2),
      orderOk: clearOn ? (ir.right <= cr.left + 0.5 && cr.right <= br.left + 0.5) : null
    };
  }
  (async function(){
    try {
      await api('prefs_save', [{format: 'epub', outdir: E.prefdir}]);
      await importBook(E.sample);
      await gotoMeta();
      var out = {};
      out.empty = rowSnap();
      // 有值态：手填一个目录
      $('m-outdir').value = E.bookdir;
      $('m-outdir').dispatchEvent(new Event('input', {bubbles: true}));
      await sleep(300);
      out.valued = rowSnap();
      // 点清空叉：只清这一本，不写偏好
      $('m-outdir-clear').click();
      await sleep(300);
      out.cleared = rowSnap();
      var r = await api('prefs_load');
      out.prefsAfterClear = (r && r.prefs) ? r.prefs : null;
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""


# ---------------------------------------------------------------------------
# 场景六：② 页动作条是窗口级、两颗按钮等宽、右缘对齐 ④ 页付梓
# ---------------------------------------------------------------------------


SCENARIO_BUTTONS = _COMMON + r"""
  function boxSnap(sel){
    var b = document.querySelector(sel);
    if (!b) { return null; }
    var r = b.getBoundingClientRect();
    return {
      top: +r.top.toFixed(2), bottom: +r.bottom.toFixed(2),
      left: +r.left.toFixed(2), right: +r.right.toFixed(2),
      w: +r.width.toFixed(2), h: +r.height.toFixed(2)
    };
  }
  (async function(){
    try {
      var out = {vw: innerWidth, vh: innerHeight};
      await importBook(E.sample);
      await sleep(700);   // 等封面预览等异步渲染落定
      out.result = {
        review: boxSnap('#btn-review'),
        epub: boxSnap('#btn-epub'),
        actions: boxSnap('#view-result .actions'),
        view: view()
      };
      // 进 ④ 页量付梓
      $('btn-review').click();
      await until(function(){ return view() === 'review'; }, 20000, '复核页');
      await sleep(500);
      $('btn-accept').click();
      await until(function(){ return view() === 'meta'; }, 60000, '④ 页');
      await until(function(){ return (window.__calls.app_info || 0) >= 1; }, 20000, 'app_info');
      await sleep(700);
      out.meta = {
        build: boxSnap('#btn-build'),
        actions: boxSnap('#view-meta .actions'),
        view: view()
      };
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["prefclear"] = SCENARIO_PREFCLEAR
SCENARIOS["metaoutdir"] = SCENARIO_METAOUTDIR
SCENARIOS["buttons"] = SCENARIO_BUTTONS


# ---------------------------------------------------------------------------
# 场景：版式原子表（0.5.0）——主按钮高 46、勾 16px
# ---------------------------------------------------------------------------


SCENARIO_ATOMS = _COMMON + r"""
  function boxSnap(sel){
    var b = document.querySelector(sel);
    if (!b) { return null; }
    var r = b.getBoundingClientRect();
    return {
      top: +r.top.toFixed(2), bottom: +r.bottom.toFixed(2),
      left: +r.left.toFixed(2), right: +r.right.toFixed(2),
      w: +r.width.toFixed(2), h: +r.height.toFixed(2)
    };
  }
  function cssSnap(sel, props){
    var el = document.querySelector(sel);
    if (!el) { return null; }
    var cs = getComputedStyle(el), o = {};
    for (var i = 0; i < props.length; i++) { o[props[i]] = cs[props[i]]; }
    return o;
  }
  (async function(){
    try {
      var out = {vw: innerWidth, vh: innerHeight};
      await importBook(E.sample);
      await sleep(700);
      out.review = boxSnap('#btn-review');
      out.epub = boxSnap('#btn-epub');
      $('btn-review').click();
      await until(function(){ return view() === 'review'; }, 20000, '复核页');
      await sleep(500);
      out.accept = boxSnap('#btn-accept');
      $('btn-accept').click();
      await until(function(){ return view() === 'meta'; }, 60000, '④ 页');
      await until(function(){ return (window.__calls.app_info || 0) >= 1; }, 20000, 'app_info');
      await sleep(700);
      out.build = boxSnap('#btn-build');
      out.fontsBox = boxSnap('#m-fonts');
      out.azw3Box = boxSnap('#m-azw3');
      out.fontsCss = cssSnap('#m-fonts', ['appearance', 'width', 'height',
                                         'borderRadius', 'accentColor']);
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["atoms"] = SCENARIO_ATOMS


# ---------------------------------------------------------------------------
# 场景七：④ 页文案与结构（#W29 第 4 条）
# ---------------------------------------------------------------------------


SCENARIO_METACHROME = _COMMON + r"""
  (async function(){
    try {
      await api('prefs_save', [{format: 'epub', outdir: ''}]);
      await importBook(E.sample);
      await gotoMeta();
      var fontsInput = document.querySelector('#view-meta label.check-row input#m-fonts');
      var fontsLabel = fontsInput ? fontsInput.parentElement.querySelector('span') : null;
      var azw3Label = $('m-azw3-label');
      var more = document.querySelector('#view-meta .more');
      var st = more ? getComputedStyle(more) : null;
      var sumFirst = null;
      if (more) {
        var s = more.querySelector('summary');
        if (s) { sumFirst = s.querySelector('span'); }
      }
      var out = {
        factsCount: document.querySelectorAll('#m-facts').length,
        factsById: !!document.getElementById('m-facts'),
        factsAnyInMeta: document.querySelectorAll('#view-meta .meta-facts').length,
        azw3Label: azw3Label ? azw3Label.textContent : null,
        fontsLabel: fontsLabel ? fontsLabel.textContent : null,
        fontsLabelTitle: fontsLabel ? fontsLabel.getAttribute('title') : null,
        moreBorderTopWidth: st ? st.borderTopWidth : null,
        moreBorderTopStyle: st ? st.borderTopStyle : null,
        moreSummaryText: sumFirst ? sumFirst.textContent.trim() : null
      };
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["metachrome"] = SCENARIO_METACHROME


# ---------------------------------------------------------------------------
# 场景八：④ 页「输出到」左缘与两态几何（#W39）
# ---------------------------------------------------------------------------


SCENARIO_OUTDIRALIGN = _COMMON + r"""
  function rectOf(sel){
    var el = document.querySelector(sel);
    if (!el) { return null; }
    var r = el.getBoundingClientRect();
    var st = getComputedStyle(el);
    return {
      top: +r.top.toFixed(2), left: +r.left.toFixed(2),
      right: +r.right.toFixed(2), bottom: +r.bottom.toFixed(2),
      w: +r.width.toFixed(2), h: +r.height.toFixed(2),
      position: st.position, cssTop: st.top,
      padTop: st.paddingTop, padBottom: st.paddingBottom,
      fontSize: st.fontSize, lineHeight: st.lineHeight
    };
  }
  function snap(){
    var row = document.querySelector('#view-meta .outdir-row');
    var rr = row ? row.getBoundingClientRect() : null;
    return {
      rowTop: rr ? +rr.top.toFixed(2) : null,
      rowH: rr ? +rr.height.toFixed(2) : null,
      rowPadLeft: row ? getComputedStyle(row).paddingLeft : null,
      fonts: rectOf('#view-meta #m-fonts'),
      azw3: rectOf('#view-meta #m-azw3'),
      label: rectOf('#view-meta .outdir-row label'),
      input: rectOf('#view-meta #m-outdir'),
      btn: rectOf('#view-meta #btn-outdir'),
      clearVisible: (function(){
        var c = document.querySelector('#view-meta #m-outdir-clear');
        return c ? c.getBoundingClientRect().width > 0 : null;
      })()
    };
  }
  (async function(){
    try {
      await api('prefs_save', [{format: 'epub', outdir: ''}]);
      await importBook(E.sample);
      await gotoMeta();
      var out = {};
      out.empty = snap();
      $('m-outdir').value = E.bookdir;
      $('m-outdir').dispatchEvent(new Event('input', {bubbles: true}));
      await sleep(300);
      out.valued = snap();
      await post({__ok: true, data: out});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["outdiralign"] = SCENARIO_OUTDIRALIGN


# ---------------------------------------------------------------------------
# 场景九：付梓屏的字模来自 payload.glyphs（真构建、真取样）
# ---------------------------------------------------------------------------
#
# 旧用例读 ui.html 源码断言「有 currentPayload.glyphs 这个字符串」。那是
# 死抠细节：把取值改成写死古文、字符串还在别处，它照样绿。
# 这里改成真行为：真拖一本书、真点付梓、真采 `.bg-glyph` 里印出来的字，
# 再和后端真的下发的 payload.glyphs 逐字比。
#
# 时间控制：小书打包太快（几百毫秒），而字模第一枚在 900ms 才落。为了能
# 观测，场景在点付梓前把 job_poll 压住（/control hold=true），采到字模后
# 再放行 —— **只压节奏，不伪造数据**，放行后仍走真 pipeline 直到完成页。


SCENARIO_INKGLYPHS = _COMMON + r"""
  async function hold(on){
    await fetch('/control', {method:'POST', body: JSON.stringify({hold: !!on})});
  }
  async function waitForInk(minCount, ms){
    var t0 = Date.now(), texts = [];
    while (Date.now() - t0 < ms){
      var nodes = document.querySelectorAll('#busy-stage .bg-glyph');
      texts = [];
      for (var i = 0; i < nodes.length; i++){
        var t = (nodes[i].textContent || '').trim();
        if (t) { texts.push(t); }
      }
      if (texts.length >= minCount) { return texts; }
      await sleep(120);
    }
    return texts;
  }
  (async function(){
    try {
      await api('prefs_save', [{format: 'epub', fonts: false, outdir: ''}]);
      await importBook(E.sample);
      await gotoMeta();
      await hold(true);
      $('btn-build').click();
      await until(function(){ return view() === 'busy'; }, 20000, '付梓处理中页');
      var glyphs = await waitForInk(4, 15000);
      var slots = document.querySelectorAll('#busy-stage .bg-slot').length;
      await hold(false);
      await until(function(){
        return view() === 'done' || view() === 'error';
      }, 180000, '打包完成');
      var err = '';
      if (view() === 'error') { err = ($('err-body') || {}).textContent || ''; }
      await post({__ok: true, data: {
        glyphs: glyphs, slots: slots, view: view(), error: String(err).slice(0, 400)
      }});
    } catch (e) {
      await hold(false);
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["inkglyphs"] = SCENARIO_INKGLYPHS


# ---------------------------------------------------------------------------
# 场景十：④ 页字体勾「用户碰过就保持、换书才回初值」
# ---------------------------------------------------------------------------


SCENARIO_FONTSTICK = _COMMON + r"""
  function fontBox(){ return $('m-fonts'); }
  // 页面报错收集（超时诊断用）：CI 慢环境要能看到页面到底报了什么。
  window.__w148errors = [];
  window.addEventListener('error', function(ev){ window.__w148errors.push('error:' + String((ev && ev.message) || ev)); });
  window.addEventListener('unhandledrejection', function(ev){ window.__w148errors.push('unhandledrejection:' + String((ev && ev.reason) || ev)); });
  function twoFrames(){ return new Promise(function(res){ requestAnimationFrame(function(){ requestAnimationFrame(res); }); }); }
  (async function(){
    try {
      // 偏好关掉字体：没碰过的书应当显示为不勾（初值跟偏好）。
      await api('prefs_save', [{format: 'epub', fonts: false, outdir: ''}]);
      await importBook(E.sample);
      await gotoMeta();
      var initial = fontBox().checked;

      // 点击前先等 `m-fonts` 存在、可点、且 checked 已落到初值，再等两帧；
      // 不是点两次 / 点不动重试（那会掩盖真实产品行为），只是等它就绪。
      await until(function(){ var b = fontBox(); return !!b && !b.disabled && b.offsetParent !== null; }, 5000, 'm-fonts 就绪');
      await until(function(){ var b = fontBox(); return !!b && b.checked === initial; }, 5000, 'm-fonts 落到初值');
      await twoFrames();

      fontBox().click();
      // 等勾状态变成预期值，不用固定 sleep：慢环境里点击后 DOM 还没更新。
      // 超时 15000ms（CI 慢环境）；超时才判失败，并把现场打出来。
      try {
        await until(function(){ return fontBox() && fontBox().checked === true; }, 15000, '点一下字体勾就生效');
      } catch (te) {
        var b = fontBox();
        var diag = {
          error: String((te && te.stack) || te),
          mFontsPresent: !!b,
          mFontsChecked: b ? b.checked : null,
          mFontsDisabled: b ? !!b.disabled : null,
          mFontsVisible: b ? (b.offsetParent !== null) : null,
          fontsTouchedReadable: (typeof window.fontsTouched !== 'undefined'),
          fontsTouched: (typeof window.fontsTouched !== 'undefined') ? window.fontsTouched : null,
          initial: initial,
          view: view(),
          readyState: document.readyState,
          pageErrors: (window.__w148errors || []).slice(-5),
          scenario: 'fontstick',
          stage: 'touched'
        };
        await post({__ok: false, error: '超时诊断 ' + JSON.stringify(diag) + ' || ' + String((te && te.stack) || te)});
        return;
      }
      var touched = fontBox().checked;

      // 触发一次重画：④ 页回箭头会重画 ② 结果页，再「复核 → 校定」回到 ④ 页，
      // renderMeta 会再跑一遍（这条路径就是用户真实的重进方式）。
      $('btn-meta-back').click();
      await until(function(){ return view() === 'result'; }, 20000, '回结果页');
      await sleep(400);
      $('btn-review').click();
      await until(function(){ return view() === 'review'; }, 20000, '复核页');
      await sleep(400);
      $('btn-accept').click();
      await until(function(){ return view() === 'meta'; }, 60000, '再次进 ④ 页');
      // `until` 只等到「视图切过来」；renderMeta 切过去之后才异步把勾画出来。
      // 改成等勾变成预期值，不用固定 sleep(600)；超时才判失败。
      await until(function(){ return fontBox() && fontBox().checked === true; }, 5000, '重画后保住用户的勾（不冲回偏好）');
      var afterRedraw = fontBox().checked;

      // 换一本书：fontsTouched 清回未动状态，初值重新跟偏好（应回到不勾）。
      await importBook(E.sample);
      await gotoMeta();
      // 换书后 gotoMeta 切过去、renderMeta 才重画：等勾变回预期值，不用固定 sleep。
      await until(function(){ return fontBox() && fontBox().checked === false; }, 5000, '换一本书后初值重新跟偏好');
      var afterNewBook = fontBox().checked;

      await post({__ok: true, data: {
        initial: initial, touched: touched,
        afterRedraw: afterRedraw, afterNewBook: afterNewBook
      }});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["fontstick"] = SCENARIO_FONTSTICK


# ---------------------------------------------------------------------------
# 场景十一：build_epub 实际收到的 meta.fonts（没碰过必须是 null）
# ---------------------------------------------------------------------------


SCENARIO_BUILDARGS = _COMMON + r"""
  async function buildAndWait(title, label){
    // 两趟用不同书名：同名会撞上「成品同名」确认弹窗，界面停在 ④ 页不动，
    // 那是另一条契约，不该混进本场景。
    $('m-title').value = title;
    $('m-title').dispatchEvent(new Event('input', {bubbles: true}));
    await sleep(150);
    $('btn-build').click();
    await until(function(){
      return view() === 'done' || view() === 'error';
    }, 180000, label);
    var err = '';
    if (view() === 'error') { err = ($('err-body') || {}).textContent || ''; }
    await sleep(250);   // 等桥把这一次 build_epub 的参数记全
    return {view: view(), error: String(err).slice(0, 300)};
  }
  (async function(){
    try {
      // 偏好开着字体：这样「送 null」与「送当前勾」在结果上能区分开。
      await api('prefs_save', [{format: 'epub', fonts: true, outdir: ''}]);

      // 第一趟：完全不碰字体勾。
      await importBook(E.sample);
      await gotoMeta();
      var untouchedBox = $('m-fonts').checked;
      var run1 = await buildAndWait('构建入参甲', '第一次打包（没碰字体）');

      // 第二趟：碰一下字体勾，再打包。
      await importBook(E.sample);
      await gotoMeta();
      var beforeClick = $('m-fonts').checked;
      $('m-fonts').click();
      await sleep(250);
      var afterClick = $('m-fonts').checked;
      var run2 = await buildAndWait('构建入参乙', '第二次打包（碰过字体）');

      await post({__ok: true, data: {
        untouchedBox: untouchedBox, beforeClick: beforeClick,
        afterClick: afterClick, run1: run1, run2: run2
      }});
    } catch (e) {
      await post({__ok: false, error: String((e && e.stack) || e)});
    }
  })();
})();
</script>
"""

SCENARIOS["buildargs"] = SCENARIO_BUILDARGS


# 反证用的内存变异：**只改内存里的 ui.html 字符串，绝不写盘**。
# 每条都是「把对应功能弄坏」，场景必须因此报失败。
MUTATIONS = {
    "inkglyphs": (
        "var g = currentPayload && currentPayload.glyphs;",
        'var g = "永和九年岁在癸丑，暮春之初，会于会稽山阴之兰亭";',
    ),
    "fontstick": ("if (!fontsTouched) {", "if (true) {"),
    "buildargs": (
        'fonts: fontsTouched ? el("m-fonts").checked : null',
        'fonts: el("m-fonts").checked',
    ),
}


# ---------------------------------------------------------------------------
# 跑一个场景
# ---------------------------------------------------------------------------


def run_scenario(
    name: str,
    timeout: float = 600.0,
    *,
    sample_src: str | os.PathLike | None = None,
    chrome: str | os.PathLike | None = None,
    mutate: bool = False,
) -> dict:
    chrome = find_chrome(chrome)
    sample_src = find_sample(sample_src)
    tmp = Path(tempfile.mkdtemp(prefix=f"huoban-e2e-{name}-"))
    # 注意：样本复制到临时目录 —— 真实样本目录只读，产物不能落在它旁边。
    sample_dir = tmp / "samples"
    sample_dir.mkdir(parents=True, exist_ok=True)
    sample = sample_dir / sample_src.name
    shutil.copyfile(sample_src, sample)

    prefdir = tmp / "out-pref"
    bookdir = tmp / "out-book"
    prefdir.mkdir(parents=True, exist_ok=True)
    bookdir.mkdir(parents=True, exist_ok=True)

    os.environ["HUOBAN_PREFS_PATH"] = str(tmp / "prefs.json")
    os.environ["HUOBAN_WORK_ROOT"] = str(tmp / "work")

    env = {
        "sample": str(sample),
        "tmp": str(tmp),
        "prefdir": str(prefdir),
        "bookdir": str(bookdir),
        "longpath": LONG_PATH,
    }

    bridge = Bridge()
    bridge.ui_html = (ROOT / "gui" / "ui.html").read_text(encoding="utf-8")
    mutation_note = ""
    if mutate:
        pair = MUTATIONS.get(name)
        if pair is None:
            raise SystemExit(f"场景 {name} 没有定义反证变异")
        old, new = pair
        if old not in bridge.ui_html:
            raise SystemExit(f"反证变异没命中（源码里找不到）：{old!r}")
        bridge.ui_html = bridge.ui_html.replace(old, new, 1)
        mutation_note = f"{old!r} -> {new!r}"
    bridge.scenario = SCENARIOS[name]
    # 场景脚本必须闭合：漏一个 </script> 时页面整段不执行，桥会静默等满
    # timeout（实测白等 5 分钟、看不出任何错误）。开跑前先自检。
    script = _stub_script(env) + bridge.scenario
    if script.count("<script") != script.count("</script>"):
        raise SystemExit(
            f"场景 {name} 的脚本没闭合：<script {script.count('<script')} 个，"
            f"</script> {script.count('</script>')} 个",
        )
    bridge.env = env

    from gui.api import Api  # 延迟导入：环境变量先设好

    bridge.api = Api()

    Handler.bridge = bridge
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    profile = tmp / "chrome-profile"
    url = f"http://127.0.0.1:{port}/ui.html"
    args = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--no-first-run",
        "--no-default-browser-check",
        "--hide-scrollbars",
        "--force-device-scale-factor=1",
        "--window-size=1013,580",
        f"--user-data-dir={profile}",
        "--disable-extensions",
        "--mute-audio",
        url,
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        bridge.event.wait(timeout)
    finally:
        try:
            proc.terminate()
            proc.wait(6)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        httpd.shutdown()

    result = bridge.result
    if result is None:
        raise SystemExit(f"[{name}] 场景没有回报结果（超时 {timeout:.0f}s）")
    result["_calls"] = len(bridge.calls)
    result["_tmp"] = str(tmp)
    result["_records"] = list(bridge.records)
    result["_glyph_payload"] = bridge.glyph_payload
    result["_mutated"] = mutation_note
    result["_dirs"] = {
        "prefdir": str(prefdir),
        "bookdir": str(bookdir),
        "sample_dir": str(sample.parent),
    }
    return result


# ---------------------------------------------------------------------------
# 判定
# ---------------------------------------------------------------------------


def _pass(ok: bool, label: str, detail: str = "") -> dict:
    return {"ok": ok, "label": label, "detail": detail}


def judge_tick(res: dict) -> list[dict]:
    checks: list[dict] = []
    reach = res.get("reach") or []
    # 裁定口径（2026-11-28 开发者定）：只剩一块亮时点它自己不动；两块都亮时点任一块
    # 能切走；换档走「先点亮另一块、再点灭原来那块」两步。
    want = [
        ("epub", True, False),          # 起始：只有 EPUB
        ("epub", True, False),          # 只剩一块时点自己 → 不动
        ("epub+azw3", True, True),      # 点亮 AZW3
        ("azw3", False, True),          # 两块都亮时点 EPUB → 灭掉它
        ("azw3", False, True),          # 只剩 AZW3 时点自己 → 不动
        ("epub+azw3", True, True),      # 点亮 EPUB
        ("epub", True, False),          # 两块都亮时点 AZW3 → 灭掉它
    ]
    for i, step in enumerate(reach):
        exp_fmt, exp_epub, exp_azw3 = want[i] if i < len(want) else (None, None, None)
        ok = (step.get("epubOn") == exp_epub and step.get("azw3On") == exp_azw3)
        checks.append(_pass(
            ok,
            f"偏好页格式第 {i + 1} 步：{step.get('tag')}",
            "期望 两块印="
            f"({ '亮' if exp_epub else '灭' }, { '亮' if exp_azw3 else '灭' })"
            f" 实际=({'亮' if step.get('epubOn') else '灭'}, "
            f"{'亮' if step.get('azw3On') else '灭'})，落盘 format={step.get('saved')!r}"
            + (f"，期望 {exp_fmt!r}" if exp_fmt else ""),
        ))

    for row in res.get("pages") or []:
        case = row.get("case") or {}
        fmt = case.get("fmt")
        before = row.get("before") or {}
        checks.append(_pass(
            before.get("checked") == case.get("checked"),
            f"④ 页勾初值（偏好 {fmt}）",
            f"期望 checked={case.get('checked')}，实际 {before.get('checked')}",
        ))
        checks.append(_pass(
            before.get("locked") == case.get("locked"),
            f"④ 页勾锁定态（偏好 {fmt}）",
            f"期望 locked={case.get('locked')}，实际 {before.get('locked')}"
            f"（aria-disabled={before.get('ariaDisabled')}, cursor={before.get('inputCursor')}, "
            f"pointer-events={before.get('inputPointerEvents')}, disabled={before.get('inputDisabled')}）",
        ))
        if case.get("locked"):
            after = row.get("afterBox") or {}
            after2 = row.get("afterBox2") or {}
            after_label = row.get("afterLabel") or {}
            checks.append(_pass(
                after.get("checked") is True and after2.get("checked") is True
                and after_label.get("checked") is True,
                f"④ 页锁定档点不掉（偏好 {fmt}）",
                f"点方块后 {after.get('checked')}，再点 {after2.get('checked')}，"
                f"点文字后 {after_label.get('checked')}",
            ))
        else:
            after = row.get("afterBox") or {}
            after2 = row.get("afterBox2") or {}
            toggled = after.get("checked") != case.get("checked")
            back = after2.get("checked") == case.get("checked")
            checks.append(_pass(
                toggled and back,
                f"④ 页未锁定档可取消（偏好 {fmt}）",
                f"点一下变 {after.get('checked')}，再点回 {after2.get('checked')}",
            ))
    return checks


def judge_prefclear(res: dict, dirs: dict) -> list[dict]:
    d = res.get("data") or {}
    wd = d.get("withDir") or {}
    wdp = d.get("withDirPrefs") or {}
    ac = d.get("afterClear") or {}
    acp = d.get("afterClearPrefs") or {}
    ap = d.get("afterPick") or {}
    app = d.get("afterPickPrefs") or {}
    checks: list[dict] = []

    checks.append(_pass(
        wdp.get("outdir") == dirs.get("prefdir"),
        "偏好页：有目录时 prefs.outdir 就是那个目录",
        f"实测 {wdp.get('outdir')!r}",
    ))
    checks.append(_pass(
        bool(wd.get("clearVisible")) and wd.get("clearW") == 26 and wd.get("clearH") == 26,
        "偏好页：有目录时红叉出现（26×26）",
        f"visible={wd.get('clearVisible')} 尺寸={wd.get('clearW')}×{wd.get('clearH')} ｜ "
        f"浅色档 data-dark={d.get('probeLight', {}).get('dark')} "
        f"--seal={d.get('probeLight', {}).get('rootSeal')} "
        f"叉色={d.get('probeLight', {}).get('clearColor')} ｜ "
        f"深色档 data-dark={d.get('probeDark', {}).get('dark')} "
        f"--seal={d.get('probeDark', {}).get('rootSeal')} "
        f"叉色={d.get('probeDark', {}).get('clearColor')}",
    ))
    checks.append(_pass(
        bool(wd.get("chevVisible")),
        "偏好页：有目录时箭头仍在",
        f"chevVisible={wd.get('chevVisible')} 字形={wd.get('chevText')!r}",
    ))
    checks.append(_pass(
        (acp.get("outdir") or "") == "",
        "偏好页：点红叉后 prefs.outdir 是空串",
        f"实测 {acp.get('outdir')!r}",
    ))
    checks.append(_pass(
        ac.get("text") == "与书稿放在一起",
        "偏好页：点红叉后文案回到「与书稿放在一起」",
        f"实测 {ac.get('text')!r}，class={ac.get('textClass')!r}",
    ))
    checks.append(_pass(
        not ac.get("clearVisible") and ac.get("clearHidden") is True,
        "偏好页：点红叉后叉消失",
        f"clearHidden={ac.get('clearHidden')} clearVisible={ac.get('clearVisible')}",
    ))
    checks.append(_pass(
        bool(ac.get("chevVisible")),
        "偏好页：点红叉后箭头仍在",
        f"chevVisible={ac.get('chevVisible')} top={ac.get('chevTop')}（有目录时 "
        f"{wd.get('chevTop')}）",
    ))
    checks.append(_pass(
        app.get("outdir") == dirs.get("bookdir"),
        "偏好页：再点「选目录」能把 outdir 设回来",
        f"实测 {app.get('outdir')!r}",
    ))
    checks.append(_pass(
        bool(ap.get("clearVisible")),
        "偏好页：设回目录后叉又出现",
        f"clearVisible={ap.get('clearVisible')}",
    ))
    return checks


def judge_metaoutdir(res: dict, dirs: dict) -> list[dict]:
    d = res.get("data") or {}
    empty = d.get("empty") or {}
    valued = d.get("valued") or {}
    cleared = d.get("cleared") or {}
    pa = d.get("prefsAfterClear") or {}
    checks: list[dict] = []

    checks.append(_pass(
        empty.get("inpValue") == "",
        "④ 页：进页时「输出到」是空串",
        f"实测 {empty.get('inpValue')!r}",
    ))
    checks.append(_pass(
        empty.get("placeholder") == "跟随偏好",
        "④ 页：空态 placeholder 是「跟随偏好」",
        f"实测 {empty.get('placeholder')!r}",
    ))
    checks.append(_pass(
        not empty.get("clearVisible"),
        "④ 页：空态没有红叉",
        f"clearHidden={empty.get('clearHidden')} clearVisible={empty.get('clearVisible')}",
    ))
    checks.append(_pass(
        bool(valued.get("clearVisible")) and valued.get("clearW") == 26 and valued.get("clearH") == 26,
        "④ 页：有值态红叉出现（26×26）",
        f"visible={valued.get('clearVisible')} 尺寸={valued.get('clearW')}×{valued.get('clearH')}",
    ))
    checks.append(_pass(
        bool(valued.get("orderOk")),
        "④ 页：红叉在路径与「选目录」之间",
        f"input.right={valued.get('inpRight')}、叉={valued.get('clearLeft')}~"
        f"{valued.get('clearRight')}、「选目录」left={valued.get('btnLeft')}",
    ))
    checks.append(_pass(
        abs((valued.get("rowH") or 0) - (empty.get("rowH") or 0)) <= 0.5,
        "④ 页：两态行高不变",
        f"空态 {empty.get('rowH')}，有值态 {valued.get('rowH')}",
    ))
    checks.append(_pass(
        empty.get("rowH") is not None and abs(empty.get("rowH") - 29.0) <= 0.5,
        "④ 页：行高定死 29",
        f"实测 {empty.get('rowH')}",
    ))
    checks.append(_pass(
        abs((valued.get("inpTop") or 0) - (empty.get("inpTop") or 0)) <= 0.5,
        "④ 页：两态 input.top 不变",
        f"空态 {empty.get('inpTop')}，有值态 {valued.get('inpTop')}",
    ))
    checks.append(_pass(
        abs((cleared.get("inpTop") or 0) - (empty.get("inpTop") or 0)) <= 0.5,
        "④ 页：点叉后 input.top 仍不变",
        f"点叉后 {cleared.get('inpTop')}，空态 {empty.get('inpTop')}",
    ))
    checks.append(_pass(
        cleared.get("inpValue") == "" and not cleared.get("clearVisible"),
        "④ 页：点叉后 input 清空、叉消失",
        f"value={cleared.get('inpValue')!r} clearVisible={cleared.get('clearVisible')}",
    ))
    checks.append(_pass(
        pa.get("outdir") == dirs.get("prefdir"),
        "④ 页：点叉只清单本，不改偏好 outdir",
        f"偏好里仍是 {pa.get('outdir')!r}",
    ))
    return checks


def judge_metachrome(res: dict) -> list[dict]:
    d = res.get("data") or {}
    checks: list[dict] = []
    checks.append(_pass(
        d.get("factsCount") == 0 and d.get("factsById") is False,
        "④ 页：#m-facts 节点不在（不是 display:none）",
        f"querySelectorAll('#m-facts')={d.get('factsCount')}，"
        f"getElementById 命中={d.get('factsById')}，"
        f"#view-meta .meta-facts={d.get('factsAnyInMeta')}",
    ))
    checks.append(_pass(
        d.get("azw3Label") == "导出 AZW3",
        "④ 页：AZW3 标签是「导出 AZW3」",
        f"实测 {d.get('azw3Label')!r}",
    ))
    checks.append(_pass(
        d.get("fontsLabel") == "内嵌字体",
        "④ 页：内嵌字体那行只剩「内嵌字体」",
        f"实测 {d.get('fontsLabel')!r}",
    ))
    checks.append(_pass(
        d.get("fontsLabelTitle") in (None, ""),
        "④ 页：内嵌字体没有悬停解释（title）",
        f"title={d.get('fontsLabelTitle')!r}",
    ))
    checks.append(_pass(
        d.get("moreBorderTopWidth") == "0px",
        "④ 页：「更多选项」上面没有横线",
        f"border-top={d.get('moreBorderTopWidth')} / {d.get('moreBorderTopStyle')}，"
        f"summary 文本={d.get('moreSummaryText')!r}",
    ))
    return checks


def judge_atoms(res: dict) -> list[dict]:
    """按 0.5.0 原子表判：主按钮高 46、勾 16px 自绘、右缘对齐（甲版）。"""
    d = res.get("data") or {}
    rev = d.get("review")
    ep = d.get("epub")
    acc = d.get("accept")
    build = d.get("build")
    MAIN_H = 46.0
    TICK = 16.0
    checks: list[dict] = []

    for label, box in (("② 复核", rev), ("② 装帧", ep),
                       ("③ 校定", acc), ("④ 付梓", build)):
        if not box:
            checks.append(_pass(False, f"{label}：量不到", "选择器没有渲染出来"))
            continue
        checks.append(_pass(
            abs(box["h"] - MAIN_H) <= 0.5,
            f"{label}：主按钮高 {MAIN_H:g}（表）",
            f"实测 {box['h']}，差 {box['h'] - MAIN_H:+.2f}（宽 {box['w']}）",
        ))

    if acc and build:
        checks.append(_pass(
            abs(acc["right"] - build["right"]) <= 0.5,
            "③ 校定右缘与 ④ 付梓重合（甲版：窗口层右缘对齐）",
            f"校定 right={acc['right']}，付梓 right={build['right']}，"
            f"差 {build['right'] - acc['right']:+.2f}",
        ))

    for label, box, css in (
        ("④ 内嵌字体勾", d.get("fontsBox"), d.get("fontsCss")),
        ("④ AZW3 勾", d.get("azw3Box"), None),
    ):
        if not box:
            checks.append(_pass(False, f"{label}：量不到", "选择器没有渲染出来"))
            continue
        detail = f"实测 {box['w']}×{box['h']}"
        if css:
            detail += (f"，appearance={css.get('appearance')}，"
                       f"border-radius={css.get('borderRadius')}")
        checks.append(_pass(
            abs(box["w"] - TICK) <= 0.5 and abs(box["h"] - TICK) <= 0.5,
            f"{label}：{TICK:g}×{TICK:g}（表：勾 16px 自绘）",
            detail,
        ))
    return checks


def judge_buttons(res: dict) -> list[dict]:
    d = res.get("data") or {}
    r = d.get("result") or {}
    m = d.get("meta") or {}
    rev = r.get("review") or {}
    ep = r.get("epub") or {}
    act = r.get("actions") or {}
    build = m.get("build") or {}
    vw = d.get("vw") or 0
    vh = d.get("vh") or 0
    checks: list[dict] = []

    def have(*box):
        return all(b for b in box)

    checks.append(_pass(have(rev, ep), "② 页量到复核与装帧",
                          f"review={rev} epub={ep}"))
    if have(rev, ep):
        checks.append(_pass(
            abs(rev["w"] - ep["w"]) <= 0.5,
            "② 页：复核与装帧等宽",
            f"复核 {rev['w']}，装帧 {ep['w']}，差 {ep['w'] - rev['w']:+.2f}",
        ))
        checks.append(_pass(
            abs(rev["h"] - ep["h"]) <= 0.5,
            "② 页：复核与装帧等高",
            f"复核 {rev['h']}，装帧 {ep['h']}",
        ))
        checks.append(_pass(
            abs(rev["top"] - ep["top"]) <= 0.5,
            "② 页：复核与装帧同 top",
            f"复核 {rev['top']}，装帧 {ep['top']}",
        ))
        # 复核在装帧左边，两颗按 .actions 的 gap:16 并排右对齐 —— 右缘本来就差一颗按钮 + 间距。
        # 这里判的是「间距 = 16」；两颗各自的右缘实测值照录，便于对照。
        checks.append(_pass(
            abs((ep["left"] - rev["right"]) - 16) <= 0.5,
            "② 页：复核与装帧间距 16（.actions 的 gap）",
            f"复核 right={rev['right']}，装帧 left={ep['left']}，"
            f"间距={ep['left'] - rev['right']:.2f}；两右缘分别是 "
            f"{rev['right']} / {ep['right']}（并排，不是同一条右缘）",
        ))
    checks.append(_pass(have(ep, build), "量到 ④ 页付梓",
                          f"epub={ep} build={build}"))
    if have(ep, build):
        checks.append(_pass(
            abs(ep["right"] - build["right"]) <= 0.5,
            "② 页装帧右缘与 ④ 页付梓重合",
            f"装帧 right={ep['right']}，付梓 right={build['right']}，"
            f"差 {build['right'] - ep['right']:+.2f}",
        ))
        checks.append(_pass(
            abs(ep["w"] - build["w"]) <= 0.5,
            "装帧与付梓等宽",
            f"装帧 {ep['w']}，付梓 {build['w']}",
        ))
    if have(act):
        checks.append(_pass(
            abs(act["left"] - 28) <= 0.5,
            "② 页动作条左边距 28（窗口级）",
            f"视口 {vw}，actions.left={act['left']}",
        ))
        checks.append(_pass(
            abs(vw - act["right"] - 28) <= 0.5,
            "② 页动作条右边距 28（窗口级）",
            f"视口 {vw}，actions.right={act['right']}，右边距={vw - act['right']:.2f}",
        ))
        checks.append(_pass(
            abs(vh - act["bottom"] - 14) <= 0.5,
            "② 页动作条底边距 14（窗口级）",
            f"视口 {vh}，actions.bottom={act['bottom']}，底边距={vh - act['bottom']:.2f}",
        ))
    return checks


def _files_with_suffix(d: Path, suffix: str) -> list[Path]:
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() == suffix)


# ---------------------------------------------------------------------------
# 三个新场景的判定
# ---------------------------------------------------------------------------

# 《兰亭集序》是旧版写死的兜底文案。真书里当然可能出现其中某个字，
# 所以只用来做「提示性证据」：真要判的是「每枚字都在 payload.glyphs 里」。
_HARDCODED_POEM = "永和九年岁在癸丑暮春之初会于会稽山阴之兰亭"


def judge_inkglyphs(res: dict) -> list[dict]:
    d = res.get("data") or {}
    captured = [str(x) for x in (d.get("glyphs") or [])]
    payload = res.get("_glyph_payload") or {}
    expected = str(payload.get("glyphs") or "")
    checks: list[dict] = []

    checks.append(_pass(
        d.get("view") == "done",
        "付梓真的跑完（到完成页）",
        f"view={d.get('view')!r}，error={d.get('error')!r}",
    ))
    checks.append(_pass(
        len(expected) >= 8,
        "后端确实下发了 payload.glyphs",
        f"payload.glyphs={expected[:24]!r}（{len(expected)} 字）",
    ))
    checks.append(_pass(
        len(captured) >= 3,
        "付梓屏采到字模（≥3 枚）",
        f"采到 {len(captured)} 枚：{captured[:12]}；屏上槽位 {d.get('slots')} 个",
    ))
    missing = [ch for ch in captured if expected and ch not in expected]
    checks.append(_pass(
        bool(captured) and not missing,
        "每枚字模都来自 payload.glyphs",
        f"不在 payload 里的：{missing[:12]}" if missing
        else f"全部命中（payload {len(expected)} 字，示例 {expected[:16]!r}）",
    ))
    # 写死古文时，采到的字通常一个都不在 payload 里；这里再单列一条，
    # 让失败原因一眼能看出是「印了别人的书」。
    poem_hits = [ch for ch in captured if ch in _HARDCODED_POEM and ch not in expected]
    checks.append(_pass(
        not poem_hits,
        "没有印写死的《兰亭集序》",
        f"命中的写死字：{poem_hits[:12]}" if poem_hits else "未出现",
    ))
    return checks


def judge_fontstick(res: dict) -> list[dict]:
    d = res.get("data") or {}
    checks = [
        _pass(d.get("initial") is False,
              "④ 页字体初值跟偏好（偏好关 → 不勾）",
              f"initial checked={d.get('initial')}"),
        _pass(d.get("touched") is True,
              "用户点一下字体勾就生效",
              f"点后 checked={d.get('touched')}"),
        _pass(d.get("afterRedraw") is True,
              "④ 页重画后保住用户的勾（不冲回偏好）",
              f"重画后 checked={d.get('afterRedraw')}"),
        _pass(d.get("afterNewBook") is False,
              "换一本书后初值重新跟偏好",
              f"换书后 checked={d.get('afterNewBook')}"),
    ]
    return checks


def judge_buildargs(res: dict) -> list[dict]:
    d = res.get("data") or {}
    records = res.get("_records") or []
    metas = []
    for rec in records:
        if rec.get("method") != "build_epub":
            continue
        args = rec.get("args") or []
        metas.append(args[1] if len(args) >= 2 else None)
    font_values = [m.get("fonts") if isinstance(m, dict) else "<无 meta>" for m in metas]
    v0 = font_values[0] if len(font_values) > 0 else "<没记到>"
    v1 = font_values[1] if len(font_values) > 1 else "<没记到>"
    checks = [
        _pass((d.get("run1") or {}).get("view") == "done"
              and (d.get("run2") or {}).get("view") == "done",
              "两趟都真的打包完成",
              f"run1={(d.get('run1') or {}).get('view')}，run2={(d.get('run2') or {}).get('view')}"),
        _pass(len(font_values) >= 2,
              "桥记到了两趟 build_epub 的入参",
              f"记录 {len(font_values)} 趟：{font_values}"),
        _pass(bool(font_values) and font_values[0] is None,
              "没碰过字体时 build 收到的是 null",
              f"第一趟 meta.fonts={v0!r}（④ 页勾={d.get('untouchedBox')}）"),
        _pass(len(font_values) >= 2 and isinstance(font_values[1], bool)
              and font_values[1] == d.get("afterClick"),
              "碰过字体时 build 收到的是布尔且等于界面状态",
              f"第二趟 meta.fonts={v1!r}，界面={d.get('afterClick')}（点前 {d.get('beforeClick')}）"),
    ]
    return checks


def judge_outdiralign(res: dict) -> list[dict]:
    d = res.get("data") or {}
    empty = d.get("empty") or {}
    valued = d.get("valued") or {}
    checks: list[dict] = []

    def left_of(k):
        b = empty.get(k) or {}
        return b.get("left")

    lf, la, ll = left_of("fonts"), left_of("azw3"), left_of("label")
    checks.append(_pass(
        lf is not None and la is not None and ll is not None
        and abs(lf - la) <= 0.5 and abs(ll - lf) <= 0.5,
        "左缘：内嵌字体勾 / AZW3 勾 / 「输出到」标签 三者差 0",
        f"#m-fonts.left={lf}、#m-azw3.left={la}、.outdir-row label.left={ll}；"
        f"差（字体-标签）={None if (lf is None or ll is None) else round(ll - lf, 2)}、"
        f"（AZW3-标签）={None if (la is None or ll is None) else round(ll - la, 2)}；"
        f"行 padding-left={empty.get('rowPadLeft')}",
    ))

    for tag, s in (("空态", empty), ("有值态", valued)):
        checks.append(_pass(
            s.get("rowH") == 29.0,
            f"{tag}：行高 29",
            f"实测 {s.get('rowH')}",
        ))

    checks.append(_pass(
        empty.get("rowH") == valued.get("rowH"),
        "两态行高相同",
        f"空态 {empty.get('rowH')}，有值态 {valued.get('rowH')}",
    ))
    inp_e = empty.get("input") or {}
    inp_v = valued.get("input") or {}
    btn_e = empty.get("btn") or {}
    btn_v = valued.get("btn") or {}
    checks.append(_pass(
        inp_e.get("top") == inp_v.get("top"),
        "两态 input.top 相同",
        f"空态 {inp_e.get('top')}，有值态 {inp_v.get('top')}",
    ))
    checks.append(_pass(
        btn_e.get("top") == btn_v.get("top"),
        "两态「选目录」top 相同",
        f"空态 {btn_e.get('top')}，有值态 {btn_v.get('top')}",
    ))
    checks.append(_pass(
        inp_e.get("bottom") == inp_v.get("bottom"),
        "两态 input.bottom 相同（下划线不动）",
        f"空态 {inp_e.get('bottom')}，有值态 {inp_v.get('bottom')}",
    ))
    # 事实：同一态里两个盒子顶差 4px 是盒高不同造成的（input 26 / 选目录 16，都在 29 里居中）。
    checks.append(_pass(
        True,
        "事实记录：同一态内 input 与「选目录」的盒顶差",
        f"input.top={inp_e.get('top')}（高 {inp_e.get('h')}），"
        f"btn.top={btn_e.get('top')}（高 {btn_e.get('h')}），差 "
        f"{None if (inp_e.get('top') is None or btn_e.get('top') is None) else round(btn_e['top'] - inp_e['top'], 2)}",
    ))
    # 事实：input 上的相对定位（#W39 说明里只提了两处，这处是第三处）
    checks.append(_pass(
        True,
        "事实记录：input 的 position / top / padding",
        f"position={inp_e.get('position')}、top={inp_e.get('cssTop')}、"
        f"padding={inp_e.get('padTop')} {inp_e.get('padBottom')}、"
        f"字号 {inp_e.get('fontSize')}、行高 {inp_e.get('lineHeight')}、"
        f"盒 {inp_e.get('h')}（top {inp_e.get('top')} / bottom {inp_e.get('bottom')}）",
    ))
    return checks


def judge_outdir(res: dict, dirs: dict) -> list[dict]:



    checks: list[dict] = []
    first = res.get("first") or {}
    second = res.get("second") or {}

    checks.append(_pass(
        first.get("outdirField") == "",
        "④ 页「输出到」进页时留空",
        f"实测 value={first.get('outdirField')!r}，收起时摘要={first.get('moreNote')!r}",
    ))
    checks.append(_pass(
        (first.get("run") or {}).get("view") == "done",
        "第一趟走到完成页",
        f"view={(first.get('run') or {}).get('view')} "
        f"{(first.get('run') or {}).get('errorBody') or ''}",
    ))
    pref_epubs = _files_with_suffix(Path(dirs["prefdir"]), ".epub")
    checks.append(_pass(
        len(pref_epubs) == 1,
        "第一趟落进偏好目录",
        f"{dirs['prefdir']} 下 .epub={[p.name for p in pref_epubs]}",
    ))
    # 书稿旁边那个 `_gui` 是会话自己的目录，存在是预期；**成品不该落进去**。
    beside = []
    for d in sorted(Path(dirs.get("sample_dir", ".")).glob("*_gui")):
        beside.extend(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() == ".epub")
    checks.append(_pass(
        not beside,
        "第一趟没有把成品写进书稿旁的 _gui",
        f"书稿旁 _gui 里的 .epub={[p.name for p in beside]}",
    ))

    checks.append(_pass(
        (second.get("outdirField") or "") == dirs["bookdir"],
        "④ 页手填目录后字段就是填的值",
        f"实测 {second.get('outdirField')!r}",
    ))
    checks.append(_pass(
        (second.get("run") or {}).get("view") == "done",
        "第二趟走到完成页",
        f"view={(second.get('run') or {}).get('view')} "
        f"{(second.get('run') or {}).get('errorBody') or ''}",
    ))
    book_epubs = _files_with_suffix(Path(dirs["bookdir"]), ".epub")
    checks.append(_pass(
        len(book_epubs) == 1,
        "第二趟落进单本填的目录",
        f"{dirs['bookdir']} 下 .epub={[p.name for p in book_epubs]}",
    ))
    return checks


def judge_chev(res: dict) -> list[dict]:
    checks: list[dict] = []
    data = res.get("data") or {}

    def fmt(bundle: dict, key: str) -> str:
        states = (bundle or {}).get("states") or {}
        m = states.get(key) or {}
        if not m:
            return "没量到"
        return (f"墨迹中线 文字 {m['text']['mid']:.2f} / 箭头 {m['chev']['mid']:.2f}，"
                f"差 {m['inkDiff']:+.2f}px；盒中心差 {m['boxDiff']:+.2f}px；"
                f"旧口径差 {m['legacyInkDiff']:+.2f}px（它把行高当 "
                f"{m['legacyTextLh']:.1f}，真实是 {m['text']['lh']:.1f}）")

    def one(label: str, bundle: dict, theme: str = "") -> None:
        states = (bundle or {}).get("states") or {}
        css = states.get("css") or {}
        tag = f"（{theme}）" if theme else ""
        if not css:
            checks.append(_pass(False, label + tag, "没量到"))
            return
        ok = abs(css.get("inkDiff", 99)) < 0.5
        checks.append(_pass(
            ok,
            label + tag,
            ("CSS 现值：" + fmt(bundle, "css")
             + " ｜ 把它临时改成 top:0 后：" + fmt(bundle, "zero")),
        ))

    empty = data.get("empty") or {}
    long_ = data.get("long") or {}
    long_dark = data.get("long_dark") or {}

    shown = (long_.get("pathShown") or "")
    checks.append(_pass(
        ("…" in shown) and bool(shown),
        "长路径按甲方案省略显示",
        f"实测 {shown!r}（原路径 {len(LONG_PATH)} 字）",
    ))
    checks.append(_pass(
        (empty.get("expectedText") or "") == "与书稿放在一起",
        "偏好没配目录时文案是「与书稿放在一起」",
        f"实测 {empty.get('expectedText')!r}",
    ))

    one("箭头垂直居中（偏好未配目录）", empty)
    one("箭头垂直居中（长路径·浅色）", long_, "light")
    one("箭头垂直居中（长路径·深色）", long_dark, "dark")

    # 位置结论单独列一条：两套口径谁站得住，看「盒中心差」——
    # 两个元素的行盒都在各自盒子里居中时，盒中心差就是「该不该挪」的答案。
    for label, bundle in (("浅色", long_), ("深色", long_dark)):
        states = (bundle or {}).get("states") or {}
        zero = states.get("zero") or {}
        checks.append(_pass(
            abs(zero.get("inkDiff", 99)) < 0.5,
            f"去掉 top:-2px 后是否就对齐了（长路径·{label}）",
            fmt(bundle, "zero") if zero else "没量到",
        ))
    return checks


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def print_report(name: str, res: dict, checks: list[dict]) -> bool:
    print(f"\n=== 场景 {name} ===")
    if not res.get("__ok"):
        print("  ✗ 场景本身失败：" + str(res.get("error") or "")[:1200])
        return False
    ok_n = sum(1 for c in checks if c["ok"])
    for c in checks:
        mark = "ok  " if c["ok"] else "FAIL"
        print(f"  {mark} {c['label']}")
        print(f"        {c['detail']}")
    print(f"  {ok_n}/{len(checks)} 通过（桥调用 {res.get('_calls')} 次）")
    return ok_n == len(checks)


# ---------------------------------------------------------------------------
# 截图量测场景（走 tools/e2e_ink.py 的 4 倍截图管线）
# ---------------------------------------------------------------------------
#
# 这两条不是「浏览器点一遍」，而是「截图 + 逐像素量墨迹中线」：DOM 盒子的
# top+height/2 不等于字的墨迹中心，薄盒子会得出假绿。所以单独走一支，
# 但仍然从 `--only <名字>` 进、按同样的 ok/FAIL 行报，tests/ 的解析不用改。


INK_SCENARIOS = {
    "inkchev": {
        "target": "prefs",
        "label": "输出目录文字与箭头墨迹居中对齐（1px 以内）",
    },
    "inkmeta": {
        "target": "meta",
        "label": "④ 页输出到三段文字墨迹居中对齐（0.5px 以内）",
    },
}


def run_ink_measure(
    name: str,
    *,
    sample_src: str | os.PathLike,
    chrome: str | os.PathLike,
    mutate: bool = False,
    timeout: float = 420.0,
) -> tuple[dict, list[dict]]:
    """调 tools/e2e_ink.py 做截图量测，把 JSON 结果翻成检查项。"""
    spec = INK_SCENARIOS[name]
    target = spec["target"]
    tmp = Path(tempfile.mkdtemp(prefix=f"huoban-ink-{target}-"))
    json_path = tmp / "ink.json"
    cmd = [
        sys.executable, "-B", str(ROOT / "tools" / "e2e_ink.py"),
        "--target", target,
        "--sample", str(sample_src),
        "--chrome", str(chrome),
        "--json-out", str(json_path),
    ]
    if mutate:
        cmd.append("--mutate")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)
    data: dict = {}
    if json_path.is_file():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    res = {
        "__ok": True,
        "_calls": 0,
        "_tmp": str(tmp),
        "_mutated": (f"内存变异（target={target}）" if mutate else ""),
        "exit": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-1200:],
        "stderr_tail": (proc.stderr or "")[-800:],
    }
    checks: list[dict] = []
    if not data:
        checks.append(_pass(
            False, spec["label"],
            "量测脚本没产出 JSON（退出码 "
            f"{proc.returncode}）：\n{(proc.stdout or '')[-600:]}\n{(proc.stderr or '')[-400:]}",
        ))
        return res, checks

    if name == "inkchev":
        themes = data.get("themes") or {}
        light = themes.get("light") or {}
        dark = themes.get("dark") or {}
        ok = bool(data.get("ok")) and bool(light.get("ok")) and bool(dark.get("ok"))
        detail = (
            f"浅色版中线差 = {light.get('diff', '未量到')} px；"
            f"深色版 = {dark.get('diff', '未量到')} px"
            f"（判据 1px 以内；4 倍图 {light.get('diff_px', '—')} / {dark.get('diff_px', '—')} 像素）"
        )
        checks.append(_pass(ok, spec["label"], detail))
        # 再单列一条「两版都真的量到了」，免得 0/缺失被当成通过。
        checks.append(_pass(
            bool(light) and bool(dark),
            "深浅两版都量到了墨迹",
            f"light={bool(light)}，dark={bool(dark)}；临时目录 {tmp}",
        ))
    else:
        pairs = data.get("pairs") or {}
        ok = bool(data.get("ok")) and bool(pairs)
        detail = (
            "三对中线差：" + "；".join(f"{k}={v.get('diff')}" for k, v in pairs.items())
            if pairs else "没量到三对中线差"
        )
        checks.append(_pass(ok, spec["label"], detail))
    return res, checks


def main() -> int:
    ap = argparse.ArgumentParser(description="活板端到端界面验收")
    ap.add_argument("--only", default="", help="只跑一个场景")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument(
        "--sample", default="",
        help="TXT 样本路径（也可设 HUOBAN_E2E_SAMPLE）",
    )
    ap.add_argument(
        "--chrome", default="",
        help="Chrome/CentBrowser 可执行文件路径（也可设 CHROME）",
    )
    ap.add_argument(
        "--mutate", action="store_true",
        help="反证用：在内存里把对应功能弄坏（绝不写盘），场景必须因此报失败",
    )
    ns = ap.parse_args()

    # 截图量测场景：单独走 4 倍截图管线，但仍按 --only <名字> 报 ok/FAIL 行。
    if ns.only in INK_SCENARIOS:
        res, checks = run_ink_measure(
            ns.only,
            sample_src=find_sample(ns.sample or None),
            chrome=find_chrome(ns.chrome or None),
            mutate=ns.mutate,
            timeout=ns.timeout,
        )
        if res.get("_mutated"):
            print(f"\n[反证模式] {ns.only}：{res['_mutated']}")
        ok = print_report(ns.only, res, checks)
        print("\n" + ("✓ 全部通过" if ok else "✗ 1 个场景不通过"))
        return 0 if ok else 1

    names = [ns.only] if ns.only else [
        "tick", "outdir", "chev", "prefclear", "metaoutdir", "metachrome",
        "outdiralign", "buttons", "atoms", "inkglyphs", "fontstick", "buildargs",
    ]
    judges = {
        "tick": lambda r: judge_tick(r),
        "outdir": lambda r: judge_outdir(r, r.get("_dirs") or {}),
        "chev": lambda r: judge_chev(r),
        "prefclear": lambda r: judge_prefclear(r, r.get("_dirs") or {}),
        "metaoutdir": lambda r: judge_metaoutdir(r, r.get("_dirs") or {}),
        "metachrome": lambda r: judge_metachrome(r),
        "outdiralign": lambda r: judge_outdiralign(r),
        "buttons": lambda r: judge_buttons(r),
        "atoms": lambda r: judge_atoms(r),
        "inkglyphs": lambda r: judge_inkglyphs(r),
        "fontstick": lambda r: judge_fontstick(r),
        "buildargs": lambda r: judge_buildargs(r),
    }
    bad = 0
    for name in names:
        if name not in SCENARIOS:
            raise SystemExit(f"没有这个场景：{name}")
        res = run_scenario(
            name,
            timeout=ns.timeout,
            sample_src=ns.sample or None,
            chrome=ns.chrome or None,
            mutate=ns.mutate,
        )
        if res.get("_mutated"):
            print(f"\n[反证模式] {name}：{res['_mutated']}")
        checks = judges[name](res)
        if not print_report(name, res, checks):
            bad += 1
    print("\n" + ("✓ 全部通过" if not bad else f"✗ {bad} 个场景不通过"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
