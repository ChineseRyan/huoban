#!/usr/bin/env python3
"""`tools/todo_state.py` 行为测试：只看真实文件，不读 README 状态声明。

逐个脚本直跑：python -B tests/test_todo_state.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    spec = importlib.util.spec_from_file_location("todo_state", ROOT / "tools" / "todo_state.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ts = _load_module()


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _file_entry(result: dict, name: str) -> dict:
    matches = [e for e in result["files"] if e["name"] == name]
    assert len(matches) == 1, f"找不到文件条目 {name}：{result['files']}"
    return matches[0]


def case_readme_status_prose_never_changes_state() -> None:
    """README 里写不写「当前没有进行中的版本」，甚至不存在 README，结果都必须一样。"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _write(d / "0.7.0.md", "- [ ] 条目甲\n")
        _write(d / "README.md", "声明：**当前没有进行中的版本**\n")
        r_with_phrase = ts.scan(d, "0.7.3")
        _write(d / "README.md", "# 只写规则，不写状态\n")
        r_plain = ts.scan(d, "0.7.3")
        (d / "README.md").unlink()
        r_no_readme = ts.scan(d, "0.7.3")

        for r in (r_with_phrase, r_plain, r_no_readme):
            assert r["in_progress"] is False, f"不应判成进行中：{r}"
            assert r["current_version_file"] is None, f"不应把其它版本冒充当前版本：{r}"
        for key in ("in_progress", "current_version_file", "version_open_entries", "other_version_files"):
            assert r_with_phrase[key] == r_plain[key] == r_no_readme[key], f"README 内容影响了状态字段 {key}"


def case_unmatched_version_file_is_listed_explicitly() -> None:
    """源码 __version__ 对应文件不存在但旧版本文件残留时，单列出来报数，不许猜成「暂停/待研究」。"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _write(d / "0.7.0.md", "- [ ] 未完成一\n- [ ] 未完成二\n- [x] 已完成\n")
        r = ts.scan(d, "0.7.3")
        assert r["in_progress"] is False
        assert r["repo_current_version_file"] == "0.7.3.md"
        assert r["version_open_entries"] == 2, f"版本文件未关闭合计应为 2：{r['version_open_entries']}"
        others = {x["name"]: x["open_entries"] for x in r["other_version_files"]}
        assert others == {"0.7.0.md": 2}, f"其它版本文件及未关闭数不对：{others}"


def case_matching_version_file_is_current() -> None:
    """存在 `todo/<__version__>.md` 时它是当前文件，其它版本文件进 other_version_files。"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _write(d / "0.7.3.md", "- [ ] 当前版待办\n")
        _write(d / "0.7.0.md", "- [ ] 旧文件遗留\n")
        r = ts.scan(d, "0.7.3")
        assert r["in_progress"] is True
        assert r["current_version_file"] == "0.7.3.md"
        assert r["open_entries_current_version"] == 1
        others = {x["name"]: x["open_entries"] for x in r["other_version_files"]}
        assert others == {"0.7.0.md": 1}


def case_readme_bullets_are_not_counted_as_entries() -> None:
    """README 是说明文档，它的加粗规则列表不能被当成未关闭待办条目。"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _write(d / "README.md", "## 维护规矩\n- **规则一**\n- **规则二**\n")
        _write(d / "长期计划.md", "- **长线一**\n")
        r = ts.scan(d, "0.7.3")
        rd = _file_entry(r, "README.md")
        assert rd["open_entries"] == 0, f"README 被数进了未关闭条目：{rd}"
        assert r["version_open_entries"] == 0


def case_cli_json_output_uses_file_based_fields() -> None:
    """main(--json) 正常退出且不输出 README 状态声明字段。"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _write(d / "README.md", "# 规则说明\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ts.main(["--todo-dir", str(d), "--json"])
        assert rc == 0, f"退出码应为 0，实际 {rc}"
        payload = json.loads(buf.getvalue())
        assert "readme_no_current_version" not in payload, "仍输出了 README 状态声明字段"
        assert payload["in_progress"] is False
        assert payload["version_open_entries"] == 0


_CASES = [
    case_readme_status_prose_never_changes_state,
    case_unmatched_version_file_is_listed_explicitly,
    case_matching_version_file_is_current,
    case_readme_bullets_are_not_counted_as_entries,
    case_cli_json_output_uses_file_based_fields,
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
