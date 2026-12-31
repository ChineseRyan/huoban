"""网页版会话/桥接/Worker 调度的行为回归用例（纯标准库直跑，不依赖 Pyodide 或浏览器）。

- Python 侧直接加载 web/py/web_api.py，把 /work 映射到临时目录后走真实 dispatch/RPC 入口。
- JS 侧用 node 的 vm 沙箱加载真实 web/boot.js、web/worker.js、web/cover_canvas.js，
  mock Worker/DOM/fake timers，驱动消息与异步回包断言状态。
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
WEB_PY = ROOT / "web" / "py"
if str(WEB_PY) not in sys.path:
    sys.path.insert(0, str(WEB_PY))


class _SkippedCase(Exception):
    pass


def _resolve_node() -> str:
    node = shutil.which("node")
    if not node:
        raise _SkippedCase("找不到可用的 node")
    return node


def _load_web_api():
    spec = importlib.util.spec_from_file_location("web_api_session_under_test", WEB_PY / "web_api.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 web/py/web_api.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _work_redirect_ctx(mod, work_root: Path):
    """把 web_api 内所有 /work 路径调用重定向到临时 work_root（兼容改前硬编码 /work 与改后 _WORK_ROOT）。"""
    real_path = Path

    def fake_path(p=".", *args):
        s = str(p)
        if s == "/work":
            return real_path(work_root, *args)
        if s.startswith("/work/"):
            rel = s[len("/work/"):]
            return real_path(work_root, rel, *args)
        return real_path(p, *args)

    class _Ctx:
        def __enter__(self):
            self._patcher = mock.patch.object(mod, "Path", side_effect=fake_path)
            self._patcher.start()
            if hasattr(mod, "_WORK_ROOT"):
                self._old_root = mod._WORK_ROOT
                mod._WORK_ROOT = work_root
            else:
                self._old_root = None
            return self

        def __exit__(self, exc_type, exc, tb):
            if self._old_root is not None and hasattr(mod, "_WORK_ROOT"):
                mod._WORK_ROOT = self._old_root
            self._patcher.stop()
            return False

    return _Ctx()


SAMPLE_TEXT = (
    "第一章 开始\n\n他在山里走了三天，终于看见灯火。\n他坐下来喝了口水，又继续往前走。\n"
    "路边的树一棵挨着一棵，影子落在土路上。\n\n第二章 结束\n\n风停了。他又走了很久才到镇上。\n"
    "镇口有一盏灯，灯下有人等他回家。\n"
) * 12


def case_web_import_rejects_bad_suffix_empty_and_oversize() -> None:
    mod = _load_web_api()
    gapi = mod.gapi
    max_bytes = int(gapi.MAX_INPUT_BYTES)
    assert ".text" in gapi.INPUT_SUFFIXES and ".txt" in gapi.INPUT_SUFFIXES and ".epub" in gapi.INPUT_SUFFIXES

    with tempfile.TemporaryDirectory(prefix="huoban-web-imp-") as td:
        base = Path(td)
        work_root = base / "work"
        work_root.mkdir()
        incoming = base / "incoming"
        incoming.mkdir()

        def run_import(file_bytes: bytes, name: str, sid: str, fake_size=None):
            upload = incoming / (sid + ".bin")
            upload.write_bytes(file_bytes)
            params = {"uploadPath": str(upload), "name": name, "sessionId": sid}
            with _work_redirect_ctx(mod, work_root):
                if fake_size is not None:
                    with mock.patch.object(os.path, "getsize", return_value=fake_size):
                        return json.loads(mod.dispatch("import_file", json.dumps(params)))
                return json.loads(mod.dispatch("import_file", json.dumps(params)))

        pdf_res = run_import(b"%PDF-1.4\nhello".ljust(200, b"x"), "bad.pdf", "casepdf1")
        assert pdf_res.get("ok") is False, f".pdf 不应被当 TXT 导入成功：{pdf_res}"
        pdf_msg = pdf_res["error"]["message"]
        assert "TXT" in pdf_msg and "EPUB" in pdf_msg and "pdf" in pdf_msg.lower(), pdf_msg
        assert "casepdf1" not in mod._SESSIONS, "非法后缀不应留下会话"
        assert not (work_root / "casepdf1").exists(), "非法后缀不应创建会话目录"

        doc_res = run_import(b"doc body", "draft.doc", "casedoc1")
        assert doc_res.get("ok") is False, doc_res
        assert "无能为力" in doc_res["error"]["message"] or "TXT" in doc_res["error"]["message"], doc_res

        empty_res = run_import(b"", "empty.txt", "caseempty1")
        assert empty_res.get("ok") is False, f"0 字节文件不应成功：{empty_res}"
        assert "0" in empty_res["error"]["message"] and "空" in empty_res["error"]["message"], empty_res["error"]

        big_res = run_import(b"tiny body", "big.txt", "casebig1", fake_size=max_bytes + 1)
        assert big_res.get("ok") is False, f"超过 {max_bytes} 字节不应成功：{big_res}"
        big_msg = big_res["error"]["message"]
        assert str(max_bytes // 1024 // 1024) in big_msg and "上限" in big_msg, big_msg
        assert "casebig1" not in mod._SESSIONS and not (work_root / "casebig1").exists(), big_res

        txt_res = run_import(SAMPLE_TEXT.encode("utf-8"), "ok.txt", "caseoktxt")
        assert txt_res.get("ok") is True and txt_res["result"]["kind"] == "txt", txt_res.get("error")
        assert (work_root / "caseoktxt" / "input" / "ok.txt").is_file()

        text_res = run_import(SAMPLE_TEXT.encode("utf-8"), "ok.text", "caseoktext")
        assert text_res.get("ok") is True and text_res["result"]["kind"] == "txt", text_res.get("error")


def case_web_discard_session_removes_memfs_and_blocks_traversal() -> None:
    mod = _load_web_api()
    with tempfile.TemporaryDirectory(prefix="huoban-web-disc-") as td:
        base = Path(td)
        work_root = base / "work"
        work_root.mkdir()
        outside_dir = base / "outside_target"
        outside_dir.mkdir()
        keep_file = outside_dir / "keep.txt"
        keep_file.write_bytes(b"DO NOT DELETE")

        with _work_redirect_ctx(mod, work_root):
            for sid in ("disc1", "sib2"):
                sdir = work_root / sid
                (sdir / "input").mkdir(parents=True)
                (sdir / "out").mkdir(parents=True)
                (sdir / "input" / "book.txt").write_bytes(b"abc")
                (sdir / "out" / "book.epub").write_bytes(b"epub-bytes")
                (sdir / "cover_input.png").write_bytes(b"png")
                mod._SESSIONS[sid] = {"sid": sid}

            bad_ids = ["../../outside_target", "../outside_target", "../../", "", ".", "..", "a/b", "a\\b", work_root.as_posix()]
            for bad in bad_ids:
                out = mod.discard_session(bad)
                assert isinstance(out, dict) and "ok" in out, (bad, out)
                assert keep_file.is_file() and outside_dir.is_dir(), f"路径穿越删除了外部文件：{bad}"

            # 即便 _SESSIONS 里被塞了脏 key，也不能越界删目录
            mod._SESSIONS["../outside_target"] = {"sid": "../outside_target"}
            mod.discard_session("../outside_target")
            assert keep_file.is_file(), "_SESSIONS 含恶意 key 时仍删了外部文件"
            mod._SESSIONS.pop("../outside_target", None)

            # 模拟会话目录里有指向外部的软链接/联接（若平台允许创建）：解引用后也不得删外部
            link_path = work_root / "disc1" / "outside_link"
            try:
                os.symlink(str(outside_dir), str(link_path), target_is_directory=True)
            except (OSError, NotImplementedError):
                pass

            first = mod.discard_session("disc1")
            assert first.get("ok") is True and first["result"].get("discarded") is True, first
            assert "disc1" not in mod._SESSIONS, "discard_session 后 _SESSIONS 仍保留该 sid"
            assert not (work_root / "disc1").exists(), "discard_session 后 /work/<sid> 目录未被删除"
            assert keep_file.is_file(), "会话内指向外部的链接导致外部目录被删"

            # 目录不存在 / 会话已不在时幂等静默忽略
            again = mod.discard_session("disc1")
            assert again.get("ok") is True and again["result"].get("discarded") is False, again

            # 会话不在表里但 MEMFS 残留了目录，也应一并清掉
            ghost = work_root / "ghost9"
            ghost.mkdir()
            (ghost / "left.bin").write_bytes(b"left")
            mod.discard_session("ghost9")
            assert not ghost.exists(), "会话表外残留的 /work/<sid> 目录未清理"

            assert (work_root / "sib2" / "input" / "book.txt").is_file(), "误删了兄弟会话目录"
            assert work_root.exists() and work_root.is_dir(), "不能删除 /work 根目录本身"


def case_web_pick_cover_keeps_source_after_upload_cleanup() -> None:
    try:
        import io

        from PIL import Image
    except ImportError as exc:
        raise _SkippedCase(f"Pillow 不可用：{exc}") from exc

    mod = _load_web_api()
    buf = io.BytesIO()
    Image.new("RGB", (48, 64), (200, 40, 30)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    with tempfile.TemporaryDirectory(prefix="huoban-web-cov-") as td:
        base = Path(td)
        work_root = base / "work"
        work_root.mkdir()
        incoming = base / "incoming"
        incoming.mkdir()

        with _work_redirect_ctx(mod, work_root):
            raw_path = work_root / "sidcov1" / "input" / "book.txt"
            raw_path.parent.mkdir(parents=True)
            raw_path.write_bytes(SAMPLE_TEXT.encode("utf-8"))
            (work_root / "sidcov1" / "out").mkdir(parents=True)
            sess = mod._WebSession("sidcov1", "txt", "book.txt", "/books/book.txt", str(raw_path), b"raw")
            sess.result = object()  # pick_cover 只要求会话已有结果
            mod._SESSIONS["sidcov1"] = sess

            upload = incoming / "77_cover.bin"
            upload.write_bytes(png_bytes)
            res = json.loads(mod.dispatch("pick_cover", json.dumps({
                "sessionId": "sidcov1", "uploadPath": str(upload), "name": "封面图.png",
            })))
            assert res.get("ok") is True, res
            assert str(res["result"].get("data_url", "")).startswith("data:image/jpeg;base64,"), res

            # 模拟 worker.js doPickCover 的 finally：归一化返回后立即 unlink 上传临时文件
            upload.unlink()
            assert not upload.exists(), "上传临时文件应已按 worker 行为删除"

            cover_source = sess.extra.get("cover_source")
            assert cover_source, "pick_cover 未记录 cover_source"
            cs_path = Path(cover_source)
            assert cs_path.is_file(), f"cover_source 指向已被删除的临时文件：{cs_path}"
            assert cs_path.read_bytes() == png_bytes, "cover_source 保存的字节与原图不一致"
            assert cs_path.resolve().parent == (work_root / "sidcov1").resolve(), "源图应归入会话工作目录"

            # 回退重归一化：删掉 cover_custom.jpg 后 _image_cover_path 能从 cover_source 再生成
            custom_jpg = Path(sess.extra["cover_custom_path"])
            assert custom_jpg.is_file(), custom_jpg
            custom_jpg.unlink()
            rebuilt = mod._image_cover_path(sess, work_root / "sidcov1")
            assert rebuilt and Path(rebuilt).is_file(), "删 cover_custom.jpg 后回退重归一化失败"

            mod.discard_session("sidcov1")
            assert not (work_root / "sidcov1").exists(), "discard_session 后封面源图随会话目录一起清理"


def case_web_build_passes_azw3_flag_to_outputs_for() -> None:
    mod = _load_web_api()
    with tempfile.TemporaryDirectory(prefix="huoban-web-azw3-") as td:
        work_root = Path(td) / "work"
        work_root.mkdir()
        upload = Path(td) / "up.bin"
        upload.write_bytes(SAMPLE_TEXT.encode("utf-8"))
        with _work_redirect_ctx(mod, work_root):
            imp = json.loads(mod.dispatch("import_file", json.dumps({
                "uploadPath": str(upload), "name": "书.txt", "sessionId": "azw3s1",
            })))
            assert imp.get("ok") is True, imp.get("error")

            # format='epub' 偏好档 + ④ 页 azw3 勾=True → 应同时产出 epub 与 azw3
            both = json.loads(mod.dispatch("build", json.dumps({
                "sessionId": "azw3s1", "format": "epub", "modified": "2026-12-19T00:00:00Z",
                "fonts": False, "azw3": True,
            })))
            assert both.get("ok") is True, both.get("error")
            kinds = [p.get("kind") for p in both["result"].get("products", [])]
            assert kinds == ["epub", "azw3"], f"format=epub, azw3=True 应出 epub+azw3，实际 {kinds}"
            names = sorted(p.get("filename", "") for p in both["result"]["products"])
            assert names[0].endswith(".azw3") and names[1].endswith(".epub"), names

            # format='epub+azw3' 偏好档 + azw3 勾=False → 只出 epub
            only_epub = json.loads(mod.dispatch("build", json.dumps({
                "sessionId": "azw3s1", "format": "epub+azw3", "modified": "2026-12-19T00:00:00Z",
                "fonts": False, "azw3": False,
            })))
            assert only_epub.get("ok") is True, only_epub.get("error")
            kinds2 = [p.get("kind") for p in only_epub["result"].get("products", [])]
            assert kinds2 == ["epub"], f"format=epub+azw3, azw3=False 应只出 epub，实际 {kinds2}"


# ---------------------------------------------------------------------------
# Node vm 驱动脚本（写到临时目录执行，不落额外测试资产文件）
# ---------------------------------------------------------------------------

_BOOT_PRELUDE = r"""
const fs = require('fs');
const vm = require('vm');
const nodeCrypto = require('crypto');
const bootPath = process.argv[2];
const cfgOverride = JSON.parse(process.argv[3] || '{}');

