"""`gui/launcher.py` 的用例：自检的关键项判定 + 启动失败的日志。

跑法：`python tests/test_launcher.py`

为什么单独一个脚本：这两件事（R5-01 / R5-02）只发生在 `console=False` 的
打包版启动路径上，与界面数据层无关。判据都不是"有没有抛异常"，而是
"报告里的关键项 / 磁盘上的日志到底对不对"。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gui import launcher  # noqa: E402

_MISSING = object()


def _sandbox() -> Path:
    return Path(tempfile.mkdtemp(prefix="t2e-launcher-"))


class _Env:
    """把自检会动的全局状态存进/还原：日志目录、环境变量、`sys._MEIPASS`。

    `_selftest()` 用 `sys._MEIPASS` 找界面文件（打包版才设），测试里把它指到
    一个空目录就等于"包漏了 ui.html"。自检自己会改 HUOBAN_PREFS_PATH /
    HUOBAN_WORK_ROOT 且不还原，这里必须替它还原 —— 否则同进程后一条用例会
    读到上一条的沙箱。
    """

    def __init__(self, meipass: Path | None = None) -> None:
        self.root = _sandbox()
        self.meipass = meipass

    def __enter__(self) -> Path:
        self._log_dir = launcher._log_dir
        launcher._log_dir = lambda: self.root
        self._env = {
            key: os.environ.get(key)
            for key in ("HUOBAN_PREFS_PATH", "HUOBAN_WORK_ROOT")
        }
        self._had_meipass = hasattr(sys, "_MEIPASS")
        self._meipass = getattr(sys, "_MEIPASS", None)
        if self.meipass is not None:
            sys._MEIPASS = str(self.meipass)
        return self.root

    def __exit__(self, *exc_info) -> None:
        launcher._log_dir = self._log_dir
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if self._had_meipass:
            sys._MEIPASS = self._meipass
        else:
            sys.__dict__.pop("_MEIPASS", None)


def _selftest(root: Path):
    """跑一次自检，把 json 报告读回来拆成 {step_name: step}。"""
    code = launcher._selftest()
    report = json.loads(
        (root / "huoban-selftest.json").read_text(encoding="utf-8"),
    )
    steps = {item["step"]: item for item in report["steps"]}
    return code, report, steps


def case_selftest_fails_when_ui_html_is_missing() -> None:
    """R5-01 反向自证：包里的 ui.html 不存在 → ok:false、退出码非 0。

    原来 `s_resources` 把缺失写成 `False` 但不抛异常，`step()` 一律记成功，
    整体 `ok:true` 且 `main()` 返回 0 —— 双击 exe 没反应时，自检还写了一份
    "全部正常"的报告。
    """
    frozen = _sandbox() / "frozen"
    (frozen / "gui").mkdir(parents=True)  # 故意不放 ui.html
    with _Env(meipass=frozen) as root:
        code, report, steps = _selftest(root)

    assert code != 0, "ui.html 缺失时自检仍返回 0（假成功）"
    assert report["ok"] is False, report.get("ok")
    assert steps["resources"]["ok"] is False, steps["resources"]
    assert steps["resources"]["critical"] is True, steps["resources"]
    # 对照项：这是"因为 ui.html 缺失而失败"，不是整份自检本来就坏
    assert steps["imports"]["ok"] is True, steps["imports"]
    assert steps["pipeline"]["ok"] is True, steps["pipeline"].get("error")


def case_selftest_fails_when_webview_cannot_import() -> None:
    """R5-01 反向自证：`webview` 导入失败 → 自检必须失败，不能当成可选项。

    `s_imports` 把导入错误写成字符串（不抛），原来的 step() 只按"有没有抛异常"
    判成功。webview 是窗口本体，它导不进来时 exe 根本打不开界面。
    """
    saved = sys.modules.get("webview", _MISSING)
    sys.modules["webview"] = None  # 让 importlib.import_module("webview") 抛 ImportError
    try:
        with _Env() as root:
            code, report, steps = _selftest(root)
    finally:
        if saved is _MISSING:
            sys.modules.pop("webview", None)
        else:
            sys.modules["webview"] = saved

    assert code != 0, "webview 导不进来时自检仍返回 0（假成功）"
    assert report["ok"] is False, report.get("ok")
    assert steps["imports"]["ok"] is False, steps["imports"]
    assert steps["imports"]["detail"]["webview"] is not True, steps["imports"]
    # 对照项：其它关键项不该被带红
    assert steps["resources"]["ok"] is True, steps["resources"]
    assert steps["pipeline"]["ok"] is True, steps["pipeline"].get("error")


def _strings(value):
    """递归取出 JSON 报告里的字符串，避免 Windows 路径被转义后漏检。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def case_selftest_output_redacts_personal_paths() -> None:
    """发行自检的落盘报告与 stdout 都不能带用户名、用户目录或项目绝对路径。"""
    with _Env() as root:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            launcher._selftest()
        disk_text = (root / "huoban-selftest.json").read_text(encoding="utf-8")

    disk_report = json.loads(disk_text)
    stdout_report = json.loads(stdout.getvalue())
    forbidden = (Path.home().name, str(Path.home()), str(ROOT))
    for label, text in (("落盘报告", disk_text), ("stdout", stdout.getvalue())):
        for value in forbidden:
            assert value not in text, f"{label} 泄漏个人路径：{value}"
    for report in (disk_report, stdout_report):
        for value in _strings(report):
            for secret in forbidden:
                assert secret not in value, f"自检字段泄漏个人路径：{secret}"

    # 脱敏不能把诊断字段一起删掉：资源是否存在、大小等事实仍要可读。
    resources = {s["step"]: s for s in disk_report["steps"]}["resources"]["detail"]
    assert resources["ui_html"][1] is True, resources
    assert resources["ui_html"][2] > 0, resources


