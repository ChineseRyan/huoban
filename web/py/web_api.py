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
import time
import traceback
from pathlib import Path

from huoban import clean as clean_mod
from huoban import model as model_mod
from gui import api as gapi
from gui import review as review_mod
from gui.jobs import Api as DesktopApi

MODIFIED_DEFAULT = "2026-12-19T00:00:00Z"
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
        self.outdir = Path("/work/%s/out" % sid)
        self.work = Path("/work/%s" % sid)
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


def _run_txt(sess):
    """重跑 TXT 清洗（含 adjust / force_one_line）；成功后更新会话结果并返回 payload。"""
    try:
        raw = _read_raw(sess)
        t0 = time.perf_counter()
        res = clean_mod.clean_bytes(raw, source=sess.logical_source, adjust=sess.adjust)
        t1 = time.perf_counter()
        if not sess.extra.get("force_one_line") and DesktopApi._is_one_line_book(res.book, res.report):
            return None, _err(
                "one_line_book",
                "整本书几乎都糊在一两个超长行里 —— 原文很可能压根没有换行，段落是网页排版时硬折出来的。",
                "",
                error_title="这个文件不能处理",
                can_continue=True,
            )
        model_mod.to_dict(res.book)
        t2 = time.perf_counter()
        sess.result = res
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
        images_dir = sess.work / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        try:
            imp = read_epub_with_report(Path(sess.raw_path), image_dir=images_dir)
        except EpubReadError as exc:
            return None, _err("epub_read_failed", str(exc), "", error_title="这个文件不能处理")
        t1 = time.perf_counter()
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


def import_file(upload_path, name="", source="", expected_sha256="", session_id=""):
    try:
        with open(upload_path, "rb") as fh:
            raw = fh.read()
        input_sha = hashlib.sha256(raw).hexdigest()
        expected = str(expected_sha256 or "").strip().lower()
        if expected and expected != input_sha:
            return _err("sha_mismatch", "输入字节 sha256 与 expectedSha256 不一致", "expected=%s actual=%s" % (expected, input_sha))
        safe = _safe_name(name, "book.txt")
        logical = str(source) if source else ("/books/" + safe)
        sid = _claim_session_id(session_id)
        work = Path("/work") / sid
        (work / "input").mkdir(parents=True, exist_ok=True)
        raw_path = str(work / "input" / safe)
        with open(raw_path, "wb") as fh:
            fh.write(raw)
        kind = "epub" if os.path.splitext(safe)[1].lower() == ".epub" else "txt"
        sess = _WebSession(sid, kind, safe, logical, raw_path, raw)
        _SESSIONS[sid] = sess
        payload, err = _run_epub(sess) if kind == "epub" else _run_txt(sess)
        if err:
            return err
        return _ok(payload)
    except Exception as exc:  # noqa: BLE001
        return _err("import_failed", str(exc) or repr(exc), traceback.format_exc())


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
    sess.adjust = payload or None
    out, run_err = _run_txt(sess)
    if run_err:
        return run_err
    return _ok(out)


def force_import(session_id):
    sess, err = _session_or_error(session_id)
    if err:
        return err
    if sess.kind != "txt":
        return _err("bad_request", "只有 TXT 导入支持继续清洗", "", error_title="不能继续")
    sess.extra["force_one_line"] = True
    out, run_err = _run_txt(sess)
    if run_err:
        return run_err
    return _ok(out)


def _review_session(session_id):
    sess, err = _session_or_error(session_id)
    if err:
        return None, {"error": err["error"]["message"]}
    if sess.kind != "txt":
        return None, {"error": "导入的 EPUB 没有可复核的删除/合并"}
    if sess.result is None:
        return None, {"error": "清洗还没完成，稍等一下"}
    return sess, None


class _DesktopApiShim:
    """gui.review.review_more_page / review_detail_page 要 api._session_of(job_id)。"""

    def _session_of(self, job_id):
        sess = _SESSIONS.get(str(job_id))
        if sess is None:
            return None, {"error": "这次会话已经不在了，请重新拖一次文件"}
        return sess, None


def review(session_id):
    try:
        sess, err = _review_session(session_id)
        if err:
            return _ok(err)
        return _ok(review_mod._review_payload(sess))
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