function assert(cond, msg) {
  if (!cond) throw new Error(msg || 'assertion failed');
}
async function flush(n = 12) {
  for (let i = 0; i < n; i++) await new Promise((resolve) => setImmediate(resolve));
}

let fakeNow = 1700000000000;
let timerSeq = 0;
const timers = new Map();
function fakeSetTimeout(fn, ms) {
  const id = ++timerSeq;
  timers.set(id, { at: fakeNow + (Number(ms) || 0), fn: fn });
  return id;
}
function fakeClearTimeout(id) { timers.delete(id); }
function advanceTimers(ms) {
  const target = fakeNow + ms;
  for (let guard = 0; guard < 1000; guard++) {
    let pickId = null, pick = null;
    for (const [id, t] of timers) {
      if (t.at <= target && (!pick || t.at < pick.at || (t.at === pick.at && id < pickId))) {
        pick = t; pickId = id;
      }
    }
    if (!pick) break;
    timers.delete(pickId);
    fakeNow = pick.at;
    pick.fn();
  }
  fakeNow = target;
}

const workers = [];
class FakeWorker {
  constructor(url, opts) {
    this.url = url; this.opts = opts; this.sent = []; this.terminated = false;
    this.onmessage = null; this.onerror = null; this.onmessageerror = null;
    workers.push(this);
  }
  postMessage(msg) { this.sent.push(msg); }
  terminate() { this.terminated = true; }
  emit(data) { if (this.onmessage) this.onmessage({ data: data }); }
  requests(method) { return this.sent.filter((m) => m && m.v === 1 && m.method === method); }
}

