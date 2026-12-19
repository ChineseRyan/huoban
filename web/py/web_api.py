# -*- coding: utf-8 -*-
"""网页端 Pyodide 内的薄会话层（阶段 1A）。

只调用 stock huoban 引擎：clean.clean_bytes / model.to_dict / model.stats / epub.build_epub。
不复制、不改写引擎判定；不 print；失败返回 {"ok": false, "error": {code,message,detail}}。
会话保存在本 worker 的 Python 内存里，worker 终止即消失（本阶段不跨刷新恢复）。"""
from __future__ import annotations

import hashlib
import json
import os
import time
import traceback

MODIFIED_DEFAULT = "2026-12-19T00:00:00Z"
_SESSIONS = {}
_SEQ = {"session": 0}


def _ok(result):
    return {"ok": True, "result": result}


def _err(code, message, detail=""):
    return {"ok": False, "error": {"code": str(code), "message": str(message), "detail": str(detail or "")}}


def _safe_name(raw, fallback="book.txt"):
    s = str(raw or "").replace("\\", "/").split("/")[-1].strip()
    s = "".join(ch if (ch.isprintable() and ch not in '<>:"/\\|?*\x00') else "_" for ch in s)
    s = s.strip(". ")
    return s or fallback


def _source_for(name, source):
    if source:
        return str(source)
    return "/books/" + name


def _timing(t0, t1):
    return round((t1 - t0) * 1000.0, 1)


def import_file(upload_path, name="", source="", expected_sha256=""):
    """读入原始字节 -> clean.clean_bytes -> model.to_dict 章节树 -> 摘要并登记会话。"""
    try:
        from huoban import clean, model

        with open(upload_path, "rb") as fh:
            raw = fh.read()
        input_sha = hashlib.sha256(raw).hexdigest()
        expected = str(expected_sha256 or "").strip().lower()
        if expected and expected != input_sha:
            return _err("sha_mismatch", "输入字节 sha256 与 expectedSha256 不一致", "expected=%s actual=%s" % (expected, input_sha))
        safe = _safe_name(name, "book.txt")
        src = _source_for(safe, source)

        t0 = time.perf_counter()
        res = clean.clean_bytes(raw, source=src)
        t1 = time.perf_counter()
        book = res.book
        tree = model.to_dict(book)
        t2 = time.perf_counter()

        stats = model.stats(book)
        report = res.report or {}
        warning_texts = [str(w) for w in (report.get("warnings") or [])]
        raw_items = report.get("warning_items") or []
        warning_items = []
        for it in raw_items[:20]:
            if isinstance(it, dict):
                warning_items.append({"code": str(it.get("code", "")), "level": str(it.get("level", "")), "count": it.get("count")})
            else:
                warning_items.append({"text": str(it)})

        _SEQ["session"] += 1
        sid = "s%d" % _SEQ["session"]
        _SESSIONS[sid] = {"book": book, "name": safe, "source": src, "bytes": len(raw), "sha256": input_sha}

        result = {
            "sessionId": sid,
            "file": {"name": safe, "source": src, "bytes": len(raw), "sha256": input_sha},
            "summary": {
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
                "treeChapters": len(tree.get("chapters") or []),
                "treeVersion": str(tree.get("version", "")),
            },
            "timings": {
                "clean_ms": _timing(t0, t1),
                "tree_ms": _timing(t1, t2),
                "total_ms": _timing(t0, t2),
            },
        }
        return _ok(result)
    except Exception as exc:  # noqa: BLE001 - 跨边界必须返回错误对象
        return _err("import_failed", str(exc) or repr(exc), traceback.format_exc())


def build(session_id="", modified="", fonts=False, format="epub"):
    """用会话里的 book 调 stock epub.build_epub(fonts=False)，写产物待 worker 读回字节。"""
    try:
        fmt = str(format or "epub").strip().lower()
        if fmt != "epub":
            return _err("unsupported", "阶段 1A 的 build 只支持 EPUB（format=epub）", "format=%r" % (format,))
        if bool(fonts):
            return _err("unsupported", "阶段 1A 不支持内嵌字体（fonts 必须为 false）", "fonts=%r" % (fonts,))
        sid = str(session_id or "")
        sess = _SESSIONS.get(sid)
        if not sess:
            return _err("no_session", "找不到这次导入的会话，请重新导入：%s" % (sid or "(空)"))
        stamp = str(modified or MODIFIED_DEFAULT)
        from huoban import epub

        t0 = time.perf_counter()
        er = epub.build_epub(sess["book"], modified=stamp, fonts=False)
        t1 = time.perf_counter()
        data = er.data
        sha = hashlib.sha256(data).hexdigest()
        stem = os.path.splitext(sess["name"])[0] or "book"
        filename = _safe_name(stem + ".epub", "book.epub")
        out_dir = "/work/%s/out" % sid
        os.makedirs(out_dir, exist_ok=True)
        out_path = out_dir + "/" + filename
        with open(out_path, "wb") as fh:
            fh.write(data)

        result = {
            "sessionId": sid,
            "format": "epub",
            "modified": stamp,
            "fonts": False,
            "product": {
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
            },
            "timings": {"epub_ms": _timing(t0, t1), "total_ms": _timing(t0, t1)},
        }
        return _ok(result)
    except Exception as exc:  # noqa: BLE001
        return _err("build_failed", str(exc) or repr(exc), traceback.format_exc())


def dispatch(method, params_json=""):
    """worker 统一入口：入参为 JSON 字符串，返回值为 JSON 字符串（供 py.runPython 直接拿回）。"""
    try:
        params = json.loads(params_json or "{}")
    except Exception as exc:  # noqa: BLE001
        return json.dumps(_err("bad_request", "参数不是合法 JSON", repr(exc)), ensure_ascii=False)
    if not isinstance(params, dict):
        return json.dumps(_err("bad_request", "参数必须是对象", type(params).__name__), ensure_ascii=False)
    if method == "import_file":
        env = import_file(
            params.get("uploadPath", ""),
            params.get("name", ""),
            params.get("source", ""),
            params.get("expectedSha256", ""),
        )
    elif method == "build":
        env = build(
            params.get("sessionId", ""),
            params.get("modified", ""),
            params.get("fonts", False),
            params.get("format", "epub"),
        )
    else:
        env = _err("unknown_method", "未知的 Python 方法：%s" % (method,))
    return json.dumps(env, ensure_ascii=False)
