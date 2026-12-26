"""网页版构建链的入库用例：不联网、不依赖私有运行时，纯标准库。"""

from __future__ import annotations

import json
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
        '<!doctype html><html><head><style>'
        "@font-face{font-family:'Noto Serif SC';"
        'src: url("../fonts/NotoSerifCJKsc-Regular.otf") format("opentype");}'
        "</style></head><body>\n<script>\n(function () {\n  window.x = 1;\n})();\n"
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
    for name in ("boot.js", "worker.js"):
        _write(root / "web" / name, f"// {name}\n")
    for name in ("web_boot.py", "web_api.py"):
        _write(root / "web" / "py" / name, f"# {name}\n")
    _write(root / "huoban" / "__init__.py", '__version__ = "0.0.0"\n')
    _write(root / "huoban" / "epub.py", "# epub\n")
    for name in build_web.FONT_MASTERS:
        _write(root / "fonts" / name, f"font {name}".encode())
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
            "huoban/__init__.py",
            "gui/api.py",
            "pyodide/pyodide.mjs",
        ):
            assert (out_a / rel).is_file(), f"构建缺少 {rel}"
        assert (out_a / "favicon.ico").read_bytes() == b"ico-bytes"
        assert (out_a / "platform_layer.py").read_bytes() == b"# platform layer\n"
        manifest = json.loads((out_a / "web" / "manifest.json").read_bytes().decode("utf-8"))
        paths = {item["path"] for item in manifest["files"]}
        for rel in ("platform_layer.py", "web/worker.js", "gui/api.py", "huoban/epub.py"):
            assert rel in paths, f"manifest.files 缺少 {rel}"
        assert manifest["rootModules"] == ["platform_layer.py"], manifest["rootModules"]
        html_text = (out_a / "index.html").read_bytes().decode("utf-8")
        assert '<link rel="icon" href="/huoban/favicon.ico"' in html_text
        assert 'var base = "/huoban/";' in html_text
        assert '"web/worker.js"' in html_text
        assert 'src: url("/huoban/fonts/NotoSerifCJKsc-Regular.otf")' in html_text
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


def case_fetch_pyodide_pins_all_required_runtime_files() -> None:
    assert fetch_pyodide.DEFAULT_DIR == build_web.DEFAULT_RUNTIME
    for name in build_web.REQUIRED_RUNTIME:
        assert name in fetch_pyodide.FILES, f"fetch_pyodide 漏了运行时文件 {name}"
    for name, digest in fetch_pyodide.FILES.items():
        assert len(digest) == 64 and digest == digest.lower(), (name, digest)
        int(digest, 16)


_CASES = [
    case_build_web_is_reproducible_and_complete,
    case_build_web_reports_missing_runtime_file,
    case_fetch_pyodide_pins_all_required_runtime_files,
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