const domState = { appended: [], autoPickFile: null };
function makeEl(tag) {
  const listeners = {};
  const el = {
    tagName: String(tag || '').toUpperCase(), type: '', accept: '', id: '', style: {}, files: [],
    attrs: {}, clicked: false, removed: false,
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener(ev, fn) { (listeners[ev] || (listeners[ev] = [])).push(fn); },
    removeEventListener(ev, fn) {
      const arr = listeners[ev] || [];
      const idx = arr.indexOf(fn);
      if (idx >= 0) arr.splice(idx, 1);
    },
    remove() { this.removed = true; },
    click() {
      this.clicked = true;
      if (tag === 'input' && domState.autoPickFile) {
        const f = domState.autoPickFile;
        this.files = [f];
        (listeners.change || []).slice().forEach((fn) => fn({}));
      }
    },
    __emit(ev) { (listeners[ev] || []).slice().forEach((fn) => fn({})); },
  };
  return el;
}

const winListeners = {};
const storage = new Map();
const window = {
  HUOBAN_WEB_CONFIG: cfgOverride,
  localStorage: {
    getItem(k) { return storage.has(k) ? storage.get(k) : null; },
    setItem(k, v) { storage.set(String(k), String(v)); },
  },
  addEventListener(ev, fn) { (winListeners[ev] || (winListeners[ev] = [])).push(fn); },
  removeEventListener(ev, fn) {
    const arr = winListeners[ev] || [];
    const idx = arr.indexOf(fn);
    if (idx >= 0) arr.splice(idx, 1);
  },
  dispatchEvent() {},
  open() {},
};
const document = {
  readyState: 'complete',
  addEventListener() {},
  body: {
    appendChild(el) { domState.appended.push(el); return el; },
    removeChild(el) { el.removed = true; },
  },
  documentElement: null,
  createElement(tag) { return makeEl(tag); },
};

