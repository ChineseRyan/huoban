# -*- coding: utf-8 -*-
"""网页端 Pyodide 启动：把 sys.path 接好，导入 stock 引擎与 gui 纯逻辑模块并报告版本。

只在 Pyodide 虚拟 FS 内运行；路径由 worker 准备（/huoban、/gui、/platform_layer.py、/web/py）。
不修改 huoban/ 与 gui/ 的代码，只 import。阶段 1B 起额外接入 gui.api 的纯函数（摘要/告警/复核），
并给 gui.prefs 准备一份网页端默认偏好（fonts=false）——桌面 prefs 层本身不改。"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback

WEB_PREFS_PATH = "/work/_web_prefs.json"
WEB_PREFS_DEFAULT = {"version": 1, "format": "epub", "theme": "system", "fonts": False}
WEB_FORMATS = ("epub", "epub+azw3", "azw3")
WEB_THEMES = ("system", "light", "dark")


def write_web_prefs(prefs=None) -> dict:
    """阶段 2B：把 boot 同步来的网页三项偏好写进虚拟 FS 的 _web_prefs.json。

    gui.prefs.load() 通过 HUOBAN_PREFS_PATH 读这份文件；只认 format / theme / fonts
    三个键（非法值逐项回默认，未知键忽略），不写 outdir / delete_source / single_file。
    返回 {"ok": True, "prefs": {...}} 或 {"ok": False, "error": "<诊断>"}（不抛异常）。"""
    raw = prefs if isinstance(prefs, dict) else {}
    fmt = raw.get("format")
    theme = raw.get("theme")
    fonts = raw.get("fonts")
    clean = {
        "version": 1,
        "format": fmt if isinstance(fmt, str) and fmt in WEB_FORMATS else "epub",
        "theme": theme if isinstance(theme, str) and theme in WEB_THEMES else "system",
        "fonts": fonts if isinstance(fonts, bool) else False,
    }
    try:
        os.makedirs(os.path.dirname(WEB_PREFS_PATH), exist_ok=True)
        with open(WEB_PREFS_PATH, "w", encoding="utf-8") as fh:
            json.dump(clean, fh, ensure_ascii=False)
    except OSError as exc:
        return {"ok": False, "error": repr(exc)}
    return {"ok": True, "prefs": clean}


def _prepare_web_prefs() -> None:
    """给 gui.prefs 一个虚拟 FS 里的网页默认偏好文件（fonts=false，与网页端口径一致）。"""
    os.environ["HUOBAN_PREFS_PATH"] = WEB_PREFS_PATH
    write_web_prefs(WEB_PREFS_DEFAULT)


def bootstrap():
    """导入引擎与 gui 纯模块，返回可 JSON 化的启动信息；导入失败记入 guiErrors 不抛出。"""
    t0 = time.perf_counter()
    for path in ("/", "/web/py"):
        if path not in sys.path:
            sys.path.insert(0, path)
    _prepare_web_prefs()
    import huoban

    optional = {}
    for name in ("PIL", "fontTools"):
        try:
            mod = importlib.import_module(name)
            ver = getattr(mod, "__version__", getattr(mod, "version", "?"))
            optional[name] = {"ok": True, "version": str(ver)}
        except Exception as exc:  # noqa: BLE001 - 可选包探测失败要记录而不是中断启动
            optional[name] = {"ok": False, "error": repr(exc)}

    gui_loaded = []
    gui_errors = {}
    for name in ("gui", "gui.prefs", "gui.review", "gui.cover", "gui.api"):
        try:
            importlib.import_module(name)
            gui_loaded.append(name)
        except Exception as exc:  # noqa: BLE001 - 记录到 info，由自检/上层判断
            gui_errors[name] = {"error": repr(exc), "traceback": traceback.format_exc()}

    return {
        "huobanVersion": str(getattr(huoban, "__version__", "")),
        "pythonVersion": sys.version.split()[0],
        "guiLoaded": gui_loaded,
        "guiErrors": gui_errors,
        "optionalPackages": optional,
        "webPrefsPath": WEB_PREFS_PATH,
        "webPrefs": WEB_PREFS_DEFAULT,
        "bootMs": round((time.perf_counter() - t0) * 1000, 1),
    }
