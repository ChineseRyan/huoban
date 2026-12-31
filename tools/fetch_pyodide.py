"""为网页版构建显式取得 Pyodide 314.0.8 运行时，并校验每个文件的 SHA256。

运行时本体不入 git；`tools/build_web.py` 默认从这里下载到的目录读取。
下载缓存留在 `backups/pyodide-314.0.8/`（被 `.gitignore` 忽略），不删除。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "backups" / "pyodide-314.0.8"
BASE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"

FILES = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.js": "d4e1e0f06c29162eadf0c3f323c746884242b257d1faa94760442a4ac929e9a1",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
    "package.json": "cf0265c994f7de049944185538891e5d5c362ebef249e08b145ce64c3a562dd6",
    "pillow-12.2.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl": "e29838b7a756e4ee0f27a9cfa9a387ee0dfa2e9dd44be2dd595130b9f9d93ac3",
    "fonttools-4.62.1-py3-none-any.whl": "0d1516e073fd0a8d8e6d9af46417b6a26209a42518024a18f7085e72d2599605",
    "micropip-0.11.1-py3-none-any.whl": "e2d52886594fd4cd0d0847110a1c34ae0134d3a970eb4496d3b5eb31ee2d8af6",
    "packaging-26.1-py3-none-any.whl": "565acbbea54da30348b6d68b6a54373e6f777987db9f1db6966b4b3a5060d303",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_one(name: str, expected: str, destination: Path, base_url: str) -> None:
    target = destination / name
    if target.is_file() and sha256_file(target) == expected:
        print(f"已有且校验通过：{name}")
        return
    url = base_url.rstrip("/") + "/" + name
    partial = target.with_name(target.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "huoban-web-build"})
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=300) as response, partial.open("wb") as handle:
            shutil.copyfileobj(response, handle)
        actual = sha256_file(partial)
        if actual != expected:
            raise SystemExit(f"{name} SHA256 不符：期望 {expected}，实际 {actual}")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    print(f"已取得并校验：{name}（{target.stat().st_size} 字节）")


def fetch_all(destination: Path, base_url: str = BASE_URL) -> Path:
    destination = Path(destination).expanduser().resolve()
    for name, expected in FILES.items():
        fetch_one(name, expected, destination, base_url)
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="取得并校验网页版 Pyodide 314.0.8 运行时")
    parser.add_argument("--dir", default=str(DEFAULT_DIR), help="运行时输出目录（默认 backups/pyodide-314.0.8）")
    parser.add_argument("--base-url", default=BASE_URL, help="Pyodide full 运行时目录 URL")
    args = parser.parse_args(argv)
    destination = fetch_all(Path(args.dir), args.base_url)
    print(f"Pyodide 运行时齐备：{destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