def build(session_id="", modified="", fonts=False, format="epub"):
    try:
        fmt = str(format or "epub").strip().lower()
        if fmt != "epub":
            return _err("unsupported", "阶段 1B 的 build 只支持 EPUB（format=epub）", "format=%r" % (format,))
        if bool(fonts):
            return _err("unsupported", "阶段 1B 不支持内嵌字体（fonts 必须为 false）", "fonts=%r" % (fonts,))
        sess, err = _session_or_error(session_id)
        if err:
            return err
        if sess.result is None:
            return _err("no_session", "找不到这次导入的清洗结果，请重新导入：%s" % (session_id or ""))
        stamp = str(modified or MODIFIED_DEFAULT)
        from huoban import epub

        book = sess.result.book
        t0 = time.perf_counter()
        if sess.kind == "epub":
            kwargs = {"modified": stamp, "fonts": False}
            if sess.images_dir:
                kwargs["image_dir"] = sess.images_dir
            er = epub.build_epub(book, **kwargs)
        else:
            er = epub.build_epub(book, modified=stamp, fonts=False)
        t1 = time.perf_counter()
        data = er.data
        sha = hashlib.sha256(data).hexdigest()
        stem = os.path.splitext(sess.name)[0] or "book"
        filename = _safe_name(stem + ".epub", "book.epub")
        os.makedirs(str(sess.outdir), exist_ok=True)
        out_path = str(sess.outdir / filename)
        with open(out_path, "wb") as fh:
            fh.write(data)

        timings = {"epub_ms": _ms(t0, t1), "total_ms": _ms(t0, t1)}
        product = {
            "kind": "epub",
            "label": "EPUB3",
            "filename": filename,
            "mime": "application/epub+zip",
            "bytes": len(data),
            "sha256": sha,
            "chapters": int(er.chapters),
            "paragraphs": int(er.paragraphs),
            "warnings": [str(w) for w in er.warnings],
            "warnings_count": len(er.warnings),
            "out_path": out_path,
        }
        result = {
            "sessionId": sess.session_id,
            "format": "epub",
            "modified": stamp,
            "fonts": False,
            "product": product,
            "timings": timings,
        }
        # 复用桌面 ⑤ payload 纯函数（_epub_summary）：与 ui.html renderDone 消费字段对齐。
        try:
            problems = gapi.validate_items(book)
            es = gapi._epub_summary(er, Path(out_path), book, problems, cover_path=None, meta_problem="", report_dir=sess.work)
            for key, value in es.items():
                result[key] = value
            result["format"] = "epub"
            result["modified"] = stamp
            result["fonts"] = False
            result["product"] = product
            result["timings"] = timings
        except Exception as exc:  # noqa: BLE001 - ⑤摘要拼装失败不遮住产物字节
            result["summary_error"] = str(exc) or repr(exc)
        return _ok(result)
    except Exception as exc:  # noqa: BLE001
        return _err("build_failed", str(exc) or repr(exc), traceback.format_exc(), error_title="打包失败")


def dispatch(method, params_json=""):
    try:
        params = json.loads(params_json or "{}")
    except Exception as exc:  # noqa: BLE001
        return json.dumps(_err("bad_request", "参数不是合法 JSON", repr(exc)), ensure_ascii=False)
    if not isinstance(params, dict):
        return json.dumps(_err("bad_request", "参数必须是对象", type(params).__name__), ensure_ascii=False)
    try:
        if method == "import_file":
            env = import_file(
                params.get("uploadPath", ""),
                params.get("name", ""),
                params.get("source", ""),
                params.get("expectedSha256", ""),
                params.get("sessionId", ""),
            )
        elif method == "build":
            env = build(
                params.get("sessionId", ""),
                params.get("modified", ""),
                params.get("fonts", False),
                params.get("format", "epub"),
            )
        elif method == "validate_adjust":
            env = validate_adjust(params.get("sessionId", ""), params.get("adjust"))
        elif method == "apply_adjust":
            env = apply_adjust(params.get("sessionId", ""), params.get("adjust"))
        elif method == "force_import":
            env = force_import(params.get("sessionId", ""))
        elif method == "review":
            env = review(params.get("sessionId", ""))
        elif method == "review_more":
            env = review_more(
                params.get("sessionId", ""),
                params.get("key", ""),
                params.get("offset", 0),
                params.get("count", 40),
            )
        elif method == "review_detail":
            env = review_detail(
                params.get("sessionId", ""),
                params.get("key", ""),
                params.get("index", 0),
            )
        else:
            env = _err("unknown_method", "未知的 Python 方法：%s" % (method,))
    except Exception as exc:  # noqa: BLE001
        env = _err("internal", str(exc) or repr(exc), traceback.format_exc())
    return json.dumps(env, ensure_ascii=False)