const sandbox = {
  window, document,
  location: { href: 'https://example.test/index.html' },
  navigator: { onLine: true },
  URL: URL,
  Worker: FakeWorker,
  setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout,
  performance: { now: () => fakeNow },
  crypto: nodeCrypto.webcrypto,
  console, Promise, Map, Set, ArrayBuffer, Uint8Array, Blob, JSON, Object, Number, String, Boolean, Math, Date, RegExp, Error, TypeError, isFinite,
  Event: function (t) { this.type = t; },
  CustomEvent: function (t, o) { this.type = t; this.detail = o && o.detail; },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
};
sandbox.URL = URL;
sandbox.URL.createObjectURL = function () { return 'blob:mock'; };
sandbox.URL.revokeObjectURL = function () {};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(bootPath, 'utf8'), sandbox, { filename: bootPath });
const api = window.pywebview.api;
// 清掉启动排入的后台预热定时器，保证用例只观察自己触发的定时器与 RPC
timers.clear();
"""


def _run_node_js(script: str, args: list[str]) -> None:
    node = _resolve_node()
    with tempfile.TemporaryDirectory(prefix="huoban-web-node-") as td:
        js_path = Path(td) / "driver.js"
        js_path.write_bytes(script.encode("utf-8"))
        proc = subprocess.run(
            [node, str(js_path), *[str(a) for a in args]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            env={**os.environ},
        )
        if proc.returncode != 0:
            raise AssertionError(f"node 用例失败 (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}")


def case_web_boot_pick_file_accept_and_last_modified() -> None:
    js = _BOOT_PRELUDE + r"""
