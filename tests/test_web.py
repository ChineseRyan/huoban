"""网页版构建链的入库用例：不联网、不依赖私有运行时，纯标准库。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import build_web  # noqa: E402
import fetch_pyodide  # noqa: E402


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_bytes(data.encode("utf-8"))
    else:
        path.write_bytes(data)


def _fake_project(tmp: Path) -> tuple[Path, Path]:
    root = tmp / "project"
    ui_text = (
        '<!doctype html><html><head><style>:root{--serif:serif;}</style></head>'
        "<body>\n<script>\n(function () {\n  window.x = 1;\n})();\n"
        "</script></body></html>\n"
    )
    _write(root / "gui" / "ui.html", ui_text)
    _write(root / "platform_layer.py", "# platform layer\n")
    _write(root / "gui" / "assets" / "huoban.ico", b"ico-bytes")
    _write(root / "gui" / "assets" / "seal_plate_615x576.png", b"seal")
    _write(root / "gui" / "assets" / "textures" / "paper_light.png", b"texture")
    _write(root / "gui" / "assets" / "backgrounds" / "light_01.png", b"background")
    for name in build_web.GUI_MODULES:
        _write(root / "gui" / name, f"# gui {name}\n")
    _write(
        root / "gui" / "api.py",
        "_ABOUT_LINKS = {\n"
        '    "xiaohongshu": "https://example.test/x",\n'
        '    "github": "https://example.test/g",\n'
        '    "ifdian": "https://example.test/i",\n'
        "}\n"
        "MAX_INPUT_BYTES = 50 * 1024 * 1024\n",
    )
    for name in ("boot.js", "worker.js", "cover_canvas.js"):
        _write(root / "web" / name, f"// {name}\n")
    for name in ("web_boot.py", "web_api.py"):
        _write(root / "web" / "py" / name, f"# {name}\n")
    _write(root / "huoban" / "__init__.py", '__version__ = "9.8.7"\n')
    _write(root / "huoban" / "epub.py", "# epub\n")
    _write(root / "huoban" / "plugins" / "__init__.py", "# plugins\n")
    _write(root / "huoban" / "plugins" / "fonts.py", "# plugin fonts\n")
    runtime = tmp / "pyodide"
    for name in build_web.REQUIRED_RUNTIME:
        _write(runtime / name, f"runtime {name}".encode())
    return root, runtime


def case_build_web_is_reproducible_and_complete() -> None:
    with tempfile.TemporaryDirectory(prefix="t2e-web-build-") as td:
        tmp = Path(td)
        project_root, runtime = _fake_project(tmp)
        out_a = tmp / "out-a"
        out_b = tmp / "out-b"
        one = build_web.build(out_a, "/huoban/", runtime, project_root)
        two = build_web.build(out_b, "/huoban/", runtime, project_root)
        assert one["manifestSha256"] == two["manifestSha256"], (one, two)
        assert (one["files"], one["bytes"]) == (two["files"], two["bytes"]), (one, two)
        assert (out_a / "web" / "manifest.json").read_bytes() == (
            out_b / "web" / "manifest.json"
        ).read_bytes()
        for rel in (
            ".nojekyll",
            "index.html",
            "favicon.ico",
            "platform_layer.py",
            "web/boot.js",
            "web/worker.js",
            "web/manifest.json",
            "web/py/web_boot.py",
            "web/py/web_api.py",
            "web/cover_canvas.js",
            "huoban/__init__.py",
            "huoban/plugins/__init__.py",
            "huoban/plugins/fonts.py",
            "gui/api.py",
            "pyodide/pyodide.mjs",
        ):
            assert (out_a / rel).is_file(), f"构建缺少 {rel}"
        assert not (out_a / "fonts").exists(), "0.7.0 网页产物不得再随带字体"
        assert not any(p.name.lower().endswith((".ttf", ".otf", ".ttc")) for p in out_a.rglob("*"))
        assert (out_a / "favicon.ico").read_bytes() == b"ico-bytes"
        assert (out_a / "platform_layer.py").read_bytes() == b"# platform layer\n"
        manifest = json.loads((out_a / "web" / "manifest.json").read_bytes().decode("utf-8"))
        paths = {item["path"] for item in manifest["files"]}
        for rel in ("platform_layer.py", "web/worker.js", "web/cover_canvas.js",
                    "gui/api.py", "huoban/epub.py", "huoban/plugins/fonts.py"):
            assert rel in paths, f"manifest.files 缺少 {rel}"
        assert manifest["rootModules"] == ["platform_layer.py"], manifest["rootModules"]
        assert "plugins/fonts.py" in manifest["modules"], manifest["modules"]
        assert "fonts" not in manifest and "fontBase" not in manifest and "coverFonts" not in manifest
        assert manifest.get("phase") == "1f", manifest.get("phase")
        assert manifest.get("buildId"), manifest
        html_text = (out_a / "index.html").read_bytes().decode("utf-8")
        assert '<link rel="icon" href="/huoban/favicon.ico"' in html_text
        assert 'var base = "/huoban/";' in html_text
        assert "web/worker.js?v=" in html_text
        assert "web/manifest.json?v=" in html_text
        assert "web/cover_canvas.js?v=" in html_text
        assert "@font-face" not in html_text and "/fonts/" not in html_text
        assert "__HUOBAN_WEB_ENTRY__" in html_text


def case_build_web_reports_missing_runtime_file() -> None:
    with tempfile.TemporaryDirectory(prefix="t2e-web-missing-") as td:
        tmp = Path(td)
        project_root, runtime = _fake_project(tmp)
        missing_name = build_web.REQUIRED_RUNTIME[-1]
        (runtime / missing_name).unlink()
        try:
            build_web.build(tmp / "out", "", runtime, project_root)
            raised = ""
        except SystemExit as exc:
            raised = str(exc)
        assert missing_name in raised, f"缺运行时文件时没指出文件名：{raised}"


def case_build_web_cache_buster_changes_with_content() -> None:
    with tempfile.TemporaryDirectory(prefix="t2e-web-bust-") as td:
        tmp = Path(td)
        project_root, runtime = _fake_project(tmp)
        one = build_web.build(tmp / "a", "/huoban/", runtime, project_root)
        (project_root / "web" / "worker.js").write_bytes(b"// changed worker\n")
        two = build_web.build(tmp / "b", "/huoban/", runtime, project_root)
        assert one["buildId"] != two["buildId"], (one["buildId"], two["buildId"])
        html_a = (tmp / "a" / "index.html").read_text(encoding="utf-8")
        html_b = (tmp / "b" / "index.html").read_text(encoding="utf-8")
        assert one["buildId"] in html_a and two["buildId"] in html_b


def case_fetch_pyodide_pins_all_required_runtime_files() -> None:
    assert fetch_pyodide.DEFAULT_DIR == build_web.DEFAULT_RUNTIME
    for name in build_web.REQUIRED_RUNTIME:
        assert name in fetch_pyodide.FILES, f"fetch_pyodide 漏了运行时文件 {name}"
    for name, digest in fetch_pyodide.FILES.items():
        assert len(digest) == 64 and digest == digest.lower(), (name, digest)
        int(digest, 16)


def case_build_web_injects_static_about_payload() -> None:
    with tempfile.TemporaryDirectory(prefix="t2e-web-about-") as td:
        tmp = Path(td)
        project_root, runtime = _fake_project(tmp)
        out_dir = tmp / "out"
        build_web.build(out_dir, "/huoban/", runtime, project_root)
        html_text = (out_dir / "index.html").read_text(encoding="utf-8")
        m = re.search(
            r'manifestUrl: base \+ "web/manifest\.json\?v=" \+ buildId,\s*about:\s*(\{[^\n]*\})',
            html_text,
        )
        assert m, "index.html 里找不到注入的 about 静态数据"
        about = json.loads(m.group(1))
        assert isinstance(about, dict), f"构建配置缺 about 静态数据：{about}"
        assert about.get("version") == "9.8.7", about
        assert about.get("maxInputMb") == 50, about
        assert about.get("links") == {
            "xiaohongshu": "https://example.test/x",
            "github": "https://example.test/g",
            "ifdian": "https://example.test/i",
        }, about
        ticks = about.get("azw3Ticks") or {}
        assert ticks.get("epub") == {"checked": False, "locked": False}, ticks
        assert ticks.get("epub+azw3") == {"checked": True, "locked": False}, ticks
        assert ticks.get("azw3") == {"checked": True, "locked": True}, ticks


def case_static_about_payload_matches_python_sources() -> None:
    import gui.api as gapi
    import gui.prefs as gprefs
    import huoban

    payload = build_web.about_payload(ROOT)
    assert payload["version"] == huoban.__version__, payload
    assert payload["links"] == dict(gapi._ABOUT_LINKS), payload
    assert payload["maxInputMb"] == gapi.MAX_INPUT_BYTES // 1024 // 1024, payload
    for fmt in gprefs.FORMATS:
        assert payload["azw3Ticks"][fmt] == gprefs.azw3_checkbox(fmt), (fmt, payload)


class _SkippedCase(Exception):
    pass


def _resolve_node() -> str:
    node = shutil.which("node")
    if not node:
        raise _SkippedCase("找不到可用的 node")
    return node


def case_web_boot_about_is_answered_without_worker() -> None:
    node = _resolve_node()
    script = Path(__file__).resolve().parent / "web_boot_about_check.js"
    proc = subprocess.run(
        [node, str(script), str(ROOT / "web" / "boot.js")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        env={**os.environ},
    )
    assert proc.returncode == 0, f"boot.js 关于页主线程用例失败：\n{proc.stdout}\n{proc.stderr}"
    assert "ok web boot about no worker" in proc.stdout, proc.stdout


class _CtxResponse:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _copy_fail(src, dst):
    dst.write(b"partial-bytes")
    dst.flush()
    raise OSError("模拟网络中断")


def _copy_wrong(src, dst):
    dst.write(b"wrong-bytes")


def case_fetch_pyodide_cleans_partial_on_network_error() -> None:
    import hashlib
    from unittest import mock

    expected = hashlib.sha256(b"partial-pyodide-bytes").hexdigest()
    with tempfile.TemporaryDirectory(prefix="t2e-part-") as td:
        dest = Path(td)
        partial = dest / "pyodide.mjs.part"
        target = dest / "pyodide.mjs"
        with (
            mock.patch.object(fetch_pyodide.urllib.request, "urlopen", return_value=_CtxResponse()),
            mock.patch.object(fetch_pyodide.shutil, "copyfileobj", side_effect=_copy_fail),
        ):
            try:
                fetch_pyodide.fetch_one("pyodide.mjs", expected, dest, "https://example.invalid")
            except OSError:
                pass
            else:
                raise AssertionError("网络中断应抛 OSError")
        assert not partial.exists(), f"网络异常后 .part 残留：{partial}"
        assert not target.exists(), "未校验通过前不应落正式文件"

        with (
            mock.patch.object(fetch_pyodide.urllib.request, "urlopen", return_value=_CtxResponse()),
            mock.patch.object(fetch_pyodide.shutil, "copyfileobj", side_effect=_copy_wrong),
        ):
            try:
                fetch_pyodide.fetch_one("pyodide.mjs", expected, dest, "https://example.invalid")
            except SystemExit:
                pass
            else:
                raise AssertionError("SHA256 不符应退出")
        assert not partial.exists() and not target.exists()


def case_build_web_ignores_part_files_in_runtime() -> None:
    with tempfile.TemporaryDirectory(prefix="t2e-rt-part-") as td:
        runtime = Path(td)
        _write(runtime / "pyodide.mjs", b"good-mjs")
        first_files = [p.name for p in build_web.runtime_payload_files(runtime)]
        first_hash = build_web.compute_build_id(ROOT, runtime)
        _write(runtime / "pyodide.asm.wasm.part", b"unfinished-download")
        _write(runtime / "pyodide-lock.json.part", b"unfinished-lock")
        names = [p.name for p in build_web.runtime_payload_files(runtime)]
        assert names == first_files, f"runtime_payload_files 混入 .part：{names}"
        assert ".part" not in " ".join(names)
        assert build_web.compute_build_id(ROOT, runtime) == first_hash, ".part 残留改变了 buildId"


_CASES = [
    case_build_web_is_reproducible_and_complete,
    case_build_web_reports_missing_runtime_file,
    case_build_web_cache_buster_changes_with_content,
    case_fetch_pyodide_pins_all_required_runtime_files,
    case_build_web_injects_static_about_payload,
    case_static_about_payload_matches_python_sources,
    case_web_boot_about_is_answered_without_worker,
    case_fetch_pyodide_cleans_partial_on_network_error,
    case_build_web_ignores_part_files_in_runtime,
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
