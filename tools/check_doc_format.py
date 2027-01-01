#!/usr/bin/env python3
r"""现行制度文档硬格式门禁：标题不写序号、引用写标题名、不写代码行号定位。

扫描范围（`DEFAULT_DOCS`）只含现行有效的规则与管理文档：
- 历史快照（`decisions-*`、`release-record-*`、`scope-*`、`test-plan-*` 等）不扫；
- `docs/gui-design.md` 是 `docs/README.md` 注明「带病上岗」的设计意图对照文档，
  故意保留当时的视图数与定位写法作证据，**不纳入默认清单**；
- `todo/README.md` 被 gitignore（CI 无此文件），存在时才检查，缺失记入 `skipped_missing` 不算错；
- 代码围栏（``` 或 ~~~）内的示例不检查，避免把格式示例误判成违规。

检查三类硬格式：
- `heading_number`：标题以 `1.` / `一、` / `1.2` / `（一）` 等序号开头（豁免 `0.3.0` / `[0.7.0]` 版本号标题与 `S1` 类代码键名）；
- `section_ref`：`§N`、`第 N 节`、`第 X 节`（汉字数字序号）引用（「第 N 步」不算）；
- `line_ref`：代码/文档文件名加 `:行号` 定位（如 `clean.py:3427`；小说正文「第 5 行」这类语义词不查）。

退出码：0 全过；1 有格式违规或默认文档缺失；2 环境/用法错误。`scan_text` 与 `check_repo` 只返回数据不 print。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_DOCS = (
    "AGENTS.md",
    "docs/README.md",
    "docs/bugfix-workflow.md",
    "docs/design-workflow.md",
    "docs/design-assets.md",
    "docs/release-package.md",
    "docs/release-link-checklist.md",
    "docs/project-framework.md",
    "docs/rule-enforcement-ledger.md",
)

_HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$")
_BAD_HEADING_PREFIX = re.compile(r"(?:\d+[.、]|[一二三四五六七八九十]+、|（[一二三四五六七八九十\d]+）|\d+\.\d+(?!\.\d))")
_HEADING_OK_PREFIX = re.compile(r"^(?:\[?\d+\.\d+\.\d+\]?|[A-Z]+\d+(?:\s|$|[:：]))")
_SECTION_REF_RE = re.compile(r"§\s*\d+|第\s*\d+\s*节|第\s*[一二三四五六七八九十]+\s*节")
_LINE_REF_RE = re.compile(r"[A-Za-z0-9_./\\-]+\.(?:py|js|mjs|ts|md|html|css|toml|yml|yaml|json|ps1):\d+\b")


def scan_text(text: str, name: str) -> list[dict]:
    """扫描单份文档文本，跳过代码围栏，返回违规列表。"""
    violations: list[dict] = []
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        hm = _HEADING_RE.match(line)
        if hm and _BAD_HEADING_PREFIX.match(hm.group(1)) and not _HEADING_OK_PREFIX.match(hm.group(1)):
            violations.append({"file": name, "line": lineno, "rule": "heading_number", "text": line.strip()[:100]})
        for _ in _SECTION_REF_RE.finditer(line):
            violations.append({"file": name, "line": lineno, "rule": "section_ref", "text": line.strip()[:100]})
        for _ in _LINE_REF_RE.finditer(line):
            violations.append({"file": name, "line": lineno, "rule": "line_ref", "text": line.strip()[:100]})
    return violations


def check_repo(root: Path) -> dict:
    """检查项目根下的现行规则文档；`todo/README.md` 存在才查。"""
    root = Path(root)
    has_todo_readme = (root / "todo" / "README.md").is_file()
    docs = list(DEFAULT_DOCS) + (["todo/README.md"] if has_todo_readme else [])
    missing = [rel for rel in DEFAULT_DOCS if not (root / rel).is_file()]
    violations: list[dict] = []
    for rel in docs:
        path = root / rel
        if path.is_file():
            with open(path, encoding="utf-8") as f:
                violations.extend(scan_text(f.read(), rel))
    return {
        "ok": not violations and not missing,
        "checked": docs,
        "missing": missing,
        "skipped_missing": [] if has_todo_readme else ["todo/README.md"],
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="现行制度文档硬格式门禁（序号标题 / 章节序号引用 / 代码行号）")
    ap.add_argument("--root", type=Path, default=ROOT, help="项目根目录（默认本仓库根）")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args(argv)
    if not args.root.is_dir():
        print(f"环境错误：项目根目录不存在：{args.root}", file=sys.stderr)
        return 2
    result = check_repo(args.root)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for v in result["violations"]:
            print(f"{v['file']}:{v['line']} [{v['rule']}] {v['text']}")
        for m in result["missing"]:
            print(f"MISSING {m}：默认检查清单中的现行文档不存在")
        if result["skipped_missing"]:
            print(f"跳过（gitignore 目录，本机不存在）：{', '.join(result['skipped_missing'])}")
        print(f"check_doc_format: {'PASS' if result['ok'] else 'FAIL'}（检查 {len(result['checked'])} 份文档，违规 {len(result['violations'])} 处）")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
