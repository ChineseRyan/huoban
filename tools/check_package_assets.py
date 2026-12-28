"""检查发行树或 wheel 是否带齐许可证、GUI 资源与三字体。

用法：
    python tools/check_package_assets.py --dist dist/huoban
    python tools/check_package_assets.py --wheel dist/huoban-0.4.2-py3-none-any.whl
    python tools/check_package_assets.py --wheel-dir dist
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))

from release_assets import missing_dist_assets, missing_wheel_assets  # noqa: E402


def _check_wheel(wheel: Path) -> int:
    with zipfile.ZipFile(wheel) as archive:
        missing = missing_wheel_assets(archive.namelist())
    if missing:
        print("wheel 缺少发行资源：", file=sys.stderr)
        for name in missing:
            print(f"  - {name}", file=sys.stderr)
        return 1
    print(f"wheel 发行资源齐全：{wheel}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="检查活板发行资产")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--dist", help="PyInstaller 的 huoban 目录")
    target.add_argument("--wheel", help="wheel 文件")
    target.add_argument("--wheel-dir", help="含唯一 wheel 的目录（不依赖 shell 通配符展开）")
    args = parser.parse_args()

    if args.dist:
        root = Path(args.dist)
        internal = root / "_internal" if (root / "_internal").is_dir() else root
        missing = missing_dist_assets(internal)
        if missing:
            print("缺少发行资产：", file=sys.stderr)
            for name in missing:
                print(f"  - {name}", file=sys.stderr)
            return 1
        if (internal / "fonts").exists():
            print("发行包不应包含字体目录：_internal/fonts/（0.7.0 起不再随包分发字体）", file=sys.stderr)
            return 1
        print(f"发行资产齐全：{root}")
        return 0

    if args.wheel_dir:
        directory = Path(args.wheel_dir)
        wheels = sorted(path for path in directory.glob("*.whl") if path.is_file())
        if not wheels:
            print(f"目录里没有 wheel：{directory}", file=sys.stderr)
            return 2
        if len(wheels) != 1:
            print(f"目录里有 {len(wheels)} 个 wheel，无法确定检查目标：{directory}", file=sys.stderr)
            return 2
        return _check_wheel(wheels[0])

    return _check_wheel(Path(args.wheel))


if __name__ == "__main__":
    raise SystemExit(main())
