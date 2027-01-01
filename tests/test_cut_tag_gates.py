#!/usr/bin/env python3
"""`tools/cut_tag.py` 本机硬门禁预检行为测试：不碰网络与真 git 仓库。

逐个直跑：python -B tests/test_cut_tag_gates.py
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def _load_script(module_name: str, rel: str):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ct = _load_script("cut_tag_under_test", "tools/cut_tag.py")
todo_state = _load_script("todo_state_for_cut_tag_test", "tools/todo_state.py")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _make_fake_runner(asset_ok: bool = True, doc_ok: bool = True):
    calls = []

    def fake_run(cmd: list[str]):
        calls.append(cmd)
        name = Path(cmd[2]).name
        if name == "check_design_assets.py":
            return SimpleNamespace(returncode=0 if asset_ok else 1, stdout="asset check ok\n" if asset_ok else "asset unregistered: x.png\n", stderr="")
        if name == "check_doc_format.py":
            return SimpleNamespace(returncode=0 if doc_ok else 1, stdout="doc check ok\n" if doc_ok else "doc heading_number: x.md:2\n", stderr="")
        if name == "todo_state.py":
            todo_dir = Path(cmd[cmd.index("--todo-dir") + 1])
            data = todo_state.scan(todo_dir, todo_state.read_repo_version())
            return SimpleNamespace(returncode=0, stdout=json.dumps(data, ensure_ascii=False), stderr="")
        raise AssertionError(f"预检发起了预期外命令：{cmd}")

    return fake_run, calls


def _with_runner(fake, fn):
    orig = ct._run
    ct._run = fake
    try:
        return fn()
    finally:
        ct._run = orig


def case_open_version_todo_blocks_preflight() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "todo" / "0.7.3.md", "- [ ] 未做完\n")
        fake, _ = _make_fake_runner()
        code, msg = _with_runner(fake, lambda: ct.local_gate_errors(False, root, root / "tools"))
        assert code == 1, f"有未关闭版本文件应拦：{(code, msg)}"
        assert "0.7.3.md" in msg and "--allow-open-todo" in msg, msg


def case_allow_open_todo_exemption_passes_with_warning() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "todo" / "0.7.3.md", "- [ ] 未做完\n")
        fake, _ = _make_fake_runner()
        code, msg = _with_runner(fake, lambda: ct.local_gate_errors(True, root, root / "tools"))
        assert code == 0, f"显式豁免应放行：{(code, msg)}"
        assert "豁免" in msg and "0.7.3.md" in msg, msg


def case_unmatched_old_version_todo_also_blocks() -> None:
    """不是当前 __version__ 的旧版本文件残留未关闭条目也要拦。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "todo" / "0.7.0.md", "- [ ] 旧文件没清\n")
        fake, _ = _make_fake_runner()
        code, msg = _with_runner(fake, lambda: ct.local_gate_errors(False, root, root / "tools"))
        assert code == 1 and "0.7.0.md" in msg, (code, msg)


def case_missing_todo_dir_skips_todo_check() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fake, calls = _make_fake_runner()
        code, _ = _with_runner(fake, lambda: ct.local_gate_errors(False, root, root / "tools"))
        assert code == 0
        assert not any(Path(c[3]).name == "todo_state.py" for c in calls), f"没有 todo/ 时不应调 todo_state：{calls}"


def case_asset_or_doc_gate_failure_blocks_fast() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "todo" / "0.7.3.md", "- [ ] 未做完\n")
        fake, calls = _make_fake_runner(asset_ok=False)
        code, msg = _with_runner(fake, lambda: ct.local_gate_errors(False, root, root / "tools"))
        assert code == 1 and "asset unregistered" in msg
        assert len(calls) == 1, f"第一道资产检查红就应快速失败，不该继续往下跑：{calls}"


def case_cli_exposes_allow_open_todo_flag() -> None:
    proc = subprocess.run(
        [sys.executable, "-B", str(ROOT / "tools" / "cut_tag.py"), "--help"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode == 0
    assert "--allow-open-todo" in (proc.stdout or "")


def case_real_subprocess_integration_blocks_then_passes() -> None:
    """不 monkeypatch _run，真跑子进程：临时工作区 todo 未关闭 → 退出码 1；清掉后 → 0。"""
    doc_fmt = _load_script("doc_fmt_for_integration", "tools/check_doc_format.py")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "gui" / "assets" / "huoban.ico", "ico")
        _write(root / "docs" / "design-assets.md", "# 设计资产\n| `huoban.ico` |\n")
        for rel in doc_fmt.DEFAULT_DOCS:
            if not (root / rel).exists():
                _write(root / rel, "# 规则\n")
        _write(root / "todo" / "0.7.3.md", "- [ ] 没归档完\n")
        code_red, msg_red = ct.local_gate_errors(False, root, ROOT / "tools")
        assert code_red == 1 and "0.7.3.md" in msg_red, (code_red, msg_red)
        (root / "todo" / "0.7.3.md").unlink()
        code_green, _ = ct.local_gate_errors(False, root, ROOT / "tools")
        assert code_green == 0, f"清掉未关闭条目后应通过真实子进程门禁：{code_green}"


_CASES = [
    case_open_version_todo_blocks_preflight,
    case_allow_open_todo_exemption_passes_with_warning,
    case_unmatched_old_version_todo_also_blocks,
    case_missing_todo_dir_skips_todo_check,
    case_asset_or_doc_gate_failure_blocks_fast,
    case_cli_exposes_allow_open_todo_flag,
    case_real_subprocess_integration_blocks_then_passes,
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