(async function () {
  const lmMs = Date.UTC(2024, 0, 2, 3, 4, 5, 678); // 2024-01-02T03:04:05Z（桌面 _modified_from 不带毫秒）
  const content = new TextEncoder().encode('第一章 标题\n\n正文一段。\n');
  const mockFile = {
    name: '稿子.text', lastModified: lmMs,
    arrayBuffer: async () => content.buffer.slice(content.byteOffset, content.byteOffset + content.byteLength),
  };
  domState.autoPickFile = mockFile;
  const pickPromise = api.pick_file();
  const inputEl = domState.appended.find((e) => e.tagName === 'INPUT' && e.id === 'huoban-web-file-input');
  assert(inputEl, 'pick_file 没有插入 input');
  for (const ext of ['.txt', '.text', '.epub']) {
    assert(inputEl.accept.split(',').map((s) => s.trim()).indexOf(ext) >= 0, 'accept 缺后缀 ' + ext + '：' + inputEl.accept);
  }
  const picked = await pickPromise;
  assert(picked.paths && picked.paths.length === 1 && !picked.error, JSON.stringify(picked));
  assert(picked.name === '稿子.text', JSON.stringify(picked));

  const imp = await api.import_file(picked.token);
  assert(imp.job_id && !imp.error, JSON.stringify(imp));
  const w = workers[0];
  for (let i = 0; i < 20 && !w.requests('import_file').length; i++) await flush(2);
  const impReq = w.requests('import_file')[0];
  assert(impReq, 'worker 未收到 import_file');
  w.emit({ v: 1, id: impReq.id, ok: true, result: { sessionId: impReq.params.sessionId, kind: 'txt', summary: {} } });
  await flush();
  const jp = await api.job_poll(imp.job_id);
  assert(jp.done === true, JSON.stringify(jp));

  const b1 = await api.build(imp.job_id, {});
  assert(b1.job_id && !b1.error, JSON.stringify(b1));
  for (let i = 0; i < 20 && !w.requests('build').length; i++) await flush(2);
  const bReq1 = w.requests('build')[0];
  assert(bReq1, 'worker 未收到 build');
  assert(bReq1.params.modified === '2024-01-02T03:04:05Z',
    'modified 应来自 File.lastModified 且格式对齐桌面（无毫秒）：' + bReq1.params.modified);
  w.emit({ v: 1, id: bReq1.id, ok: true, result: { sessionId: impReq.params.sessionId, product: { kind: 'epub', data: new ArrayBuffer(8) } } });
  await flush();

  // 未提供 lastModified 时才回退默认时间
  const plainBuf = new TextEncoder().encode('x').buffer;
  const tok2 = window.HuobanWeb.registerFile(plainBuf, { name: 'b.txt' });
  const imp2 = await api.import_file(tok2);
  for (let i = 0; i < 20 && w.requests('import_file').length < 2; i++) await flush(2);
  const impReq2 = w.requests('import_file')[1];
  w.emit({ v: 1, id: impReq2.id, ok: true, result: { sessionId: impReq2.params.sessionId, kind: 'txt' } });
  await flush();
  await api.build(imp2.job_id, {});
  for (let i = 0; i < 20 && w.requests('build').length < 2; i++) await flush(2);
  const bReq2 = w.requests('build')[1];
  assert(bReq2 && bReq2.params.modified === '2026-12-19T00:00:00Z', JSON.stringify(bReq2 && bReq2.params));
  w.emit({ v: 1, id: bReq2.id, ok: true, result: { sessionId: impReq2.params.sessionId, product: { kind: 'epub' } } });
  console.log('ok boot pick_file accept & modified');
  process.exit(0);
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""
    _run_node_js(js, [ROOT / "web" / "boot.js", "{}"])


def case_web_boot_discard_releases_cached_bytes() -> None:
    js = _BOOT_PRELUDE + r"""
(async function () {
  const bytes = new TextEncoder().encode('第一章 标题\n\n正文一段。\n');
  const token = window.HuobanWeb.registerFile(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), { name: 'a.txt' });
  const filesBeforeImport = window.HuobanWeb.getStatus().fileCount;
  assert(filesBeforeImport === 1, '注册后文件表计数不对：' + filesBeforeImport);

  const imp = await api.import_file(token);
  assert(imp.job_id, JSON.stringify(imp));
  const w = workers[0];
  for (let i = 0; i < 20 && !w.requests('import_file').length; i++) await flush(2);
  const impReq = w.requests('import_file')[0];
  const sid = impReq.params.sessionId;
  w.emit({ v: 1, id: impReq.id, ok: true, result: { sessionId: sid, kind: 'txt', title: '书' } });
  await flush();
  assert((await api.job_poll(imp.job_id)).done === true, '导入未完成');

  const big1 = new ArrayBuffer(1024 * 256);
  const big2 = new ArrayBuffer(1024 * 128);
  const b = await api.build(imp.job_id, {});
  for (let i = 0; i < 20 && !w.requests('build').length; i++) await flush(2);
  const bReq = w.requests('build')[0];
  w.emit({ v: 1, id: bReq.id, ok: true, result: {
    sessionId: sid, format: 'epub',
    product: { kind: 'epub', filename: '书.epub', data: big1 },
    products: [{ kind: 'epub', filename: '书.epub', data: big2 }],
  } });
  await flush();
  assert((await api.job_poll(b.job_id)).done === true, '构建未完成');
  const dlBefore = await api.download(b.job_id);
  assert(dlBefore.ok === true, '构建完成时应可下载：' + JSON.stringify(dlBefore));

  // 另一个会话的文件不应被本次 discard 误清
  const otherToken = window.HuobanWeb.registerFile(new ArrayBuffer(64), { name: 'other.txt' });

  const discardPromise = api.discard(imp.job_id);
  for (let i = 0; i < 20 && !w.requests('discard_session').length; i++) await flush(2);
  const dReq = w.requests('discard_session')[0];
  assert(dReq && dReq.params.sessionId === sid, '未向 worker 发 discard_session：' + JSON.stringify(w.sent));
  w.emit({ v: 1, id: dReq.id, ok: true, result: { ok: true, sessionId: sid, discarded: true } });
  const dRes = await discardPromise;
  assert(dRes && dRes.ok === true, JSON.stringify(dRes));

  const st = window.HuobanWeb.getStatus();
  assert(st.fileCount <= 1, 'discard 后关联的 state.files 字节令牌未释放：fileCount=' + st.fileCount);

  // 被 discard 会话的旧令牌不再能拿来导入（本地字节引用已释放）
  const reuse = await api.import_file(token);
  assert(reuse.error && reuse.error_code === 'unknown_file', '已 discard 的令牌应失效：' + JSON.stringify(reuse));

  // 前端 job 元信息保留（job_poll 不返回 unknown_job），但大字节 payload 已释放
  const jpAfter = await api.job_poll(b.job_id);
  assert(!jpAfter.unknown_job && jpAfter.state === 'done', 'job 元信息被破坏导致 UI 报错：' + JSON.stringify(jpAfter));
  if (jpAfter.payload) {
    const pd = jpAfter.payload.product && jpAfter.payload.product.data;
    assert(!pd || !pd.byteLength, 'job.payload.product.data 大字节引用未释放');
    const list = jpAfter.payload.products || [];
    for (const item of list) assert(!item.data || !item.data.byteLength, 'products[].data 大字节引用未释放');
  }
  const dlAfter = await api.download(b.job_id);
  assert(dlAfter.ok === false, '缓存字节释放后不应还能下载旧大产物');

  // 另一个会话的令牌仍可使用（未被误伤）
  const impOther = await api.import_file(otherToken);
  assert(impOther.job_id && !impOther.error, '其他会话的令牌被误删：' + JSON.stringify(impOther));

  // 连续多次选新文件后，非活动引用的历史文件令牌不应无界增长
  for (let i = 0; i < 40; i++) {
    window.HuobanWeb.registerFile(new ArrayBuffer(32), { name: 'batch-' + i + '.txt' });
  }
  const stAfterBatch = window.HuobanWeb.getStatus();
  assert(stAfterBatch.fileCount < 32, '连续选新文件后 state.files 无界增长：' + stAfterBatch.fileCount);
  console.log('ok boot discard cache release');
  process.exit(0);
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""
    _run_node_js(js, [ROOT / "web" / "boot.js", "{}"])


def case_web_boot_rpc_timeout_and_stale_worker_isolation() -> None:
    js = _BOOT_PRELUDE + r"""
(async function () {
  // 1) RPC 超时：worker 永不回包时按配置超时 reject，且 pending 与 timer 都清空
  let settled1 = false;
  let res1 = null;
  api.info().then((v) => { settled1 = true; res1 = { resolved: v }; }, (e) => { settled1 = true; res1 = { rejected: e }; });
  assert(workers.length === 1, '应只启动一个 worker');
  const w1 = workers[0];
  assert(w1.requests('info').length === 1, '应向 w1 发出 info 请求');
  assert(window.HuobanWeb.getStatus().pendingCount === 1, 'pending 计数应为 1');
  advanceTimers(4000);
  await flush();
  assert(settled1 === true, 'RPC 在超时后仍未落定（Promise 永久悬挂）');
  assert(res1.rejected || (res1.resolved && res1.resolved.error), '超时应失败而非成功：' + JSON.stringify(res1));
  const errObj = res1.rejected || res1.resolved;
  const code = res1.rejected ? (res1.rejected.code || '') : (res1.resolved.error_code || '');
  assert(code === 'rpc_timeout' || /超时|timeout/i.test(String(errObj.message || errObj.error || '')), '超时错误码/文案不清：' + JSON.stringify(errObj));
  assert(window.HuobanWeb.getStatus().pendingCount === 0, '超时后 pending 表未清理');
  assert(timers.size === 0, '超时/落定后定时器未 clearTimeout，残留：' + timers.size);

  // 正常回包路径也不残留定时器
  const pOk = api.info();
  await flush();
  const okReq = w1.requests('info').slice(-1)[0];
  w1.emit({ v: 1, id: okReq.id, ok: true, result: { apiVersion: 1, huobanVersion: '9.9.9' } });
  const okRes = await pOk;
  assert(okRes.huobanVersion === '9.9.9', '正常 info RPC 回包未生效：' + JSON.stringify(okRes));
  assert(timers.size === 0, '正常完成后 RPC 定时器未 clearTimeout：' + timers.size);

  // 2) 旧 worker 实例的 onerror / onmessageerror / ready / progress / 回包不得污染新 worker
  w1.onerror({ message: 'current worker crash', preventDefault() {} }); // 当前实例出错 → 置空 state.worker
  assert(!window.HuobanWeb.getStatus().hasWorker, '当前 worker 报错后应置空');
  let w2InfoSettled = false;
  let w2InfoRes = null;
  const w2InfoP = api.info().then((v) => { w2InfoSettled = true; w2InfoRes = v; });
  assert(workers.length === 2, '应已惰性重建新 worker w2');
  const w2 = workers[1];
  await flush();
  const w2Req = w2.requests('info')[0];
  assert(w2Req, 'w2 未收到 info 请求');

  // 旧 w1 迟到的各类事件与伪造同 id 回包
  const epochBefore = window.HuobanWeb.getStatus().workerEpoch;
  w1.emit({ v: 1, event: 'ready', info: { staleReady: true } });
  w1.emit({ v: 1, event: 'progress', stage: 'build', stageIndex: 3, id: 8888 });
  w1.onerror({ message: 'late crash from old w1', preventDefault() {} });
  w1.onmessageerror({});
  w1.emit({ v: 1, id: w2Req.id, ok: true, result: { apiVersion: 999, stale: true } });
  await flush();

  assert(!w2InfoSettled, '旧 worker 的消息误 resolve/reject 了 w2 的在飞 Promise：' + JSON.stringify(w2InfoRes));
  assert(window.HuobanWeb.getStatus().pendingCount === 1, 'w2 pending 请求被旧 worker 误清理');
  const st = window.HuobanWeb.getStatus();
  assert(st.hasWorker === true && st.workerEpoch === epochBefore, 'state.worker 被旧 worker 事件改动：' + JSON.stringify(st));
  assert(!st.readyInfo || st.readyInfo.staleReady !== true, '旧 worker ready 事件污染了 readyInfo');
  assert(!st.lastProgress || st.lastProgress.id !== 8888, '旧 worker progress 事件污染了 lastProgress');
  assert(!st.lastError || st.lastError.message !== 'late crash from old w1', '旧 worker onerror 污染了 lastError');
  assert(!w2.terminated, '旧 worker 事件导致新 worker w2 被 terminate');

  w2.emit({ v: 1, id: w2Req.id, ok: true, result: { apiVersion: 2, huobanVersion: 'from-w2' } });
  await w2InfoP;
  assert(w2InfoRes.huobanVersion === 'from-w2' && w2InfoRes.apiVersion === 2, 'w2 正常回包失败：' + JSON.stringify(w2InfoRes));
  assert(timers.size === 0, 'w2 RPC 完成后定时器未清理');
  console.log('ok boot rpc timeout & stale worker isolation');
  process.exit(0);
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""
    _run_node_js(js, [ROOT / "web" / "boot.js", '{"rpcTimeoutMs": 4000}'])


_WORKER_PRELUDE = r"""
const fs = require('fs');
const vm = require('vm');
const workerPath = process.argv[2];
function assert(cond, msg) { if (!cond) throw new Error(msg || 'assertion failed'); }
async function flush(n = 12) { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); }

let fakeNow = 1000;
let timerSeq = 0;
const timers = new Map();
function fakeSetTimeout(fn, ms) {
  const id = ++timerSeq;
  timers.set(id, { at: fakeNow + (Number(ms) || 0), fn: fn });
  return id;
}
function fakeClearTimeout(id) { timers.delete(id); }
function advanceTimers(ms) {
  const target = fakeNow + ms;
  for (let guard = 0; guard < 1000; guard++) {
    let pickId = null, pick = null;
    for (const [id, t] of timers) {
      if (t.at <= target && (!pick || t.at < pick.at || (t.at === pick.at && id < pickId))) {
        pick = t; pickId = id;
      }
    }
    if (!pick) break;
    timers.delete(pickId);
    fakeNow = pick.at;
    pick.fn();
  }
  fakeNow = target;
}

const posted = [];
const sandbox = {
  location: { href: 'https://example.test/web/worker.js?pyodideBase=/pyodide/&manifestUrl=/web/manifest.json' },
  postMessage(msg) { posted.push(msg); },
  setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout,
  crypto: require('crypto').webcrypto,
  indexedDB: undefined,
  console, Promise, Map, ArrayBuffer, Uint8Array, JSON, Object, Number, String, Boolean, Math, Date, RegExp, Error, URL, atob: (s) => Buffer.from(s, 'base64').toString('binary'), btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
};
sandbox.self = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(workerPath, 'utf8'), sandbox, { filename: workerPath });
"""


def case_web_worker_serial_queue_and_internal_bridge() -> None:
    js = _WORKER_PRELUDE + r"""
(async function () {
  // 真实 handleRequest 的 info 分支（无需 Pyodide）经队列也能正常应答
  vm.runInContext('engineInfo = { apiVersion: 1, phase: "test" }; readyPromise = Promise.resolve(engineInfo);', sandbox);
  sandbox.onmessage({ data: { v: 1, id: 10, method: 'info', params: {} } });
  await flush();
  const r10 = posted.find((m) => m.id === 10);
  assert(r10 && r10.ok === true && r10.result.apiVersion === 1, '真实 handleRequest(info) 未正常应答：' + JSON.stringify(r10));

  // 队列与内部桥防死锁：第一个 RPC 等 internalCall 回包时，第二个普通 RPC 不得并发插入
  sandbox.__order = [];
  vm.runInContext(`
    handleRequest = async function (msg) {
      if (msg.id === 101) {
        globalThis.__order.push('start1');
        var w = await internalCall('measure_text', { requests: [['字', 12, 400, 'serif']] });
        globalThis.__order.push('got:' + w[0]);
        respond(msg.id, { part: 1 });
        globalThis.__order.push('end1');
        return;
      }
      if (msg.id === 102) {
        globalThis.__order.push('start2');
        respond(msg.id, { part: 2 });
        globalThis.__order.push('end2');
        return;
      }
      respondError(msg.id, { code: 'unknown_method', message: 'unexpected', detail: '' });
    };
  `, sandbox);

  sandbox.onmessage({ data: { v: 1, id: 101, method: 'first_slow', params: {} } });
  await flush();
  assert(sandbox.__order.join(',') === 'start1', '首个请求未开始：' + sandbox.__order.join(','));
  const internalMsg = posted.find((m) => m.event === 'internal');
  assert(internalMsg && typeof internalMsg.callId === 'number', '未向主线程发出 internalCall 请求：' + JSON.stringify(posted));

  sandbox.onmessage({ data: { v: 1, id: 102, method: 'second_normal', params: {} } });
  await flush();
  assert(sandbox.__order.indexOf('start2') < 0,
    '前一个 RPC 尚未完成时第二个 RPC 已并发开始执行（违反串行契约）：' + sandbox.__order.join(','));
  assert(!posted.some((m) => m.id === 102), '第二个 RPC 不应提前 respond');

  // 内部桥回包绝不进入 RPC 排队队列，直接 resolve 在飞的 internalCall
  sandbox.onmessage({ data: { v: 1, internal_result: true, callId: internalMsg.callId, ok: true, result: ['W42'] } });
  await flush(20);
  assert(sandbox.__order.join(',') === 'start1,got:W42,end1,start2,end2',
    '内部桥回包未直接路由或串行顺序错乱：' + sandbox.__order.join(','));
  const r101 = posted.find((m) => m.id === 101);
  const r102 = posted.find((m) => m.id === 102);
  assert(r101 && r101.ok && r101.result.part === 1, '第一个 RPC 结果不对：' + JSON.stringify(r101));
  assert(r102 && r102.ok && r102.result.part === 2, '第二个 RPC 结果不对：' + JSON.stringify(r102));
  console.log('ok worker serial queue & internal bridge');
  process.exit(0);
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""
    _run_node_js(js, [ROOT / "web" / "worker.js"])


def case_web_worker_internal_call_timeout() -> None:
    js = _WORKER_PRELUDE + r"""
(async function () {
  vm.runInContext(`
    globalThis.__icState = 'pending';
    internalCall('measure_text', { requests: [['a', 12, 400, 'serif']] }).then(
      function (v) { globalThis.__icState = 'ok'; },
      function (e) { globalThis.__icState = 'err:' + String((e && e.code) || e); }
    );
  `, sandbox);
  advanceTimers(120000); // 内部桥无回包时默认 60s 超时（即便实现给 120s 也不超过 120s；给 200s 再推一次保险）
  advanceTimers(200000);
  await flush();
  const state = vm.runInContext('globalThis.__icState', sandbox);
  assert(state.indexOf('err:') === 0, 'internalCall 永不回包时未超时 reject：state=' + state);
  const size = vm.runInContext('internalPending.size', sandbox);
  assert(size === 0, 'internalCall 超时后 internalPending 未清理：' + size);
  assert(timers.size === 0, 'internalCall 超时后定时器未清理：' + timers.size);
  console.log('ok worker internalCall timeout');
  process.exit(0);
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""
    _run_node_js(js, [ROOT / "web" / "worker.js"])


def case_web_apply_adjust_commits_adjust_only_on_success() -> None:
    mod = _load_web_api()
    with tempfile.TemporaryDirectory(prefix="huoban-web-adj-") as td:
        base = Path(td)
        work_root = base / "work"
        work_root.mkdir()
        upload = base / "book.txt"
        upload.write_bytes(SAMPLE_TEXT.encode("utf-8"))

        with _work_redirect_ctx(mod, work_root):
            imported = json.loads(mod.dispatch("import_file", json.dumps({
                "uploadPath": str(upload), "name": "book.txt", "sessionId": "caseadjust1",
            })))
            assert imported.get("ok") is True, imported
            sid = "caseadjust1"
            sess = mod._SESSIONS[sid]
            old_adjust = sess.adjust
            old_result = sess.result

            with mock.patch.object(mod.clean_mod, "clean_bytes", side_effect=RuntimeError("模拟重洗失败")):
                failed = json.loads(mod.dispatch("apply_adjust", json.dumps({
                    "sessionId": sid, "adjust": {"protect_lines": [3, 4, 5]},
                })))
            assert failed.get("ok") is False, failed
            assert sess.adjust is old_adjust or sess.adjust == old_adjust, (
                f"重洗失败却把 session.adjust 改成了新值：{sess.adjust}"
            )
            assert sess.result is old_result, "重洗失败却把 session.result 替换/清空了"

            # 成功后新 adjust 与 result 一起生效
            ok_res = json.loads(mod.dispatch("apply_adjust", json.dumps({
                "sessionId": sid, "adjust": {"protect_lines": [3]},
            })))
            assert ok_res.get("ok") is True, ok_res
            assert sess.adjust == {"protect_lines": [3]}, sess.adjust


def case_cover_canvas_single_png_encode() -> None:
    js = r"""
const fs = require('fs');
const vm = require('vm');
const ccPath = process.argv[2];
function assert(cond, msg) { if (!cond) throw new Error(msg || 'assertion failed'); }

let toBlobCalls = 0, toDataUrlCalls = 0, canvasHasToBlob = true;
const blobBytes = Buffer.from('single-encoded-png-payload');
const canvas = {
  width: 0, height: 0,
  getContext() {
    return {
      drawImage() {}, fillText() {}, measureText() { return { width: 12 }; },
      font: '', fillStyle: '', textBaseline: '', textAlign: '',
    };
  },
  toDataURL() {
    toDataUrlCalls += 1;
    return 'data:image/png;base64,' + blobBytes.toString('base64');
  },
};
Object.defineProperty(canvas, 'toBlob', {
  get() {
    if (!canvasHasToBlob) return undefined;
    return (cb, mime) => {
      toBlobCalls += 1;
      cb({ arrayBuffer: async () => blobBytes.buffer.slice(blobBytes.byteOffset, blobBytes.byteOffset + blobBytes.byteLength) });
    };
  },
});

const sandbox = {
  document: { createElement: (t) => canvas },
  Image: function () {
    this.naturalWidth = 600; this.naturalHeight = 800;
  },
  URL, Blob: globalThis.Blob, Map, Promise, Uint8Array, ArrayBuffer, Number, String, Math, Object, Array,
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
};
sandbox.Image.prototype = {};
Object.defineProperty(sandbox.Image.prototype, 'src', {
  set(v) { this._src = v; queueMicrotask(() => this.onload && this.onload()); },
  get() { return this._src; },
});
sandbox.window = sandbox;
sandbox.self = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(ccPath, 'utf8'), sandbox, { filename: ccPath });

(async function () {
  const cc = sandbox.HuobanCoverCanvas;
  const out1 = await cc.composeCoverText('data:image/png;base64,AAAA', [{ kind: 'h', text: '题', x: 10, y: 20, size: 20 }], 600, 800);
  assert(toBlobCalls === 1, 'toBlob 路径应走一次：' + toBlobCalls);
  assert(toDataUrlCalls === 0, '已有 toBlob 时不应再调 toDataURL 重复编码 PNG：toDataURL=' + toDataUrlCalls);
  assert(out1.bytes && out1.bytes.length === blobBytes.length, 'bytes 缺失或长度不对');
  const decoded1 = Buffer.from(out1.dataUrl.split(',')[1], 'base64');
  assert(decoded1.equals(Buffer.from(out1.bytes)), 'dataUrl 与 bytes 字节不一致');

  canvasHasToBlob = false;
  const out2 = await cc.composeCoverText('data:image/png;base64,AAAA', [{ kind: 'h', text: '题', x: 10, y: 20, size: 20 }], 600, 800);
  assert(toDataUrlCalls === 1, '无 toBlob 回退路径应只调一次 toDataURL：' + toDataUrlCalls);
  assert(Buffer.from(out2.dataUrl.split(',')[1], 'base64').equals(Buffer.from(out2.bytes)), '回退路径 bytes 与 dataUrl 不一致');
  console.log('ok cover_canvas single png encode');
  process.exit(0);
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""
    _run_node_js(js, [ROOT / "web" / "cover_canvas.js"])


_CASES = [
    case_web_import_rejects_bad_suffix_empty_and_oversize,
    case_web_discard_session_removes_memfs_and_blocks_traversal,
    case_web_pick_cover_keeps_source_after_upload_cleanup,
    case_web_build_passes_azw3_flag_to_outputs_for,
    case_web_boot_pick_file_accept_and_last_modified,
    case_web_boot_discard_releases_cached_bytes,
    case_web_boot_rpc_timeout_and_stale_worker_isolation,
    case_web_worker_serial_queue_and_internal_bridge,
    case_web_worker_internal_call_timeout,
    case_cover_canvas_single_png_encode,
    case_web_apply_adjust_commits_adjust_only_on_success,
]


def main() -> int:
    failed = 0
    skipped = 0
    for case in _CASES:
        try:
            case()
        except _SkippedCase as exc:
            skipped += 1
            print(f"SKIP {case.__name__}: {exc}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    passed = total - failed - skipped
    print(f"\n{passed}/{total} passed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
