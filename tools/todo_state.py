#!/usr/bin/env python3
r"""`todo/` 目录状态：每个文件的名/改时/行数/SHA256 + 标出「当前版本」+ 数未关闭条目。

为什么做这个（`docs/rule-enforcement-ledger.md` 那条「没人拦」的规矩）：
`todo/` 被 `.gitignore` 忽略，`git status` 看不见它——「git status 没变化」不等于
「文件没改」。这个工具把「todo 到底清空没有」变成一条命令。

## 列什么
每个文件：文件名、修改时间（ISO，本地时区）、行数（按 `\n` 分行，末行无换行也算一行）、
SHA256（十六进制小写）。`--json` 可选。

## 怎么判断「当前版本」（写清依据，稳的选法）
**文档是事实来源**：`todo/README.md` 明写「**当前版本号以线上仓库版本号为准**」+
「**同一时刻只维护当前版本一个文件**」+「**当前没有进行中的版本**」。脚本读：

- **线上仓库版本号 `__version__`**（`huoban/__init__.py`，`__version__ = "x.y.z"`）；
- `todo/<__version__>.md` 这份对应文件是否存在（`repo_current_version_file`）；
- `readme_no_current_version`：`todo/README.md` 是否声明「当前没有进行中的版本」；
- 兜底/对照 `highest_versioned_file`：按**文件名 `x.y.z.md` 规则找最大语义化版本**那份
  （`_VERSION_RE`，`(major,minor,patch)` 三元组数值比，不是字符串比），和 `README` 列表
  `0.5.0/0.6.0 暂停·待研究` 区分——`highest_versioned` **不等于**「进行中」。

**「当前版本」/`current_version_file`**：优先 `todo/<__version__>.md`（线上版本号对应）；
不存在时若有 `highest_versioned` 仍单独列出，**不自动当成「进行中」**。
**`in_progress`（当前版本文件是否还存在）**：以 `repo_current_version_file.exists()` 为准——
**`__version__` 对应 `todo/<__version__>.md` 存在 → 进行中；不存在 → `当前没有进行中的版本`**
（当前就是这个：`__version__=0.4.5`、`todo/0.4.5.md` 不存在；`todo/0.5.0.md` 是暂停、
`todo/0.6.0.md` 是待研究、不算进行中）。**不**把「最大版本号文件」当进行中，也**不**单看
README 那句话，而是看真实文件 + 版本号 + README 三者对照。`readme_no_current_version` 单独输出。

## 怎么数「未关闭的条目」（条目格式）
照 `todo/` 既有格式。一个条目是：
- `### ...` 小标题（不含 `## ` 版本总标题），或
- `- **...**` 开头的列表项，或
- `- [ ]` / `- [x]` checkbox 项。
**未关闭** = 不带「已关闭/已完成/已归档/`[x]`/`[X]`/`[-]`/`[/]`」标记的条目。
`todo/` 规矩：已完成的条目不占本目录（整条归档到私有库）；`0.5.0`「暂停、条目保留不推进」
的条目**仍在文件里、仍算未关闭**；`0.6.0`「待研究」条目也算未关闭（不是进行中）。**不**把
`- [x]` 已完成的算进去；`- [ ]` 未勾的算未关闭。

## 退出码
`0` 正常；`todo/` 目录不存在或读不了（或用 `--todo-dir` 指到不存在目录）→ **非零**。
反证用 `--todo-dir` 指到别处模拟，**不污染真 `todo/`**。库代码只返回数据；打印只在本入口。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TODO = ROOT / "todo"
HUOBAN_INIT = ROOT / "huoban" / "__init__.py"

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)\.md$")
_VERSION_ASSIGN_RE = re.compile(r'__version__\s*=\s*["\'](\d+\.\d+\.\d+)["\']')

# 一个「条目」：### 小标题 / - **...** / - [ ] / - [x]（不含 `## ` 版本总标题）
_ENTRY_RE = re.compile(
    r"(?m)^###\s+\S.*$|^[-*]\s+\*\*.*$|^[-*]\s+\[[ xX\-/]\]\s+\S.*$",
)
# 「未关闭」的反向标记：带这些就算已关闭
_CLOSED_RE = re.compile(r"\[[xX\-/]\]|已关闭|已完成|已归档|\[done\]|\[DONE\]", re.IGNORECASE)

_README_NO_CURRENT_RE = re.compile(r"当前没有进行中的版本")


def _version_key(name: str) -> tuple[int, int, int] | None:
    m = _VERSION_RE.match(name)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def read_repo_version(init_path: Path = HUOBAN_INIT) -> str | None:
    """线上仓库版本号 `__version__`（huoban/__init__.py）。"""
    try:
        text = init_path.read_text(encoding="utf-8")
    except OSError:
        return None
    m = _VERSION_ASSIGN_RE.search(text)
    return m.group(1) if m else None


def _line_count(text: str) -> int:
    if text == "":
        return 0
    n = text.count("\n")
    return n if text.endswith("\n") else n + 1


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _readme_no_current(todo_dir: Path) -> bool:
    readme = todo_dir / "README.md"
    try:
        return bool(_README_NO_CURRENT_RE.search(readme.read_text(encoding="utf-8")))
    except OSError:
        return False


def scan(todo_dir: Path, repo_version: str | None) -> dict:
    """扫 `todo_dir`，返回数据（不 print）。"""
    files = sorted(todo_dir.iterdir(), key=lambda p: p.name)
    entries = []
    versioned = []  # (key, name)
    for p in files:
        if not p.is_file():
            continue
        data = p.read_bytes()
        text = data.decode("utf-8", errors="replace")
        mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
        open_entries = [m.group(0).strip() for m in _ENTRY_RE.finditer(text) if not _CLOSED_RE.search(m.group(0))]
        closed_entries = [m.group(0).strip() for m in _ENTRY_RE.finditer(text) if _CLOSED_RE.search(m.group(0))]
        entries.append({
            "name": p.name,
            "mtime": mtime,
            "lines": _line_count(text),
            "sha256": _sha256(data),
            "open_entries": len(open_entries),
            "closed_entries": len(closed_entries),
            "total_entries": len(open_entries) + len(closed_entries),
            "is_versioned": _version_key(p.name) is not None,
            "is_readme": p.name.lower() == "readme.md",
        })
        key = _version_key(p.name)
        if key is not None:
            versioned.append((key, p.name))

    versioned.sort()
    highest_versioned = versioned[-1][1] if versioned else None
    repo_current_name = f"{repo_version}.md" if repo_version else None
    repo_current_exists = bool(repo_current_name) and (todo_dir / repo_current_name).is_file()
    readme_no_current = _readme_no_current(todo_dir)
    # 「进行中」的两种成立方式（都不是单看 README 那句话，而是看真实文件 + 版本号 + README 对照）：
    #   a) 线上版本号对应 `todo/<__version__>.md` 存在（README 的「当前版本号以线上仓库版本号为准」）；或
    #   b) 有最大语义化版本号 `x.y.z.md`，且没有任何东西声明「当前没有进行中的版本」
    #      （README 没说无进行中、且无 `__version__` 对应文件占据当前）。
    # 当前仓库：`__version__`=0.4.5、无 `todo/0.4.5.md`、README 声明无进行中、
    # `todo/0.5.0.md` 暂停 / `todo/0.6.0.md` 待研究 → 不进行中。
    in_progress = repo_current_exists or (highest_versioned is not None and not readme_no_current and not repo_current_exists)
    # 当前版本文件：优先 线上版本号对应 `todo/<__version__>.md`；否则若进行中取最大版本号文件。
    current_version_file = repo_current_name if repo_current_exists else (highest_versioned if in_progress else None)
    current = next((e for e in entries if e["name"] == current_version_file), None)
    open_current = current["open_entries"] if current else 0
    total_open = sum(e["open_entries"] for e in entries)

    return {
        "todo_dir": str(todo_dir),
        "repo_version": repo_version,
        "repo_current_version_file": repo_current_name,
        "repo_current_version_file_exists": repo_current_exists,
        "highest_versioned_file": highest_versioned,
        "readme_no_current_version": readme_no_current,
        "current_version_file": current_version_file,
        "in_progress": in_progress,
        "open_entries_current_version": open_current,
        "total_open_entries": total_open,
        "file_count": len(entries),
        "files": entries,
    }


def _print_table(result: dict) -> None:
    print(f"todo 目录：{result['todo_dir']}")
    print(f"文件数：{result['file_count']}；线上版本号 `__version__`={result['repo_version']}；"
          f"当前版本文件={result['current_version_file'] or '(无)'}；"
          f"最大版本号文件={result['highest_versioned_file'] or '(无)'}；"
          f"README 声明无进行中={result['readme_no_current_version']}")
    print("| 文件 | 修改时间 | 行数 | SHA256 | 条目(未关闭/已关闭) | 备注 |")
    print("|---|---|---|---|---|---|")
    for f in result["files"]:
        tags = []
        if f["is_readme"]:
            tags.append("README")
        if f["is_versioned"]:
            tags.append("版本文件")
        if f["name"] == result["current_version_file"]:
            tags.append("**当前版本**")
        if f["name"] == result["highest_versioned_file"] and f["name"] != result["current_version_file"]:
            tags.append("最大版本(非进行中)")
        print(f"| {f['name']} | {f['mtime']} | {f['lines']} | `{f['sha256']}` | "
              f"{f['open_entries']}/{f['closed_entries']} | {', '.join(tags)} |")
    print()
    if result["in_progress"]:
        print(f"结论：**当前版本文件 `todo/{result['current_version_file']}` 存在（进行中）**；"
              f"未关闭条目 {result['open_entries_current_version']} 条；全目录未关闭 {result['total_open_entries']} 条。")
    else:
        print(f"结论：**当前没有进行中的版本**（`__version__`={result['repo_version']}，"
              f"`todo/{result['repo_current_version_file']}` 不存在；README 声明无进行中={result['readme_no_current_version']}；"
              f"最大版本号文件 {result['highest_versioned_file'] or '(无)'} 是暂停/待研究、不算进行中）；"
              f"全目录未关闭条目 {result['total_open_entries']} 条。")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="todo/ 目录状态：文件清单 + 当前版本 + 未关闭条目数")
    ap.add_argument("--todo-dir", default=str(TODO), help=f"todo 目录（默认 {TODO}）；反证可指到别处，不污染真 todo/")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ns = ap.parse_args(argv)

    todo_dir = Path(ns.todo_dir)
    if not todo_dir.is_dir():
        print(f"环境错误：todo 目录不存在或读不了：{todo_dir}", file=sys.stderr)
        return 2
    try:
        todo_dir.iterdir()
    except OSError as exc:
        print(f"环境错误：todo 目录读不了：{todo_dir}（{exc}）", file=sys.stderr)
        return 2

    repo_version = read_repo_version()
    try:
        result = scan(todo_dir, repo_version)
    except OSError as exc:
        print(f"环境错误：读 todo/ 失败：{exc}", file=sys.stderr)
        return 2

    if ns.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_table(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
