#!/usr/bin/env python3
r"""`todo/` 目录状态：文件清单 + 版本文件未关闭条目数（只认目录文件，不读 README 状态声明）。

为什么做这个（`docs/rule-enforcement-ledger.md` 那条「没人拦」的规矩）：
`todo/` 被 `.gitignore` 忽略，`git status` 看不见它——「git status 没变化」不等于
「文件没改」。这个工具把「todo 到底清空没有」变成一条命令。

## 列什么
每个文件：文件名、修改时间（ISO，本地时区）、行数、SHA256、`open_entries` / `closed_entries`。
`README.md` 是说明文档，不计入条目数。`--json` 输出机器可读结果。

## 怎么判断当前版本（只认文件，不让 README 写死状态）
`todo/README.md` 不写「当前有没有进行中版本」这类随时间变化的状态，因此本脚本不解析 README 正文：

- 读源码 `huoban/__init__.py` 的 `__version__`（`repo_version`）；
- `todo/<__version__>.md` 存在（`repo_current_version_file_exists`）时，`in_progress` 为 `True`，
  `current_version_file` 为该文件；否则两者分别为 `False` / `None`，**不拿其它版本号文件冒充当前版本**；
- 其余所有 `x.y.z.md` 版本文件（如滞后未归档或后续预排的文件）一律放进 `other_version_files`，
  附各自 `open_entries`，供汇报和人工核对——不猜测它们是「暂停」「待研究」还是「残留」；
- `highest_versioned_file` 只是按 `(major, minor, patch)` 数值比出来的最大版本文件名，供对照。

## 怎么数「未关闭的条目」
- `### ...` 小标题（不含 `## ` 总标题）、`- **...**` 列表项或 `- [ ]` 类 checkbox 算条目；
- 带 `[x]` / `[-]` / `[/]` 或「已关闭 / 已完成 / 已归档」标记的算已关闭，其余算未关闭；
- `version_open_entries` 只汇总 `x.y.z.md` 版本文件的未关闭条目（发版/归档核对用这个口径）；
- `total_open_entries` 汇总除 README 外各文件（含 `长期计划.md` 等）的未关闭条目。

## 退出码
`0` 正常；`todo/` 目录不存在或读不了（或用 `--todo-dir` 指到不存在目录）→ 非零（2）。
`scan` 只返回数据不 print；打印只在 `_print_table` 与 `main`。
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
_ENTRY_RE = re.compile(
    r"(?m)^###\s+\S.*$|^[-*]\s+\*\*.*$|^[-*]\s+\[[ xX\-/]\]\s+\S.*$",
)
_CLOSED_RE = re.compile(r"\[[xX\-/]\]|已关闭|已完成|已归档|\[done\]|\[DONE\]", re.IGNORECASE)


def _version_key(name: str) -> tuple[int, int, int] | None:
    m = _VERSION_RE.match(name)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def read_repo_version(init_path: Path = HUOBAN_INIT) -> str | None:
    """读源码 huoban/__init__.py 的 __version__（不是远端线上 Release 版本）。"""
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


def _entry_counts(text: str, is_readme: bool) -> tuple[int, int]:
    if is_readme:
        return 0, 0
    matches = list(_ENTRY_RE.finditer(text))
    closed_n = sum(1 for m in matches if _CLOSED_RE.search(m.group(0)))
    return len(matches) - closed_n, closed_n


def scan(todo_dir: Path, repo_version: str | None) -> dict:
    """扫 `todo_dir` 返回状态字典，不 print，也不读 `todo/README.md` 判断状态。"""
    files = sorted(todo_dir.iterdir(), key=lambda p: p.name)
    entries = []
    versioned = []
    for p in files:
        if not p.is_file():
            continue
        data = p.read_bytes()
        text = data.decode("utf-8", errors="replace")
        mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
        is_readme = p.name.lower() == "readme.md"
        open_n, closed_n = _entry_counts(text, is_readme)
        entries.append({
            "name": p.name,
            "mtime": mtime,
            "lines": _line_count(text),
            "sha256": _sha256(data),
            "open_entries": open_n,
            "closed_entries": closed_n,
            "total_entries": open_n + closed_n,
            "is_versioned": _version_key(p.name) is not None,
            "is_readme": is_readme,
        })
        key = _version_key(p.name)
        if key is not None:
            versioned.append((key, p.name))

    versioned.sort()
    highest_versioned = versioned[-1][1] if versioned else None
    repo_current_name = f"{repo_version}.md" if repo_version else None
    repo_current_exists = bool(repo_current_name) and (todo_dir / repo_current_name).is_file()
    current_version_file = repo_current_name if repo_current_exists else None
    current_open = next((e["open_entries"] for e in entries if e["name"] == current_version_file), 0)

    return {
        "todo_dir": str(todo_dir),
        "repo_version": repo_version,
        "repo_current_version_file": repo_current_name,
        "repo_current_version_file_exists": repo_current_exists,
        "highest_versioned_file": highest_versioned,
        "current_version_file": current_version_file,
        "in_progress": repo_current_exists,
        "open_entries_current_version": current_open,
        "version_open_entries": sum(e["open_entries"] for e in entries if e["is_versioned"]),
        "total_open_entries": sum(e["open_entries"] for e in entries if not e["is_readme"]),
        "other_version_files": [
            {"name": e["name"], "open_entries": e["open_entries"]}
            for e in entries if e["is_versioned"] and e["name"] != current_version_file
        ],
        "file_count": len(entries),
        "files": entries,
    }


def _row_tags(f: dict, result: dict) -> str:
    tags = []
    if f["is_readme"]:
        tags.append("说明(不计条目)")
    if f["is_versioned"]:
        tags.append("版本文件")
    if f["name"] == result["current_version_file"]:
        tags.append("**当前版本**")
    return ", ".join(tags)


def _print_table(result: dict) -> None:
    print(f"todo 目录：{result['todo_dir']}")
    print(f"源码 `__version__`={result['repo_version']}；版本文件未关闭合计 {result['version_open_entries']} 条；"
          f"全目录未关闭（不含 README）{result['total_open_entries']} 条。")
    print("| 文件 | 修改时间 | 行数 | SHA256 | 条目(未关闭/已关闭) | 备注 |")
    print("|---|---|---|---|---|---|")
    for f in result["files"]:
        print(f"| {f['name']} | {f['mtime']} | {f['lines']} | `{f['sha256']}` | "
              f"{f['open_entries']}/{f['closed_entries']} | {_row_tags(f, result)} |")
    print()
    status_word = "存在" if result["in_progress"] else "不存在"
    print(f"结论：`todo/{result['repo_current_version_file']}` {status_word}（以源码 `__version__` 对应文件为准）；"
          f"该文件未关闭 {result['open_entries_current_version']} 条。")
    if result["other_version_files"]:
        print("另有未对应当前 `__version__` 的版本文件（可能是未归档残留或后续版本预排，需人工核对）：")
        for item in result["other_version_files"]:
            print(f"- `{item['name']}`：未关闭 {item['open_entries']} 条")


def main(argv: list[str] | None = None) -> int:
    """命令行入口：输出 `todo/` 文件状态。"""
    ap = argparse.ArgumentParser(description="todo/ 目录状态：文件清单 + 版本文件未关闭条目数（只认文件）")
    ap.add_argument("--todo-dir", default=str(TODO), help=f"todo 目录（默认 {TODO}）；反证可指到别处，不污染真 todo/")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ns = ap.parse_args(argv)

    todo_dir = Path(ns.todo_dir)
    if not todo_dir.is_dir():
        print(f"环境错误：todo 目录不存在或读不了：{todo_dir}", file=sys.stderr)
        return 2
    try:
        result = scan(todo_dir, read_repo_version())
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
