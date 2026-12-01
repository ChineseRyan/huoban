"""版本一致性检查：给 CI 与发版前用。

查三处（缺一即非零退出）：
  1. `huoban/__init__.py` 的 `__version__`；
  2. `CHANGELOG.md` 最新一条 `## [x.y.z]`（必须与 1 相等）；
  3. 环境变量 `GITHUB_REF_NAME` 形如 `vX.Y.Z` 时（tag 构建），tag 版本也要相等。

`--require-tag` 用于发版构建：还要求 `GITHUB_REF_TYPE=tag`，且 tag 指向的提交
就是当前检出提交，防止把 HEAD 冒充版本提交。

不查 zip 文件名与 GitHub release —— 那些是发版动作，不是仓库状态的判据。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def package_version() -> str:
    text = (ROOT / "huoban" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match is None:
        raise SystemExit("huoban/__init__.py 里找不到 __version__")
    return match.group(1)


def changelog_version() -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(r"^## \[(\d+\.\d+\.\d+)\]", text, re.MULTILINE)
    if match is None:
        raise SystemExit("CHANGELOG.md 里找不到 `## [x.y.z]` 版本条目")
    return match.group(1)


def _git_commit(ref: str) -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", f"{ref}^{{commit}}"],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="检查活板版本、CHANGELOG 与发版 tag")
    parser.add_argument(
        "--require-tag",
        action="store_true",
        help="发版构建专用：必须是 vX.Y.Z tag，且 tag 指向当前检出提交",
    )
    args = parser.parse_args()
    version = package_version()
    log_version = changelog_version()
    problems: list[str] = []
    if version != log_version:
        problems.append(
            f"CHANGELOG 最新条目是 {log_version}，huoban/__init__.py 是 {version}",
        )
    ref = os.environ.get("GITHUB_REF_NAME", "")
    ref_type = os.environ.get("GITHUB_REF_TYPE", "")
    if args.require_tag:
        if ref_type != "tag" or not ref.startswith("v"):
            problems.append("发版构建必须由 vX.Y.Z tag 触发")
        elif ref[1:] != version:
            problems.append(f"tag {ref} 与 __version__ {version} 不一致")
        elif ref:
            head = _git_commit("HEAD")
            tagged = _git_commit(f"refs/tags/{ref}")
            if head is None or tagged is None:
                problems.append(f"无法核对 tag {ref} 指向的提交")
            elif head != tagged:
                problems.append(f"tag {ref} 指向 {tagged}，当前检出是 {head}")
    elif ref.startswith("v") and ref[1:] != version:
        problems.append(f"tag {ref} 与 __version__ {version} 不一致")
    if problems:
        print("版本不一致：", file=sys.stderr)
        for item in problems:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"版本一致：{version}" + (f"（tag {ref}）" if ref else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
