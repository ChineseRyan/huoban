# -*- coding: utf-8 -*-
"""网页端 Pyodide 内的薄会话层（阶段 1B：复核数据链路 + EPUB 导入）。

只调用 stock huoban 引擎与 gui 纯函数（gui.review / gui.api 的摘要、告警、复核、封面无关部分）：
  - TXT：clean.clean_bytes(raw, source=..., adjust=...) -> CleanResult；
  - EPUB：huoban.epubread.read_epub_with_report(path, image_dir=...) -> EpubImport；
  - 复核：gui.review._review_payload / review_more_page / review_detail_page（会话用本文件的 shim）；
  - 打包：huoban.epub.build_epub(book, modified=..., fonts=False)（无封面、阶段 1B 范围）。
不复制引擎判定、不 print；失败返回 {"ok": false, "error": {code,message,detail,...}}。
会话保存在本 worker 的 Python 内存里，worker 终止即消失（不跨刷新恢复）。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import traceback
from pathlib import Path

from huoban import clean as clean_mod
from huoban import model as model_mod
from gui import api as gapi
from gui import review as review_mod
from gui.jobs import Api as DesktopApi

MODIFIED_DEFAULT = "2026-12-19T00:00:00Z"
_WORK_ROOT = Path("/work")
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SESSIONS = {}
_SEQ = {"session": 0}


def _ok(result):
    return {"ok": True, "result": result}


def _err(code, message, detail="", *, error_title="", can_continue=False):
    err = {"code": str(code), "message": str(message), "detail": str(detail or "")}
    if error_title:
        err["error_title"] = str(error_title)
    if can_continue:
        err["can_continue"] = True
    return {"ok": False, "error": err}


def _ms(t0, t1):
    return round((t1 - t0) * 1000.0, 1)


_STAGE_INDEX = {"read": 0, "clean": 1, "tree": 2, "build": 3}


def _emit_stage(key: str) -> None:
    """手机档处理中页的四阶段打点（0 读入原稿 / 1 清洗原文 / 2 切分章节 / 3 整理成书）。

    worker 在 Pyodide 里把 JS 回调挂到 builtins._WEB_STAGE_CB；这里只上报真实边界，
    回调缺失/异常绝不影响引擎本身（阶段只给界面点亮用）。"""
    try:
        import builtins

        cb = getattr(builtins, "_WEB_STAGE_CB", None)
        if cb is not None:
            cb(str(key))
    except Exception:  # noqa: BLE001
        pass


def _safe_name(raw, fallback="book.txt"):
    s = str(raw or "").replace("\\", "/").split("/")[-1].strip()
    s = "".join(ch if (ch.isprintable() and ch not in '<>:"/\\|?*\x00') else "_" for ch in s)
    s = s.strip(". ")
    return s or fallback


def _claim_session_id(raw):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", str(raw or ""))[:40]
    if not sid or sid in _SESSIONS:
        while True:
            _SEQ["session"] += 1
            cand = "s%d" % _SEQ["session"]
            if cand not in _SESSIONS:
                return cand
    return sid


class _WebSession:
    """供 gui.review 纯函数鸭子类型的会话对象（结果/调整/缓存/原文路径）。"""

    def __init__(self, sid, kind, name, logical_source, raw_path, raw_bytes):
        self.session_id = sid
        self.kind = kind                    # "txt" | "epub"
        self.name = name
        self.logical_source = logical_source
        # gui.review._source_lines 用 Path(session.source).read_bytes() 读原文；
        # source 指 MEMFS 中保存的原始字节路径，不指逻辑 /books/... 用于 identifier 的名字。
        self.source = raw_path
        self.raw_path = raw_path
        self.bytes = len(raw_bytes)
        self.sha256 = hashlib.sha256(raw_bytes).hexdigest()
        self.result = None                  # TXT: CleanResult / EPUB: EpubImport
        self.adjust = None
        self.extra = {}
        self.work = _WORK_ROOT / sid
        self.outdir = self.work / "out"
        self.images_dir = None
        self.state = "idle"


def _read_raw(sess):
    with open(sess.raw_path, "rb") as fh:
        return fh.read()


def _file_info(sess):
    return {"name": sess.name, "source": sess.logical_source, "bytes": sess.bytes, "sha256": sess.sha256}


def _summary_block(book, warning_texts, warning_items):
    stats = model_mod.stats(book)
    return {
        "title": str(book.title or ""),
        "author": str(book.author or ""),
        "encoding": str(book.encoding or ""),
        "chapters": len(book.chapters),
        "paragraphs": int(stats.get("paragraphs", 0)),
        "chars": int(stats.get("chars", 0)),
        "stats": stats,
        "chapterTitles": [str(ch.title or "") for ch in book.chapters],
        "warnings": len(warning_texts),
        "warningTexts": warning_texts[:10],
        "warningItems": warning_items,
        "treeChapters": len(book.chapters),
        "treeVersion": str(getattr(model_mod, "SCHEMA_VERSION", "2")),
    }


def _txt_payload(sess, result, timings):
    book = result.book
    report = result.report or {}
    desktop = gapi._summary(report, outdir=sess.outdir, report_dir=sess.work)
    warning_texts = [str(w) for w in (report.get("warnings") or [])]
    raw_items = report.get("warning_items") or []
    warning_items = []
    for it in raw_items[:20]:
        if isinstance(it, dict):
            warning_items.append({
                "code": str(it.get("code", "")),
                "level": str(it.get("level", "")),
                "count": it.get("count"),
            })
        else:
            warning_items.append({"text": str(it)})
    file_info = _file_info(sess)
    payload = {
        "sessionId": sess.session_id,
        "kind": "txt",
        # 1A 兼容字段：file 是对象；桌面 gui.api._summary 的 file 字符串放在 sourcePath。
        "file": file_info,
        "fileInfo": dict(file_info),
        "sourcePath": desktop.get("file", ""),
        "name": desktop.get("name", sess.name),
        "summary": _summary_block(book, warning_texts, warning_items),
        "timings": timings,
        "meta": gapi._book_meta(book),
        "glyphs": gapi._book_glyphs(book),
    }
    for key, value in desktop.items():
        if key in ("file", "name"):
            continue
        payload[key] = value
    payload["name"] = desktop.get("name", sess.name)
    return payload


_UNSET_ADJUST = object()


def _run_txt(sess, adjust=_UNSET_ADJUST):
    """重跑 TXT 清洗（含 adjust / force_one_line）；成功后原子提交 result 与 adjust 并返回 payload。"""
    eff_adjust = sess.adjust if adjust is _UNSET_ADJUST else adjust
    try:
        raw = _read_raw(sess)
        t0 = time.perf_counter()
        _emit_stage("clean")
        res = clean_mod.clean_bytes(raw, source=sess.logical_source, adjust=eff_adjust)
        t1 = time.perf_counter()
        if not sess.extra.get("force_one_line") and DesktopApi._is_one_line_book(res.book, res.report):
            return None, _err(
                "one_line_book",
                "整本书几乎都糊在一两个超长行里 —— 原文很可能压根没有换行，段落是网页排版时硬折出来的。\n\n"
                "这种情况不做自动分段：在没有换行的文本上猜句子边界，等于替你改写正文，猜错了没法还原。\n\n"
                "建议回原文把换行修好（一般重新下载一次 TXT 就能拿到带段落断行的版本），再拖进来。\n\n"
                "如果你确认这本书就是要这么读，点下面「仍然继续」，照旧清洗、成书（成书后是一整段没有分段的文字）。",
                "",
                error_title="这个文件不能处理",
                can_continue=True,
            )
        _emit_stage("tree")
        model_mod.to_dict(res.book)
        t2 = time.perf_counter()
        sess.result = res
        if adjust is not _UNSET_ADJUST:
            sess.adjust = eff_adjust or None
        timings = {"clean_ms": _ms(t0, t1), "tree_ms": _ms(t1, t2), "total_ms": _ms(t0, t2)}
        return _txt_payload(sess, res, timings), None
    except Exception as exc:  # noqa: BLE001 - 跨边界返回错误对象
        return None, _err("clean_failed", str(exc) or repr(exc), traceback.format_exc(), error_title="清洗失败")


def _run_epub(sess):
    """EPUB 导入：read_epub_with_report -> 摘要 + meta/glyphs（与 gui/jobs._run_import_epub 同口径）。"""
    try:
        from huoban.epubread import EpubReadError, read_epub_with_report

        raw = _read_raw(sess)
        t0 = time.perf_counter()
        _emit_stage("clean")
        images_dir = sess.work / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        try:
            imp = read_epub_with_report(Path(sess.raw_path), image_dir=images_dir)
        except EpubReadError as exc:
            return None, _err("epub_read_failed", str(exc), "", error_title="这个文件不能处理")
        t1 = time.perf_counter()
        _emit_stage("tree")
        book = imp.book
        if not book.title:
            book.title = os.path.splitext(sess.name)[0]
        book.source = sess.logical_source
        sess.result = imp
        sess.images_dir = str(images_dir)
        cover_file = str(imp.report.get("cover_file") or "").strip()
        sess.extra["source_cover"] = str(images_dir / cover_file) if cover_file and (images_dir / cover_file).is_file() else None
        back_file = str(imp.report.get("back_file") or "").strip()
        sess.extra["source_back_cover"] = str(images_dir / back_file) if back_file and (images_dir / back_file).is_file() else None

        payload = gapi._import_summary(imp.report, book, outdir=sess.outdir, report_dir=sess.work)
        payload["size_bytes"] = len(raw)
        meta = gapi._book_meta(book)
        meta["has_source_cover"] = bool(sess.extra.get("source_cover"))
        meta["has_source_back"] = bool(sess.extra.get("source_back_cover"))
        meta["source_fonts"] = int(imp.report.get("fonts") or 0)
        payload["meta"] = meta
        payload["glyphs"] = gapi._book_glyphs(book)

        warnings = [str(w) for w in (imp.report.get("warnings") or [])]
        payload["sessionId"] = sess.session_id
        payload["fileInfo"] = _file_info(sess)
        payload["summary"] = _summary_block(book, warnings, [])
        payload["timings"] = {
            "clean_ms": 0.0,
            "import_ms": _ms(t0, t1),
            "tree_ms": 0.0,
            "total_ms": _ms(t0, t1),
        }
        return payload, None
    except Exception as exc:  # noqa: BLE001
        return None, _err("import_failed", str(exc) or repr(exc), traceback.format_exc())


def _validate_import_input(upload_path, safe):
    """与桌面 gui/jobs.py 的输入校验同口径（常量取自 gui.api）：后缀、50MB 上限、0 字节。"""
    suffix_raw = os.path.splitext(safe)[1]
    suffix = suffix_raw.lower()
    if suffix not in gapi.INPUT_SUFFIXES:
        if suffix in getattr(gapi, "DOC_SUFFIXES", ()):
            msg = "虽为书稿，活板无能为力：活板只收 TXT 与 EPUB。这个是 %s，先另存为 TXT 再拖进来。" % (suffix_raw or "无后缀")
        else:
            msg = "只接受 TXT 或 EPUB 文件，这个是 %s" % (suffix_raw or "无后缀")
        return _err("bad_request", msg, "suffix=%r" % suffix_raw, error_title="这个文件不能处理")
    size = os.path.getsize(upload_path)
    max_bytes = int(gapi.MAX_INPUT_BYTES)
    if size > max_bytes:
        return _err(
            "bad_request",
            "文件 %.1f MB，超过 %d MB 上限" % (size / 1024 / 1024, max_bytes // 1024 // 1024),
            "size=%d max=%d" % (size, max_bytes),
            error_title="这个文件不能处理",
        )
    if size == 0:
        return _err("bad_request", "这个文件是空的（0 字节），里面没有正文", "", error_title="这个文件不能处理")
    return None


def import_file(upload_path, name="", source="", expected_sha256="", session_id=""):
    try:
        safe = _safe_name(name, "book.txt")
        invalid = _validate_import_input(upload_path, safe)
        if invalid:
            return invalid
        with open(upload_path, "rb") as fh:
            raw = fh.read()
        if not raw:
            return _err("bad_request", "这个文件是空的（0 字节），里面没有正文", "", error_title="这个文件不能处理")
        input_sha = hashlib.sha256(raw).hexdigest()
        expected = str(expected_sha256 or "").strip().lower()
        if expected and expected != input_sha:
            return _err("sha_mismatch", "输入字节 sha256 与 expectedSha256 不一致", "expected=%s actual=%s" % (expected, input_sha))
        logical = str(source) if source else ("/books/" + safe)
        sid = _claim_session_id(session_id)
        work = _WORK_ROOT / sid
        (work / "input").mkdir(parents=True, exist_ok=True)
        raw_path = str(work / "input" / safe)
        with open(raw_path, "wb") as fh:
            fh.write(raw)
        suffix = os.path.splitext(safe)[1].lower()
        kind = "epub" if suffix in getattr(gapi, "EPUB_SUFFIXES", {".epub"}) else "txt"
        sess = _WebSession(sid, kind, safe, logical, raw_path, raw)
        _SESSIONS[sid] = sess
        payload, err = _run_epub(sess) if kind == "epub" else _run_txt(sess)
        if err:
            return err
        return _ok(payload)
    except Exception as exc:  # noqa: BLE001
        return _err("import_failed", str(exc) or repr(exc), traceback.format_exc())


def _preview_source_cover(sess):
    src = sess.extra.get("source_cover")
    if not src or not Path(src).is_file():
        return {"error": "这本书没有自带封面"}
    try:
        import io as _io
        from PIL import Image, ImageOps
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            im.thumbnail((600, 800), Image.LANCZOS)
            buf = _io.BytesIO()
            im.save(buf, format="PNG", optimize=True)
    except Exception as exc:  # noqa: BLE001
        return {"error": "原书封面读不出来：%s: %s" % (type(exc).__name__, exc)}
    return {
        "data_url": "data:image/png;base64," + gapi._b64(buf.getvalue()),
        "look": None,
        "look_key": "",
        "look_name": "原书封面",
        "source": True,
    }


def _measure_key(value):
    if isinstance(value, str):
        parts = value.rsplit("|", 3)
        if len(parts) != 4:
            return None
        try:
            return (parts[0], int(float(parts[1])), int(float(parts[2])), parts[3])
        except (TypeError, ValueError):
            return None
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            return (str(value[0]), int(value[1]), int(value[2]), str(value[3]))
        except (TypeError, ValueError):
            return None
    return None


def _cover_measure_map(opts):
    """把 boot 批量量测结果转成 PlanBackend 可用的 {(text,size,weight,family): width}。"""
    raw = opts.get("measurements") if isinstance(opts, dict) else None
    out = {}
    pairs = []
    if isinstance(raw, dict):
        pairs = list(raw.items())
    elif isinstance(raw, (list, tuple)):
        pairs = [item for item in raw if isinstance(item, (list, tuple)) and len(item) == 2]
    for key, value in pairs:
        parsed = _measure_key(key)
        if parsed is None:
            continue
        try:
            out[parsed] = float(value)
        except (TypeError, ValueError):
            continue
    return out


def _preview_auto_cover(sess, opts, cover_mod):
    book = sess.result.book
    title = str(opts.get("title") or "").strip() or (book.title or "")
    author = gapi._meta_author(opts, book)
    seen = opts.get("seen")
    seen_list = [str(x) for x in seen] if isinstance(seen, (list, tuple)) else []
    look = opts.get("look")
    look = dict(look) if isinstance(look, dict) and look.get("kind") else None
    step = bool(opts.get("step"))
    try:
        if look is None and not step:
            look = cover_mod.first_look(title)
        elif step:
            cur = str(opts.get("current") or (cover_mod.look_key(look) if look else "")) or None
            look = cover_mod.next_look(title, cur, seen_list)
        measure = _cover_measure_map(opts)
        width = int(opts.get("width") or 600)
        height = int(opts.get("height") or 800)
        plan = cover_mod.make_look_plan(
            look, title, author, width=width, height=height,
            audit=bool(opts.get("audit")), measure=measure,
        )
    except Exception as exc:  # noqa: BLE001
        return {"error": "封面没画出来：%s: %s" % (type(exc).__name__, exc)}
    if not plan or not plan.get("base_png"):
        return {"error": "封面没画出来"}
    key = cover_mod.look_key(look)
    return {
        "base_png": "data:image/png;base64," + gapi._b64(plan["base_png"]),
        "text_ops": plan.get("text_ops") or [],
        "pending_metrics": plan.get("pending_metrics") or [],
        "degraded": bool(plan.get("degraded")),
        "look": look,
        "look_key": key,
        "look_name": look.get("label") or "",
        "index": 0,
        "total": 0,
        "template": look.get("template"),
        "theme": look.get("theme"),
        "background": look.get("background"),
        "width": plan.get("width", 600),
        "height": plan.get("height", 800),
    }


def preview_cover(session_id, opts=None):
    """对应桌面 Jobs.Api.preview_cover：封面预览 PNG data_url（600×800）或原书封面缩略图。"""
    try:
        from gui import cover as cover_mod
        opts = dict(opts or {})
        if not cover_mod.available():
            return _ok({"error": "本机 Pillow 不可用，画不了程序化封面"})
        sess = _SESSIONS.get(str(session_id))
        if sess is None or sess.result is None:
            return _ok({"error": "清洗还没完成，稍等一下"})
        if opts.get("source"):
            return _ok(_preview_source_cover(sess))
        return _ok(_preview_auto_cover(sess, opts, cover_mod))
    except Exception as exc:  # noqa: BLE001
        return _ok({"error": "封面没画出来：%s: %s" % (type(exc).__name__, exc)})


def pick_cover(session_id, upload_path="", name="cover_image"):
    """对应桌面 Jobs.Api.pick_cover：归一化用户选的封面图并记在会话上（返回 data_url）。"""
    try:
        sess = _SESSIONS.get(str(session_id))
        if sess is None or sess.result is None:
            return _err("no_session", "这次会话已经不在了，请重新拖一次文件", error_title="选图失败")
        work = Path(sess.work)
        work.mkdir(parents=True, exist_ok=True)
        target = work / "cover_custom.jpg"
        ext = os.path.splitext(str(name or ""))[1].lower()
        if not re.match(r"^\.[a-z0-9]{1,8}$", ext):
            ext = ".img"
        src_copy = work / ("cover_input" + ext)
        try:
            data_url = gapi._normalize_cover_image(Path(upload_path), target, protect=(Path(sess.raw_path),))
            # 原图复制进会话工作目录统一管理：上传临时文件随 worker finally 删除后，
            # cover_source 仍指向真实存在的同字节源图，供回退重归一化使用；discard_session 一并清理。
            src_copy.write_bytes(Path(upload_path).read_bytes())
        except Exception as exc:  # noqa: BLE001
            return _err("cover_failed", "这张图读不了：%s: %s" % (type(exc).__name__, exc), "", error_title="这张图用不了")
        sess.extra["cover_source"] = str(src_copy)
        sess.extra["cover_custom_path"] = str(target)
        return _ok({"data_url": data_url, "name": _safe_name(name, "cover_image")})
    except Exception as exc:  # noqa: BLE001
        return _err("cover_failed", "这张图读不了：%s: %s" % (type(exc).__name__, exc), traceback.format_exc())


def discard_session(session_id):
    sid = str(session_id or "")
    if not _SESSION_ID_RE.match(sid):
        return _err("bad_request", "会话 id 不合法，未执行清理", repr(session_id)[:200])
    root = _WORK_ROOT.resolve()
    target = (root / sid).resolve()
    if target.parent != root or target == root or target.name != sid:
        return _err("bad_request", "会话目录越界，拒绝清理", sid)
    sess = _SESSIONS.pop(sid, None)
    if sess is not None:
        extra = getattr(sess, "extra", None)
        if isinstance(extra, dict):
            extra.clear()  # 连复核/原文行缓存一起释放
        if hasattr(sess, "result"):
            sess.result = None
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(str(target), ignore_errors=True)
    return _ok({"ok": True, "sessionId": sid, "discarded": sess is not None})



def _session_or_error(session_id):
    sess = _SESSIONS.get(str(session_id))
    if sess is None:
        return None, _err("no_session", "这次会话已经不在了，请重新拖一次文件")
    return sess, None


def validate_adjust(session_id, adjust):
    """同步预检（对应桌面 Api.apply_adjust 的 _parse_adjust 校验），不修改会话。"""
    sess = _SESSIONS.get(str(session_id))
    if sess is None:
        return _ok({"valid": False, "error": "这次会话已经不在了，请重新拖一次文件"})
    if sess.kind != "txt":
        return _ok({"valid": False, "error": "导入的 EPUB 没有可复核的删除/合并，不能调整"})
    if sess.result is None:
        return _ok({"valid": False, "error": "清洗还没完成，稍等一下"})
    if adjust is not None and not isinstance(adjust, dict):
        return _ok({"valid": False, "error": "调整必须是 JSON 对象"})
    payload = adjust or {}
    try:
        from huoban.clean import _parse_adjust
        _parse_adjust(payload, len(sess.result.text.splitlines()))
    except ValueError as exc:
        return _ok({"valid": False, "error": "人工调整有问题：%s" % exc})
    except Exception as exc:  # noqa: BLE001
        return _ok({"valid": False, "error": str(exc) or repr(exc)})
    return _ok({"valid": True})


def apply_adjust(session_id, adjust):
    sess, err = _session_or_error(session_id)
    if err:
        return err
    if sess.kind != "txt":
        return _err("bad_request", "导入的 EPUB 没有可复核的删除/合并，不能调整", "", error_title="改样没能开始")
    if sess.result is None:
        return _err("bad_request", "清洗还没完成，稍等一下", "", error_title="改样没能开始")
    if adjust is not None and not isinstance(adjust, dict):
        return _err("bad_adjust", "调整必须是 JSON 对象", "", error_title="改样没能开始")
    payload = adjust or {}
    try:
        from huoban.clean import _parse_adjust
        _parse_adjust(payload, len(sess.result.text.splitlines()))
    except ValueError as exc:
        return _err("bad_adjust", "人工调整有问题：%s" % exc, "", error_title="改样没能开始")
    out, run_err = _run_txt(sess, adjust=payload or None)
    if run_err:
        return run_err
    return _ok(out)


def force_import(session_id):
    sess, err = _session_or_error(session_id)
    if err:
        return err
    if sess.kind != "txt":
        return _err("bad_request", "只有 TXT 导入支持继续清洗", "", error_title="不能继续")
    prev_force = bool(sess.extra.get("force_one_line"))
    sess.extra["force_one_line"] = True
    out, run_err = _run_txt(sess)
    if run_err:
        sess.extra["force_one_line"] = prev_force
        return run_err
    return _ok(out)


def _web_fonts_on() -> bool:
    """网页偏好 fonts 开关（gui.prefs 读 worker 的 /work/_web_prefs.json）。"""
    try:
        from gui import prefs as prefs_mod

        return bool(prefs_mod.load().get("fonts"))
    except Exception:  # noqa: BLE001
        return False


def _plugin_font_selection():
    try:
        from huoban.plugins.fonts import resolve_selection

        return resolve_selection()
    except Exception:  # noqa: BLE001
        return {}, []


def _review_font_problem():
    # 0.7.0 不再从同源拉字体母版；缺字组是否存在由 gui.review 按
    # 插件里是否有可读 body 选择决定，这里不再因字体母版缺失挡复核。
    return None


def _review_session(session_id):
    sess, err = _session_or_error(session_id)
    if err:
        return None, {"error": err["error"]["message"]}
    if sess.kind != "txt":
        return None, {"error": "导入的 EPUB 没有可复核的删除/合并"}
    if sess.result is None:
        return None, {"error": "清洗还没完成，稍等一下"}
    problem = _review_font_problem()
    if problem:
        return None, problem
    return sess, None


class _DesktopApiShim:
    """gui.review.review_more_page / review_detail_page 要 api._session_of(job_id)。"""

    def _session_of(self, job_id):
        sess = _SESSIONS.get(str(job_id))
        if sess is None:
            return None, {"error": "这次会话已经不在了，请重新拖一次文件"}
        return sess, None


def _review_font_payload_error(payload):
    """只有存在可读 body 选择时复核才要求带缺字组；没选字体不报错。"""
    if not _web_fonts_on():
        return None
    selection, _warnings = _plugin_font_selection()
    if not selection.get("body"):
        return None
    groups = payload.get("groups") if isinstance(payload, dict) else None
    font_groups = [g for g in (groups or []) if isinstance(g, dict) and g.get("key") == "font"]
    if not font_groups:
        return _err("review_failed", "复核数据缺少缺字组（fonts=true 口径未生效）", "groups=%r" % ([g.get("key") for g in (groups or []) if isinstance(g, dict)],), error_title="复核失败")
    fg = font_groups[0]
    if int(fg.get("num") or 0) == 0 and not fg.get("note"):
        return _err("fonts_unavailable", "缺字检测没有给出结果（字体覆盖读取失败或字体池不可用）", "font group=%r" % (fg,), error_title="复核失败")
    return None


def invalidate_reviews():
    """作废所有会话的复核缓存（worker 在字体插件配置变化后、重算复核前调用）。"""
    invalidated = 0
    for sess in _SESSIONS.values():
        if "review" in sess.extra:
            sess.extra.pop("review", None)
            invalidated += 1
    return _ok({"sessions_invalidated": invalidated})


def review(session_id):
    try:
        sess, err = _review_session(session_id)
        if err:
            return _ok(err)
        payload = review_mod._review_payload(sess)
        ferr = _review_font_payload_error(payload)
        if ferr:
            return ferr
        return _ok(payload)
    except Exception as exc:  # noqa: BLE001
        return _err("review_failed", str(exc) or repr(exc), traceback.format_exc())


def review_more(session_id, key="", offset=0, count=40):
    try:
        sess, err = _review_session(session_id)
        if err:
            return _ok(err)
        return _ok(review_mod.review_more_page(_DesktopApiShim(), sess.session_id, str(key), offset, count))
    except Exception as exc:  # noqa: BLE001
        return _err("review_failed", str(exc) or repr(exc), traceback.format_exc())


def review_detail(session_id, key="", index=0):
    try:
        sess, err = _review_session(session_id)
        if err:
            return _ok(err)
        return _ok(review_mod.review_detail_page(_DesktopApiShim(), sess.session_id, str(key), index))
    except Exception as exc:  # noqa: BLE001
        return _err("review_failed", str(exc) or repr(exc), traceback.format_exc())


def _cover_file_artifacts(path, prefix):
    """归一化封面文件的字节/像素 sha256（自检对照用，不是界面字段）。"""
    tp = Path(path)
    data = tp.read_bytes()
    out = {prefix + "_bytes": len(data), prefix + "_sha256": hashlib.sha256(data).hexdigest()}
    try:
        import io as _io
        from PIL import Image
        with Image.open(_io.BytesIO(data)) as im:
            out[prefix + "_pixel_sha256"] = hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest()
    except Exception:  # noqa: BLE001
        pass
    return out


def _image_pixel_sha(data):
    try:
        import io as _io
        from PIL import Image
        with Image.open(_io.BytesIO(data)) as im:
            return hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest()
    except Exception:  # noqa: BLE001
        return None


def _first_look_or_none(cover_mod, title_for):
    try:
        return cover_mod.first_look(title_for)
    except Exception:  # noqa: BLE001
        return None


def _make_look_or_none(cover_mod, look, title_for, author_for):
    try:
        return cover_mod.make_look(look, title_for, author_for)
    except Exception:  # noqa: BLE001
        return None


def _make_back_or_none(cover_mod, look):
    try:
        return cover_mod.make_back_cover(look)
    except Exception:  # noqa: BLE001
        return None


def _write_back_cover(work, backdata, art):
    if not backdata:
        return None
    bp = work / "back.png"
    bp.write_bytes(backdata)
    art["back_png_bytes"] = len(backdata)
    art["back_png_sha256"] = hashlib.sha256(backdata).hexdigest()
    bpix = _image_pixel_sha(backdata)
    if bpix:
        art["back_pixel_sha256"] = bpix
    return str(bp)


def _auto_cover(work, look_in, title_for, author_for, cover_mod):
    look = dict(look_in) if isinstance(look_in, dict) and look_in.get("kind") else None
    if look is None:
        look = _first_look_or_none(cover_mod, title_for)
    if look is None:
        return None, None, None
    data = _make_look_or_none(cover_mod, look, title_for, author_for)
    if not data:
        return None, None, None
    cp = work / "cover.png"
    cp.write_bytes(data)
    art = {"cover_png_bytes": len(data), "cover_png_sha256": hashlib.sha256(data).hexdigest()}
    pix = _image_pixel_sha(data)
    if pix:
        art["cover_pixel_sha256"] = pix
    bp = _write_back_cover(work, _make_back_or_none(cover_mod, look), art)
    return str(cp), bp, art


def _image_cover_path(sess, work):
    target = sess.extra.get("cover_custom_path")
    if target and Path(target).is_file():
        return str(target)
    src = sess.extra.get("cover_source")
    if not (src and Path(src).is_file()):
        return None
    try:
        tp = work / "cover_custom.jpg"
        gapi._normalize_cover_image(Path(src), tp, protect=(Path(sess.raw_path),))
        sess.extra["cover_custom_path"] = str(tp)
        return str(tp)
    except Exception:  # noqa: BLE001
        return None


def _source_cover_path(sess, work):
    src = sess.extra.get("source_cover")
    if not (src and Path(src).is_file()):
        return None
    tp = work / "cover_source.jpg"
    try:
        gapi._normalize_cover_image(Path(src), tp, protect=(Path(sess.raw_path),))
        return str(tp)
    except Exception:  # noqa: BLE001
        return None


def commit_cover(session_id="", look=None, cover_path="", width=0, height=0):
    """内部桥：worker 用浏览器 Canvas 合成 PNG 后登记，供本次 build 使用。"""
    try:
        sess = _SESSIONS.get(str(session_id))
        if sess is None or sess.result is None:
            return _err("no_session", "这次会话已经不在了，请重新拖一次文件")
        if not isinstance(look, dict) or not look.get("kind"):
            return _err("bad_request", "commit_cover 缺少 look")
        cp = str(cover_path or "")
        if not cp or not Path(cp).is_file():
            return _err("bad_request", "commit_cover 缺少已合成的 cover.png")
        from gui import cover as cover_mod

        sess.extra["web_cover"] = {
            "look": dict(look),
            "look_key": cover_mod.look_key(look),
            "cover_path": cp,
            "width": int(width or 0),
            "height": int(height or 0),
        }
        return _ok({"ok": True, "look_key": sess.extra["web_cover"]["look_key"], "cover_path": cp})
    except Exception as exc:  # noqa: BLE001
        return _err("cover_failed", str(exc) or repr(exc), traceback.format_exc())


def _prepared_auto_cover(sess, work, mode, look_in, cover_mod, keep_back):
    prepared = sess.extra.pop("web_cover", None)
    if not isinstance(prepared, dict):
        return None
    cp = str(prepared.get("cover_path") or "")
    if not cp or not Path(cp).is_file():
        return None
    want_key = cover_mod.look_key(look_in) if isinstance(look_in, dict) and look_in.get("kind") else ""
    have_key = str(prepared.get("look_key") or "")
    if want_key and have_key and want_key != have_key:
        return None
    look = prepared.get("look")
    if not isinstance(look, dict):
        return None
    art = _cover_file_artifacts(cp, "cover_png")
    bp = _write_back_cover(work, _make_back_or_none(cover_mod, look), art)
    return cp, (bp or keep_back), art


def _cover_for_build(sess, mode, look_in, title_for, author_for):
    """按桌面 gui/jobs.py::_cover_for_build / _back_for_build 口径准备封面与封底，返回 (cover_path, back_path, artifacts)。"""
    from gui import cover as cover_mod
    work = Path(sess.work)
    work.mkdir(parents=True, exist_ok=True)
    src_back = sess.extra.get("source_back_cover")
    keep_back = str(src_back) if src_back and Path(src_back).is_file() else None
    mode = str(mode or "").strip()
    if mode == "auto":
        prepared = _prepared_auto_cover(sess, work, mode, look_in, cover_mod, keep_back)
        if prepared is not None:
            return prepared
        # Canvas 不可用/失败时回退「无封面」，书照常出。
        return None, keep_back, None
    if mode == "image":
        cp = _image_cover_path(sess, work)
        return cp, keep_back, (_cover_file_artifacts(cp, "cover_jpeg") if cp else None)
    if mode == "source":
        cp = _source_cover_path(sess, work)
        return cp, keep_back, (_cover_file_artifacts(cp, "cover_jpeg") if cp else None)
    return None, keep_back, None


def _resolve_build_format(format_value, meta):
    fmt = str(format_value or "").strip().lower()
    if fmt not in ("", "epub", "epub+azw3", "azw3"):
        return "", _err("unsupported", "不支持的输出格式：%s（只接受 epub / epub+azw3 / azw3）" % (format_value,), "format=%r" % (format_value,))
    if not fmt:
        fmt = "epub+azw3" if bool(meta.get("azw3")) else "epub"
    return fmt, None


def _resolve_build_session(session_id):
    sess, err = _session_or_error(session_id)
    if err:
        return None, err
    if sess.result is None:
        return None, _err("no_session", "找不到这次导入的清洗结果，请重新导入：%s" % (session_id or ""))
    return sess, None


def _apply_build_meta(sess, meta):
    book = sess.result.book
    title_meta = str(meta.get("title") or "").strip()
    author_meta = str(meta.get("author") or "").strip() if "author" in meta else str(getattr(book, "author", "") or "").strip()
    language = str(meta.get("language") or "").strip() or "zh-CN"
    if title_meta:
        book.title = title_meta
    book.author = author_meta
    if not book.encoding:
        try:
            book.encoding = (sess.result.report.get("encoding") or {}).get("chosen", "")
        except Exception:  # noqa: BLE001
            pass
    return title_meta, author_meta, language


def _epub_kwargs_for(sess, title_meta, author_meta, language, fonts, stamp, cover_path, back_path,
                     font_selection=None):
    kwargs = {
        "modified": stamp,
        "fonts": fonts,
        "font_selection": font_selection,
        "title": title_meta or None,
        "author": author_meta or None,
        "language": language,
        "cover_path": cover_path,
        "back_cover": back_path,
    }
    if sess.kind == "epub" and sess.images_dir:
        kwargs["image_dir"] = sess.images_dir
    return kwargs


def _call_epub_build(epub_mod, book, fonts, epub_kwargs):
    acc = [0.0, 0]
    if not fonts:
        return epub_mod.build_epub(book, **epub_kwargs), acc
    orig_plan = epub_mod.plan_fonts

    def _timed_plan(*a, **kw):
        ts = time.perf_counter()
        try:
            return orig_plan(*a, **kw)
        finally:
            acc[0] += time.perf_counter() - ts
            acc[1] += 1

    epub_mod.plan_fonts = _timed_plan
    try:
        er = epub_mod.build_epub(book, **epub_kwargs)
    finally:
        epub_mod.plan_fonts = orig_plan
    return er, acc


def _font_zip_entries(data, font_files):
    entries = []
    try:
        import io as _io
        import zipfile
        with zipfile.ZipFile(_io.BytesIO(data)) as zf:
            for fn in font_files:
                fb = zf.read(fn)
                entries.append({
                    "name": fn,
                    "file": fn.rsplit("/", 1)[-1],
                    "bytes": len(fb),
                    "sha256": hashlib.sha256(fb).hexdigest(),
                })
    except Exception:  # noqa: BLE001 - 字体元数据读取失败不影响产物
        return []
    return entries


def _font_build_details(er, fonts):
    if not fonts:
        return [], [], 0
    font_files = [f for f in getattr(er, "files", []) if f.startswith("OEBPS/Fonts/")]
    if not font_files:
        return font_files, [], 0
    entries = _font_zip_entries(er.data, font_files)
    return font_files, entries, sum(e["bytes"] for e in entries)


def _write_epub_file(sess, data, stem, want_epub):
    os.makedirs(str(sess.outdir), exist_ok=True)
    epub_path = str(sess.outdir / _safe_name(stem + ".epub", "book.epub"))
    step_path = str(sess.work / "step.epub")
    out_path = epub_path if want_epub else step_path
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as fh:
        fh.write(data)
    return epub_path, out_path


def _epub_timings(t0, t1, font_acc):
    plan_ms = round(font_acc[0] * 1000.0, 1)
    epub_ms = _ms(t0, t1)
    return {
        "epub_ms": epub_ms,
        "fonts_plan_ms": plan_ms,
        "fonts_plan_calls": int(font_acc[1]),
        "epub_other_ms": round(max(0.0, epub_ms - plan_ms), 1),
    }


def _epub_product(er, epub_path, data, sha, fonts, font_files, font_files_bytes):
    return {
        "kind": "epub",
        "label": "EPUB3",
        "filename": os.path.basename(epub_path),
        "mime": "application/epub+zip",
        "bytes": len(data),
        "sha256": sha,
        "chapters": int(er.chapters),
        "paragraphs": int(er.paragraphs),
        "warnings": [str(w) for w in er.warnings],
        "warnings_count": len(er.warnings),
        "fonts": fonts,
        "font_files": font_files,
        "font_files_count": len(font_files),
        "font_files_bytes": font_files_bytes,
        "out_path": epub_path,
    }


def _build_azw3(epub_file_path, azw3_path, stamp, want_epub, fonts, products):
    from datetime import datetime
    from huoban import kf8 as kf8_mod
    if stamp.endswith("Z"):
        stamp_dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    else:
        stamp_dt = datetime.fromisoformat(stamp)
    old_iso = kf8_mod._iso_date
    kf8_mod._iso_date = lambda _s=stamp: _s.encode("ascii")
    try:
        t_k0 = time.perf_counter()
        got = kf8_mod.build(Path(epub_file_path), Path(azw3_path), stamp=stamp_dt)
        t_k1 = time.perf_counter()
    except Exception as exc:  # noqa: BLE001
        if not want_epub:
            return None, _err("azw3_failed", "AZW3 没能生成：%s" % (str(exc) or repr(exc)), traceback.format_exc(), error_title="打包失败")
        return {"error": str(exc) or repr(exc)}, None
    finally:
        kf8_mod._iso_date = old_iso
    az_bytes = Path(azw3_path).read_bytes()
    az_sha = hashlib.sha256(az_bytes).hexdigest()
    info = {
        "path": azw3_path,
        "name": os.path.basename(azw3_path),
        "size_bytes": len(az_bytes),
        "seconds": round(t_k1 - t_k0, 1),
        "sha256": az_sha,
        "record_count": getattr(got, "record_count", None),
        "text_records": getattr(got, "text_records", None),
    }
    products.append({
        "kind": "azw3",
        "label": "AZW3（KF8）",
        "filename": os.path.basename(azw3_path),
        "mime": "application/vnd.amazon.mobi8-ebook",
        "bytes": len(az_bytes),
        "sha256": az_sha,
        "warnings": [],
        "warnings_count": 0,
        "seconds": round(t_k1 - t_k0, 3),
        "fonts": fonts,
        "out_path": azw3_path,
    })
    return info, None


def _make_build_result(sess, fmt, stamp, fonts, font_files, font_files_bytes, font_entries, products, primary_kind, azw3_info, timings, mode, cover_artifacts):
    result = {
        "sessionId": sess.session_id,
        "format": fmt,
        "modified": stamp,
        "fonts": fonts,
        "font_files": font_files,
        "font_files_count": len(font_files),
        "font_files_bytes": font_files_bytes,
        "font_file_details": font_entries,
        "products": products,
        "primary_kind": primary_kind,
        "azw3": azw3_info,
        "timings": timings,
        "cover_mode": mode or None,
    }
    if cover_artifacts:
        result["cover_artifacts"] = cover_artifacts
    return result


def _attach_build_summary(result, er, book, final_path, cover_path, sess):
    try:
        problems = gapi.validate_items(book)
        es = gapi._epub_summary(er, Path(final_path), book, problems, cover_path=Path(cover_path) if cover_path else None, meta_problem="", report_dir=sess.work)
    except Exception as exc:  # noqa: BLE001 - ⑤摘要拼装失败不遮住产物字节
        result["summary_error"] = str(exc) or repr(exc)
        return
    result.update(es)


def _append_azw3_alert(result):
    info = result.get("azw3")
    if not (isinstance(info, dict) and info.get("error")):
        return
    alerts = result.get("alerts")
    if isinstance(alerts, list):
        alerts.append({"level": "layout", "text": "AZW3 没能生成：%s（EPUB 不受影响）" % info["error"]})


def _complete_build(sess, er, book, fmt, stamp, fonts, want_epub, want_azw3, stem, data, sha, font_files, font_entries, font_files_bytes, font_acc, t0, t1, cover_path, cover_artifacts, mode):
    epub_path, epub_file_path = _write_epub_file(sess, data, stem, want_epub)
    timings = _epub_timings(t0, t1, font_acc)
    products = []
    if want_epub:
        products.append(_epub_product(er, epub_path, data, sha, fonts, font_files, font_files_bytes))
    azw3_info = None
    timings["azw3_ms"] = 0.0
    if want_azw3:
        t_az = time.perf_counter()
        azw3_path = str(sess.outdir / _safe_name(stem + ".azw3", "book.azw3"))
        azw3_info, fatal = _build_azw3(epub_file_path, azw3_path, stamp, want_epub, fonts, products)
        if fatal:
            return fatal
        timings["azw3_ms"] = _ms(t_az, time.perf_counter())
    timings["total_ms"] = _ms(t0, time.perf_counter())
    primary_kind = "epub" if want_epub else "azw3"
    final_path = epub_path if want_epub else (azw3_info or {}).get("path", "")
    result = _make_build_result(sess, fmt, stamp, fonts, font_files, font_files_bytes, font_entries, products, primary_kind, azw3_info, timings, mode, cover_artifacts)
    _attach_build_summary(result, er, book, final_path, cover_path, sess)
    # gui.api._epub_summary 会带回桌面口径的 fonts(计数)/format 等键：摘要合并后必须把
    # 网页端的顶层字段按原契约盖回去（fonts 布尔、format、products、azw3、timings、封面信息）。
    result["sessionId"] = sess.session_id
    result["format"] = fmt
    result["modified"] = stamp
    result["fonts"] = fonts
    result["font_files"] = font_files
    result["font_files_count"] = len(font_files)
    result["font_files_bytes"] = font_files_bytes
    result["font_file_details"] = font_entries
    result["products"] = products
    result["primary_kind"] = primary_kind
    result["azw3"] = azw3_info
    result["timings"] = timings
    result["cover_mode"] = mode or None
    if cover_artifacts:
        result["cover_artifacts"] = cover_artifacts
    _append_azw3_alert(result)
    return _ok(result)


def build(session_id="", modified="", fonts=False, format="epub", meta=None):
    try:
        _emit_stage("build")
        meta = dict(meta or {})
        fmt, err = _resolve_build_format(format, meta)
        if err:
            return err
        from gui import prefs as prefs_mod
        kinds = prefs_mod.outputs_for(fmt, meta.get("azw3"))
        want_epub = "epub" in kinds
        want_azw3 = "azw3" in kinds
        fonts = bool(fonts)
        sess, err = _resolve_build_session(session_id)
        if err:
            return err
        stamp = str(modified or MODIFIED_DEFAULT)
        title_meta, author_meta, language = _apply_build_meta(sess, meta)
        book = sess.result.book
        mode = str(meta.get("coverMode") or meta.get("cover_mode") or "").strip()
        look_in = meta.get("coverLook") if meta.get("coverLook") is not None else meta.get("cover_look")
        title_for_cover = title_meta or (book.title or "")
        cover_path, back_path, cover_artifacts = _cover_for_build(sess, mode, look_in, title_for_cover, author_meta)
        stem = gapi.safe_name(title_meta or book.title or os.path.splitext(sess.name)[0], fallback="未命名")
        from huoban import epub
        font_selection = None
        plugin_warnings = []
        if fonts:
            selection, plugin_warnings = _plugin_font_selection()
            font_selection = selection or {}
        kwargs = _epub_kwargs_for(
            sess, title_meta, author_meta, language, fonts, stamp,
            cover_path, back_path, font_selection=font_selection,
        )
        t0 = time.perf_counter()
        er, font_acc = _call_epub_build(epub, book, fonts, kwargs)
        t1 = time.perf_counter()
        for w in plugin_warnings:
            if w not in er.warnings:
                er.warnings.append(w)
        font_files, font_entries, font_files_bytes = _font_build_details(er, fonts)
        # 0.7.0：fonts=true 但没有选择字体/0 条目成功返回无字体 EPUB；
        # 单角色失败也成功返回并带告警，不再报 fonts_embed_failed。
        data = er.data
        sha = hashlib.sha256(data).hexdigest()
        return _complete_build(sess, er, book, fmt, stamp, fonts, want_epub, want_azw3, stem, data, sha, font_files, font_entries, font_files_bytes, font_acc, t0, t1, cover_path, cover_artifacts, mode)
    except Exception as exc:  # noqa: BLE001
        return _err("build_failed", str(exc) or repr(exc), traceback.format_exc(), error_title="打包失败")


def prefs_sync(prefs=None):
    """阶段 2B：boot 把网页三项偏好同步进 worker（写 _web_prefs.json 并作废会话复核缓存）。

    gui.review 的缺字组与 gui.prefs 都按 gui.prefs.load() 读这份文件；字体开关一变，
    旧缓存的 4 类/5 类组就不能再用，这里把 _SESSIONS 的 review 缓存清掉。"""
    try:
        from web_boot import write_web_prefs

        written = write_web_prefs(prefs if isinstance(prefs, dict) else {})
        if not written.get("ok"):
            return _err("prefs_write_failed", "网页偏好同步到引擎失败：%s" % (written.get("error") or "未知错误"), "", error_title="偏好同步失败")
        invalidated = 0
        for sess in _SESSIONS.values():
            if "review" in sess.extra:
                sess.extra.pop("review", None)
                invalidated += 1
        return _ok({"prefs": written.get("prefs") or {}, "sessions_invalidated": invalidated})
    except Exception as exc:  # noqa: BLE001
        return _err("prefs_sync_failed", str(exc) or repr(exc), traceback.format_exc(), error_title="偏好同步失败")


def app_info(prefs=None):
    """阶段 1E：桌面 app_info 的字段（版本/上限/主题/AZW3 勾）由 gui.prefs 纯函数算出。

    boot 只在主线程持有 localStorage 里的三项网页偏好，把当前值传进来；
    `azw3_tick` 走 gui.prefs.azw3_checkbox（唯一实现），不在这里再写一遍规则。"""
    try:
        from huoban import __version__ as version
        from huoban.azw3 import available as azw3_available

        p = gapi.prefs_mod.resolve(None, prefs if isinstance(prefs, dict) else {})
        return _ok(
            {
                "version": str(version),
                "max_input_mb": int(gapi.MAX_INPUT_BYTES) // 1024 // 1024,
                "theme": p["theme"],
                "azw3": azw3_available() is not None,
                "azw3_tick": gapi.prefs_mod.azw3_checkbox(p["format"]),
                "prefs": p,
            }
        )
    except Exception as exc:  # noqa: BLE001
        return _err("app_info_failed", str(exc) or repr(exc), traceback.format_exc())


def about_links():
    """阶段 1E：关于页三条外链，直接取 gui.api._ABOUT_LINKS（唯一白名单来源）。"""
    try:
        return _ok({"links": dict(gapi._ABOUT_LINKS)})
    except Exception as exc:  # noqa: BLE001
        return _err("about_links_failed", str(exc) or repr(exc), traceback.format_exc())


def _method_import_file(params):
    return import_file(
        params.get("uploadPath", ""),
        params.get("name", ""),
        params.get("source", ""),
        params.get("expectedSha256", ""),
        params.get("sessionId", ""),
    )


def _method_build(params):
    meta = {}
    for key in ("azw3", "title", "author", "language", "coverMode", "coverLook"):
        if key in params:
            meta[key] = params[key]
    if "cover_mode" in params and "coverMode" not in meta:
        meta["coverMode"] = params["cover_mode"]
    if "cover_look" in params and "coverLook" not in meta:
        meta["coverLook"] = params["cover_look"]
    return build(
        params.get("sessionId", ""),
        params.get("modified", ""),
        params.get("fonts", False),
        params.get("format", ""),
        meta,
    )


def _method_pick_cover(params):
    return pick_cover(params.get("sessionId", ""), params.get("uploadPath", ""), params.get("name", "cover_image"))


def _method_preview_cover(params):
    return preview_cover(params.get("sessionId", ""), params.get("opts") or {})


def _method_discard(params):
    return discard_session(params.get("sessionId", ""))


def _method_validate_adjust(params):
    return validate_adjust(params.get("sessionId", ""), params.get("adjust"))


def _method_apply_adjust(params):
    return apply_adjust(params.get("sessionId", ""), params.get("adjust"))


def _method_force_import(params):
    return force_import(params.get("sessionId", ""))


def _method_review(params):
    return review(params.get("sessionId", ""))


def _method_review_more(params):
    return review_more(
        params.get("sessionId", ""),
        params.get("key", ""),
        params.get("offset", 0),
        params.get("count", 40),
    )


def _method_review_detail(params):
    return review_detail(
        params.get("sessionId", ""),
        params.get("key", ""),
        params.get("index", 0),
    )


def _method_app_info(params):
    return app_info(params.get("prefs"))


def _method_about_links(params):
    return about_links()


def _method_prefs_sync(params):
    return prefs_sync(params.get("prefs"))


def _method_commit_cover(params):
    return commit_cover(
        params.get("sessionId", ""),
        params.get("look"),
        params.get("coverPath", ""),
        params.get("width", 0),
        params.get("height", 0),
    )


_METHODS = {
    "import_file": _method_import_file,
    "build": _method_build,
    "pick_cover": _method_pick_cover,
    "preview_cover": _method_preview_cover,
    "discard_session": _method_discard,
    "validate_adjust": _method_validate_adjust,
    "apply_adjust": _method_apply_adjust,
    "force_import": _method_force_import,
    "review": _method_review,
    "review_more": _method_review_more,
    "review_detail": _method_review_detail,
    "app_info": _method_app_info,
    "about_links": _method_about_links,
    "prefs_sync": _method_prefs_sync,
    "commit_cover": _method_commit_cover,
}


def dispatch(method, params_json=""):
    try:
        params = json.loads(params_json or "{}")
    except Exception as exc:  # noqa: BLE001
        return json.dumps(_err("bad_request", "参数不是合法 JSON", repr(exc)), ensure_ascii=False)
    if not isinstance(params, dict):
        return json.dumps(_err("bad_request", "参数必须是对象", type(params).__name__), ensure_ascii=False)
    fn = _METHODS.get(str(method))
    if fn is None:
        env = _err("unknown_method", "未知的 Python 方法：%s" % (method,))
        return json.dumps(env, ensure_ascii=False)
    try:
        env = fn(params)
    except Exception as exc:  # noqa: BLE001
        env = _err("internal", str(exc) or repr(exc), traceback.format_exc())
    return json.dumps(env, ensure_ascii=False)
