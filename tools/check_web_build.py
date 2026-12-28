#!/usr/bin/env python3
"""网页版构建自检：同一份源码构建两次，验证可复现与必要产物齐全。

用法：
    python -B tools/fetch_pyodide.py
    python -B tools/check_web_build.py

退出码：0 通过；1 构建失败或两次产物不一致；2 运行时缺失（构建脚本自身已给出缺件清单）。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_web  # noqa: E402

REQUIRED_OUTPUTS = (
    ".nojekyll",
    "index.html",
    "favicon.ico",
    "platform_layer.py",
    "web/boot.js",
    "web/worker.js",
    "web/cover_canvas.js",
    "web/manifest.json",
    "web/py/web_boot.py",
    "web/py/web_api.py",
    "huoban/__init__.py",
    "huoban/plugins/__init__.py",
    "huoban/plugins/fonts.py",
    "gui/api.py",
    "pyodide/pyodide.mjs",
)


REQUIRED_IN_MANIFEST = (
    "platform_layer.py",
    "web/worker.js",
    "web/cover_canvas.js",
    "web/py/web_api.py",
    "huoban/__init__.py",
    "huoban/plugins/fonts.py",
    "gui/api.py",
)


def _verify_manifest(out_dir: Path, manifest: dict, summary: dict) -> list[str]:
    problems = []
    paths = {item["path"] for item in manifest.get("files", [])}
    for required in REQUIRED_IN_MANIFEST:
        if required not in paths:
            problems.append(f"manifest.files 缺少：{required}")
    if manifest.get("rootModules") != ["platform_layer.py"]:
        problems.append(f"manifest.rootModules 不对：{manifest.get('rootModules')}")
    if not manifest.get("guiModules"):
        problems.append("manifest.guiModules 为空")
    for forbidden in ("fonts", "fontBase", "coverFonts"):
        if forbidden in manifest:
            problems.append(f"manifest 不应再含字体字段：{forbidden}")
    if (out_dir / "fonts").exists():
        problems.append("产物不应再包含 fonts/ 目录")
    if not manifest.get("buildId"):
        problems.append("manifest 缺少 buildId（缓存击穿版本）")
    if summary.get("files") != len(manifest.get("files", [])) + 1:
        problems.append("构建摘要的 files 数与 manifest 不一致")
    return problems


def verify(out_dir: Path, summary: dict) -> list[str]:
    problems = [
        f"缺少产物：{name}" for name in REQUIRED_OUTPUTS if not (out_dir / name).is_file()
    ]
    manifest = json.loads((out_dir / "web" / "manifest.json").read_bytes().decode("utf-8"))
    problems.extend(_verify_manifest(out_dir, manifest, summary))
    index_bytes = (out_dir / "index.html").read_bytes()
    for marker in (b'<link rel="icon"', b"__HUOBAN_WEB_ENTRY__"):
        if marker not in index_bytes:
            problems.append(f"index.html 缺少标记：{marker.decode()}")
    return problems


def check(runtime_dir: Path) -> dict:
    failures: list[str] = []
    if not runtime_dir.is_dir():
        return {"ok": False, "exit": 2, "reason": f"Pyodide 运行时目录不存在：{runtime_dir}；先跑 tools/fetch_pyodide.py"}
    with tempfile.TemporaryDirectory(prefix="huoban-web-check-") as tmp:
        first = Path(tmp) / "a"
        second = Path(tmp) / "b"
        try:
            one = build_web.build(first, "", runtime_dir, ROOT)
            two = build_web.build(second, "", runtime_dir, ROOT)
        except SystemExit as exc:
            return {"ok": False, "exit": 2, "reason": str(exc)}
        if one["manifestSha256"] != two["manifestSha256"]:
            failures.append(
                f"两次构建 manifest 不一致：{one['manifestSha256']} != {two['manifestSha256']}"
            )
        if (one["files"], one["bytes"]) != (two["files"], two["bytes"]):
            failures.append("两次构建的 files/bytes 不一致")
        failures.extend(verify(first, one))
    if failures:
        return {"ok": False, "exit": 1, "reason": "；".join(failures)}
    return {
        "ok": True,
        "exit": 0,
        "reason": f"网页版构建可复现：files={one['files']} bytes={one['bytes']} manifest={one['manifestSha256']}",
        "files": one["files"],
        "bytes": one["bytes"],
        "manifestSha256": one["manifestSha256"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="网页版构建可复现自检")
    parser.add_argument("--pyodide", default="", help="Pyodide 运行时目录（默认 tools/build_web.py 的默认目录）")
    args = parser.parse_args(argv)
    runtime_dir = (
        Path(args.pyodide).expanduser().resolve() if args.pyodide else build_web.DEFAULT_RUNTIME
    )
    result = check(runtime_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["exit"])


if __name__ == "__main__":
    raise SystemExit(main())
