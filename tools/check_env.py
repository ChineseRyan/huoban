#!/usr/bin/env python3
r"""查工具装没装：先看 PATH，再查 host-env.md 里登记的绝对路径。

用法：
    python -B tools/check_env.py ruff
    python -B tools/check_env.py python git gh
    python -B tools/check_env.py ruff --json

事实来源只有一份：`C:\Users\Ryan\.dsh\knowledge\host-env.md` 的
「运行时与工具」表格。脚本里**不抄**任何工具路径 —— 路径变了只改那个文件
（台账 `docs/rule-enforcement-ledger.md` 的原话：别把绝对路径硬编码进所有
脚本，路径会变，反而制造新的失败）。表里的 `*` 按 glob 展开：ruff 装在 VS Code
扩展目录里，目录名带版本号，只有按前缀找才不会因为扩展升级就报「没装」。

**为什么要有它**：`Get-Command` / `shutil.which` 只扫 PATH，本机 ruff 不在 PATH，
照着 PATH 查会得出「ruff 没装」的错结论（见 host-env.md 的脚注）。

退出码：
    0  全部 found
    1  有 missing（含「host-env.md 里没有这个工具」—— 不许静默当成没装）
    2  环境错误：读不到 host-env.md，或「运行时与工具」表格解析不出工具
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import shutil
import sys
from pathlib import Path

HOST_ENV = Path(r"C:\Users\Ryan\.dsh\knowledge\host-env.md")
SECTION_TITLE = "运行时与工具"
_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def load_tool_table(path: Path = HOST_ENV) -> dict[str, list[str]]:
    """从 host-env.md 的「运行时与工具」表解析 {工具名: [登记路径, ...]}。

    只认表格行；路径取单元格里反引号包起来、且以盘符开头的第一个片段
    （ruff 那一行还有别的反引号片段，比如扩展目录的前缀，不能拿来当路径）。
    解析不出来抛 ValueError —— 调用方负责报错，不许静默返回空表。
    """
    text = path.read_text(encoding="utf-8")
    marker = f"## {SECTION_TITLE}"
    start = text.find(marker)
    if start < 0:
        raise ValueError(f"{path} 里找不到「{SECTION_TITLE}」一节")
    rest = text[start + len(marker):]
    end = rest.find("\n## ")
    section = rest if end < 0 else rest[:end]

    table: dict[str, list[str]] = {}
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        name = cells[0].strip("*").strip()
        if not name or name == "工具" or set(name) <= set("-: "):
            continue
        paths = [
            item
            for item in re.findall(r"`([^`]+)`", cells[-1])
            if _DRIVE_PATH.match(item)
        ]
        table[name] = paths
    if not table:
        raise ValueError(f"{path} 的「{SECTION_TITLE}」表格里解析不出任何工具")
    return table


def _expand(raw: str) -> list[str]:
    """登记路径里的 `*` 按 glob 展开（ruff 的扩展目录名带版本号）。"""
    if "*" in raw:
        return sorted(glob.glob(raw))
    return [raw]


def _match_tool(name: str, table: dict[str, list[str]]) -> str | None:
    """输入名 → 表里的工具名；认不出返回 None。"""
    key = name.casefold()
    for tool in table:
        if tool.casefold() == key:
            return tool
    # 简称：node → Node.js、py → py 启动器
    for tool in table:
        low = tool.casefold()
        if low.startswith(key + ".") or low.startswith(key + " "):
            return tool
    # 按登记路径的文件名反查：pwsh → pwsh.exe 那一行
    for tool, paths in table.items():
        for raw in paths:
            stem = Path(raw).name.split(".")[0].casefold()
            if stem == key:
                return tool
    return None


def resolve_tool(name: str, table: dict[str, list[str]]) -> dict:
    """查一个工具：PATH 优先，其次 host-env.md 的登记路径。

    返回 {"name", "status": "found"|"missing", ...}。found 带真实路径与来源；
    missing 带原因（表格里没有 / 有登记但都没找到）。
    """
    found = shutil.which(name)
    if found:
        return {"name": name, "status": "found", "path": found, "source": "PATH"}
    tool = _match_tool(name, table)
    if tool is None:
        return {
            "name": name,
            "status": "missing",
            "reason": "host-env.md 里没有这个工具",
        }
    registered = table[tool]
    for raw in registered:
        for candidate in _expand(raw):
            if Path(candidate).is_file():
                return {
                    "name": name,
                    "status": "found",
                    "path": candidate,
                    "source": "host-env.md",
                    "tool": tool,
                }
    return {
        "name": name,
        "status": "missing",
        "reason": f"host-env.md 登记为「{tool}」，但 PATH 与登记路径都找不到",
        "registered": registered,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="查工具装没装：PATH + host-env.md 登记的绝对路径",
    )
    parser.add_argument("tools", nargs="+", metavar="工具", help="工具名，可以给多个")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument(
        "--host-env",
        default=str(HOST_ENV),
        help="host-env.md 的路径（默认 %(default)s）",
    )
    args = parser.parse_args(argv)

    try:
        table = load_tool_table(Path(args.host_env))
    except OSError as exc:
        print(f"读不到 host-env.md：{args.host_env}（{exc}）", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2

    results = [resolve_tool(name, table) for name in args.tools]
    found = [item for item in results if item["status"] == "found"]
    missing = [item for item in results if item["status"] != "found"]

    if args.json:
        print(
            json.dumps(
                {"ok": not missing, "found": found, "missing": missing},
                ensure_ascii=False,
                indent=2,
            ),
        )
    else:
        for item in results:
            if item["status"] == "found":
                print(f"found\t{item['name']}\t{item['path']}\t[{item['source']}]")
            else:
                print(f"missing\t{item['name']}\t{item['reason']}")
        print(f"\n{len(found)} found, {len(missing)} missing")

    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