def case_e2e_inputs_are_explicit_and_not_personal() -> None:
    """e2e 的真实样本与浏览器只能由参数/环境变量提供，脚本不夹带私藏默认值。"""
    from tools import e2e_ui

    source = Path(e2e_ui.__file__).read_text(encoding="utf-8")
    # 用转义写旧值，避免回归用例自己把真实书名和本机路径又带回公开仓库。
    assert "\u9ad8\u5c14\u57fa-\u7ae5\u5e74" not in source, "e2e 仍硬编码真实书名"
    assert "D:\\software\\CentBrowser\\Application\\chrome.exe" not in source, (
        "e2e 仍硬编码本机浏览器路径"
    )

    root = _sandbox()
    sample = root / "sample.txt"
    sample.write_text("第一章 开始\n\n正文。\n", encoding="utf-8")
    chrome = root / "browser.exe"
    chrome.write_bytes(b"")
    saved = {
        key: os.environ.get(key)
        for key in ("HUOBAN_E2E_SAMPLE", "CHROME")
    }
    try:
        os.environ["HUOBAN_E2E_SAMPLE"] = str(sample)
        os.environ["CHROME"] = str(chrome)
        assert e2e_ui.find_sample() == sample
        assert e2e_ui.find_chrome() == str(chrome)
        assert e2e_ui.find_sample(str(sample)) == sample
        assert e2e_ui.find_chrome(str(chrome)) == str(chrome)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def case_frozen_selftest_requires_bundled_fonts() -> None:
    """0.7.0：frozen 自检不再要求随包字体；缺包内字体不失败。"""
    had = hasattr(sys, "frozen")
    saved = getattr(sys, "frozen", None)
    sys.frozen = True
    try:
        detail = {"serif": {"path": None, "bundled": False},
                  "release": {"bundled_fonts": False}}
        assert launcher._step_is_ok("fonts", detail), "缺随包字体不该再让自检失败"
    finally:
        if had:
            sys.frozen = saved
        else:
            sys.__dict__.pop("frozen", None)


def case_pipeline_selftest_rejects_bad_results() -> None:
    """B04：0 章、坏 EPUB、AZW3 不可用都不能让 pipeline 自检变绿。"""
    healthy = {
        "chapters": 2,
        "epub_bytes": 8576,
        "epub_entries": 9,
        "azw3": {"available": True, "bytes": 24154},
        "epub_import": {"chapters": 2},
        # 0.7.0 起字体链路仍留证据，另验证无选择时 fonts=True 正常降级
        "fonts": {"requested": True, "available": True, "embedded": 3, "font_face": 3},
        "no_selection": {"requested": True, "embedded": 0, "ok": True},
    }
    assert launcher._step_is_ok("pipeline", healthy), "正常 pipeline 应通过"
    for label, detail in (
        ("0 章", {**healthy, "chapters": 0}),
        ("坏 EPUB", {**healthy, "epub_bytes": 2, "epub_entries": 0}),
        ("AZW3 不可用", {**healthy, "azw3": {"available": False}}),
        ("没有字体证据", {k: v for k, v in healthy.items() if k != "fonts"}),
        ("字体没进包", {**healthy, "fonts": {
            "requested": True, "available": True, "embedded": 0, "font_face": 0}}),
        ("无选择降级失败", {**healthy, "no_selection": {
            "requested": True, "embedded": 1, "ok": False}}),
    ):
        assert not launcher._step_is_ok("pipeline", detail), f"{label} 仍判通过"


