# -*- coding: utf-8 -*-
"""网页端 Pyodide 启动：把 sys.path 接好，导入 stock 引擎与 gui 纯逻辑模块并报告版本。

只在 Pyodide 虚拟 FS 内运行；路径由 worker 准备（/huoban、/gui、/platform_layer.py、/web/py）。
不修改 huoban/ 与 gui/ 的代码，只 import。"""
from __future__ import annotations

import importlib
import sys
import time
import traceback


def bootstrap():
    """导入引擎与 gui 纯模块，返回可 JSON 化的启动信息；导入失败记入 guiErrors 不抛出。"""
    t0 = time.perf_counter()
    for path in ("/", "/web/py"):
        if path not in sys.path:
            sys.path.insert(0, path)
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
    for name in ("gui", "gui.prefs", "gui.review", "gui.cover"):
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
        "bootMs": round((time.perf_counter() - t0) * 1000, 1),
    }
