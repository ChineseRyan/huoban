#!/usr/bin/env python3
"""现行文档硬格式门禁行为测试：python -B tests/test_check_doc_format.py"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_tool():
    path = ROOT / "tools" / "check_doc_format.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("check_doc_format", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TOOL = _load_tool()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _require_tool():
    assert TOOL is not None, "tools/check_doc_format.py 尚未实现"
    return TOOL


def case_real_repo_current_docs_pass() -> None:
    """现行规则文档全部过硬格式门禁（含本机 todo/README.md，存在时）。"""
    mod = _require_tool()
    result = mod.check_repo(ROOT)
    assert result["ok"] is True, f"现行文档格式违规：{result['violations']}"


def case_heading_number_rules_and_code_fence_skip() -> None:
    mod = _require_tool()
    text = "\n".join([
        "# 正常大标题",
        "## 1. 数字点",
        "## 一、中文序号",
        "## 1.2 多级数字",
        "## （一）括号序号",
        "## 0.3.0",
        "## [0.7.0]",
        "## S1 状态键",
        "```markdown",
        "# 1. 代码围栏里的示例不算",
        "```",
    ])
    v = mod.scan_text(text, "sample.md")
    lines = sorted(item["line"] for item in v)
    assert lines == [2, 3, 4, 5], f"标题序号误判：{v}"


def case_section_ref_and_code_line_ref_rules() -> None:
    mod = _require_tool()
    text = "\n".join([
        "见 `§3` 与「第 2 节」和「第 三节」",
        "这是第 3 步，不是章节引用。",
        "见 `huoban/clean.py:3427` 与 `gui/ui.html:120`",
        "正文里小说「保护第 5 行」不是文件行号。",
        "~~~",
        "`util.py:335` 示例代码块内不查",
        "~~~",
    ])
    v = mod.scan_text(text, "sample.md")
    rules = [item["rule"] for item in v]
    assert rules.count("section_ref") == 3, f"章节引用漏抓或多抓：{v}"
    assert rules.count("line_ref") == 2, f"行号引用漏抓或多抓：{v}"
    assert [item["line"] for item in v] == [1, 1, 1, 3, 3]


def case_optional_todo_readme_and_gui_design_exclusion() -> None:
    """gitignore 的 todo/README.md 不存在时不报错；gui-design.md 设计意图对照文档不纳入默认清单。"""
    mod = _require_tool()
    assert "docs/gui-design.md" not in mod.DEFAULT_DOCS
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel in mod.DEFAULT_DOCS:
            _write(root / rel, "# 规则文档\n正文干净。\n")
        _write(root / "docs" / "gui-design.md", "`util.py:335` 与 `第 9 节`\n")
        r = mod.check_repo(root)
        assert r["ok"] is True, f"无 todo/README.md 时不应失败：{r}"
        assert "todo/README.md" in r["skipped_missing"]
        _write(root / "todo" / "README.md", "# TODO\n## 一、序号\n")
        r2 = mod.check_repo(root)
        assert r2["ok"] is False and len(r2["violations"]) == 1, r2


def case_cli_json_and_exit_codes() -> None:
    mod = _require_tool()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel in mod.DEFAULT_DOCS:
            _write(root / rel, "# 标题\n")
        target = root / mod.DEFAULT_DOCS[0]
        _write(target, "# 标题\n第 4 节写错了\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mod.main(["--root", str(root), "--json"])
        assert rc == 1
        data = json.loads(buf.getvalue())
        assert data["ok"] is False and len(data["violations"]) == 1
        _write(target, "# 标题\n")
        with contextlib.redirect_stdout(io.StringIO()):
            rc_ok = mod.main(["--root", str(root)])
        assert rc_ok == 0


_CASES = [
    case_real_repo_current_docs_pass,
    case_heading_number_rules_and_code_fence_skip,
    case_section_ref_and_code_line_ref_rules,
    case_optional_todo_readme_and_gui_design_exclusion,
    case_cli_json_and_exit_codes,
]


def main() -> int:
    failed = 0
    for case in _CASES:
        try:
            case()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
