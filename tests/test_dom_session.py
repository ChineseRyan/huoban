#!/usr/bin/env python3
"""`_rendered_dom` 常驻浏览器会话复用：隔离性、一致性、故障恢复行为测试。

逐个直跑：python -B tests/test_dom_session.py
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_test_gui():
    spec = importlib.util.spec_from_file_location("tg_for_dom_session", ROOT / "tests" / "test_gui.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TG = _load_test_gui()


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _teardown_session():
    close = getattr(TG, "_close_dom_session", None)
    if callable(close):
        close()


def case_reuses_one_node_process_with_isolated_pages() -> None:
    """两次渲染走同一个常驻 Node 进程（pid 不变），但第二次页面上看不到第一次留下的状态。"""
    assert hasattr(TG, "_rendered_dom"), "缺少 _rendered_dom"
    assert Path(ROOT / "tools" / "dom_session.js").is_file(), "缺少 tools/dom_session.js"
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "p.html"
        _write(page, "<!doctype html><html><head><title>t</title></head><body><div id='x'>0</div></body></html>")
        _teardown_session()
        try:
            r1 = TG._rendered_dom(
                "window.__mark = 123; try { localStorage.setItem('hb', 'dirty'); } catch(e) {}; document.getElementById('x').textContent='1';",
                "return {text: document.getElementById('x').textContent, mark: window.__mark};",
                source=page,
            )
            assert r1["text"] == "1" and r1["mark"] == 123, r1
            proc_after_first = TG._DOM_SESSION.proc.pid if TG._DOM_SESSION is not None else None
            assert proc_after_first is not None

            r2 = TG._rendered_dom(
                "1",
                "return {mark: window.__mark || 0, text: document.getElementById('x').textContent, ls: (function(){try{return localStorage.getItem('hb');}catch(e){return 'err';}})()};",
                source=page,
            )
            assert r2["mark"] == 0 and r2["text"] == "0" and r2["ls"] in (None, "err"), f"页面状态串台了：{r2}"
            assert TG._DOM_SESSION.proc.pid == proc_after_first, "常驻 Node 进程被重启了，没有复用"
        finally:
            _teardown_session()


def case_session_matches_oneshot_on_viewport_theme_and_hover() -> None:
    """常驻会话与一次性模式对颜色方案、视口、悬停与普通渲染结果完全一致。"""
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "p2.html"
        _write(
            page,
            "<!doctype html><html><head><style>#b{width:40px;height:20px;background:rgb(1,2,3);}"
            "#b:hover{background:rgb(10,20,30);}</style></head><body><button id='b'>hi</button></body></html>",
        )
        _teardown_session()
        orig_flag = os.environ.get("HUOBAN_NO_DOM_SESSION")
        try:
            os.environ["HUOBAN_NO_DOM_SESSION"] = "1"
            oneshot = TG._rendered_dom(
                "document.getElementById('b').textContent = 'click';",
                "var cs = getComputedStyle(document.getElementById('b')).backgroundColor; return {bg: cs, w: window.innerWidth, dark: matchMedia('(prefers-color-scheme: dark)').matches};",
                source=page, viewport=(800, 600), color_scheme="dark",
            )
            os.environ.pop("HUOBAN_NO_DOM_SESSION", None)
            TG._close_dom_session()
            sess = TG._rendered_dom(
                "document.getElementById('b').textContent = 'click';",
                "var cs = getComputedStyle(document.getElementById('b')).backgroundColor; return {bg: cs, w: window.innerWidth, dark: matchMedia('(prefers-color-scheme: dark)').matches};",
                source=page, viewport=(800, 600), color_scheme="dark",
            )
            assert TG._DOM_SESSION is not None and TG._DOM_SESSION.proc.poll() is None, "未真正使用常驻会话"
            assert sess == oneshot, f"常驻会话与一次性结果不一致：{sess} vs {oneshot}"
        finally:
            if orig_flag is None:
                os.environ.pop("HUOBAN_NO_DOM_SESSION", None)
            else:
                os.environ["HUOBAN_NO_DOM_SESSION"] = orig_flag
            _teardown_session()


def case_js_exception_behavior_matches() -> None:
    """JS 检查代码抛错时，两种模式都必须以 AssertionError 失败，不许静默放行。"""
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "p3.html"
        _write(page, "<!doctype html><html><head></head><body>x</body></html>")
        results = []
        for flag in ("1", None):
            old = os.environ.get("HUOBAN_NO_DOM_SESSION")
            if flag is None:
                os.environ.pop("HUOBAN_NO_DOM_SESSION", None)
            else:
                os.environ["HUOBAN_NO_DOM_SESSION"] = flag
            try:
                raised = False
                try:
                    TG._rendered_dom("1", "throw new Error('intentional-check-fail');", source=page)
                except AssertionError:
                    raised = True
                if flag is None:
                    assert TG._DOM_SESSION is not None and TG._DOM_SESSION.proc.poll() is None, "未真正使用常驻会话"
                results.append(raised)
            finally:
                if old is None:
                    os.environ.pop("HUOBAN_NO_DOM_SESSION", None)
                else:
                    os.environ["HUOBAN_NO_DOM_SESSION"] = old
        _teardown_session()
        assert results == [True, True], f"两种模式抛错行为不一致：{results}"


def case_session_auto_recovers_after_process_kill() -> None:
    """常驻 Node 进程被外部杀掉后，下一次 _rendered_dom 自动恢复并返回正确结果。"""
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "p4.html"
        _write(page, "<!doctype html><html><head></head><body><span id='s'>alive</span></body></html>")
        _teardown_session()
        try:
            TG._rendered_dom("1", "return document.getElementById('s').textContent;", source=page)
            first_pid = TG._DOM_SESSION.proc.pid
            TG._DOM_SESSION.proc.kill()
            TG._DOM_SESSION.proc.wait(timeout=10)
            val = TG._rendered_dom("1", "return document.getElementById('s').textContent;", source=page)
            assert val == "alive", f"恢复后返回值不对：{val}"
            assert TG._DOM_SESSION.proc.pid != first_pid, "进程被杀后未拉起新进程"
        finally:
            _teardown_session()


_CASES = [
    case_reuses_one_node_process_with_isolated_pages,
    case_session_matches_oneshot_on_viewport_theme_and_hover,
    case_js_exception_behavior_matches,
    case_session_auto_recovers_after_process_kill,
]


def main() -> int:
    failed = 0
    for case in _CASES:
        try:
            case()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