def case_epub_selftest_validation_rejects_truncated_file() -> None:
    """B04：自检必须真开 EPUB，两字节伪 ZIP 不能靠字节数蒙混过关。"""
    path = _sandbox() / "broken.epub"
    path.write_bytes(b"PK")
    try:
        launcher._validate_epub(path)
    except ValueError:
        pass
    else:
        raise AssertionError("截断 EPUB 没有触发自检失败")


def case_pipeline_selftest_covers_font_embedding() -> None:
    """A22：自检必须真跑一次带字体的打包，并把它纳入关键判定。"""
    with _Env() as root:
        code, report, steps = _selftest(root)

    pipeline = steps["pipeline"]
    assert pipeline["ok"] is True, pipeline.get("error")
    detail = pipeline.get("detail") or {}
    fonts = detail.get("fonts")
    assert isinstance(fonts, dict), f"自检没有报告字体链路：{detail}"
    assert fonts.get("requested") is True, fonts
    assert "embedded" in fonts and "font_face" in fonts, fonts
    if fonts.get("available"):
        assert fonts["embedded"] >= 1, f"带字体打包却没有字体条目：{fonts}"
        assert fonts["font_face"] >= 1, f"CSS 里没有 @font-face：{fonts}"
    else:
        assert fonts.get("degraded") is True, fonts
    assert (detail.get("no_selection") or {}).get("ok") is True, detail.get("no_selection")

    # 反向自证：丢掉字体证据的 pipeline 明细不许判过
    stripped = dict(detail)
    stripped.pop("fonts", None)
    assert launcher._step_is_ok("pipeline", stripped) is False, stripped


def case_startup_system_exit_writes_error_log() -> None:
    """R5-02：启动阶段 `SystemExit`（ui.html 读不出来）必须留下 huoban-error.log。

    `SystemExit` 不经过 `sys.excepthook`；`console=False` 时它连 stderr 都没有，
    进程就这么静默退掉。`main()` 必须显式接住并记日志。
    """
    import gui.app as app_mod

    root = _sandbox()
    real_log_dir = launcher._log_dir
    real_read_ui = app_mod._read_ui
    real_hook = sys.excepthook
    real_argv = sys.argv[:]
    saved_webview = sys.modules.get("webview", _MISSING)

    # 不打开真窗口：只要 create_window 之前 _read_ui() 抛错就够了。
    dummy = types.SimpleNamespace(
        create_window=lambda *a, **k: None,
        start=lambda *a, **k: None,
    )
    launcher._log_dir = lambda: root
    sys.modules["webview"] = dummy
    app_mod._read_ui = lambda: (_ for _ in ()).throw(
        SystemExit("界面文件读取失败：ui.html（找不到）"),
    )
    sys.argv = [sys.argv[0]]
    try:
        try:
            code = launcher.main()
        except SystemExit as exc:  # 没接住就是这条用例要抓的缺陷
            code = exc.code if isinstance(exc.code, int) else 1
    finally:
        launcher._log_dir = real_log_dir
        app_mod._read_ui = real_read_ui
        sys.excepthook = real_hook
        sys.argv = real_argv
        if saved_webview is _MISSING:
            sys.modules.pop("webview", None)
        else:
            sys.modules["webview"] = saved_webview

    assert code != 0, "启动失败却返回 0"
    log = root / "huoban-error.log"
    assert log.is_file(), "启动失败没有生成 huoban-error.log"
    text = log.read_text(encoding="utf-8")
    assert "界面文件读取失败" in text, f"日志里没有失败原因：{text[:300]}"


_CASES = [
    case_selftest_fails_when_ui_html_is_missing,
    case_selftest_fails_when_webview_cannot_import,
    case_selftest_output_redacts_personal_paths,
    case_e2e_inputs_are_explicit_and_not_personal,
    case_frozen_selftest_requires_bundled_fonts,
    case_pipeline_selftest_rejects_bad_results,
    case_epub_selftest_validation_rejects_truncated_file,
    case_pipeline_selftest_covers_font_embedding,
    case_startup_system_exit_writes_error_log,
]


def main() -> int:
    failed = 0
    for case in _CASES:
        try:
            case()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
