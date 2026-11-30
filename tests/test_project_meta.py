"""0.4.1 C 组：仓库级元数据 —— 依赖清单、CI、版本一致性。

这三条不是功能，是「干净机器/新人/自动化」能不能照着跑起来。判据都是文件
存在与关键内容在不在，不读实现细节。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def case_pyproject_declares_dependency_groups() -> None:
    """R5-03：仓库根要有机器可读的依赖清单，分 runtime/GUI/字体/开发/构建。

    runtime 是纯标准库（零依赖是项目的卖点之一）；GUI、字体、开发、构建各自
    一组 optional-dependencies。不许写 `==` 锁版本 —— 项目不用锁文件。
    """
    p = ROOT / "pyproject.toml"
    assert p.is_file(), "仓库根没有 pyproject.toml（干净机器没法按清单重建环境）"
    text = _read(p)
    try:
        import tomllib
    except ImportError:  # 3.10 及更早没有 tomllib：退化成关键行检查
        assert 'requires-python = ">=3.10"' in text, text
        for key in ("gui", "fonts", "dev", "build"):
            assert f"{key} = [" in text, f"缺 {key} 依赖组"
        return
    data = tomllib.loads(text)
    project = data.get("project") or {}
    assert str(project.get("requires-python") or "").startswith(">=3.10"), project
    deps = project.get("dependencies")
    assert isinstance(deps, list) and not deps, f"runtime 应为纯标准库：{deps}"
    extra = project.get("optional-dependencies") or {}
    for key in ("gui", "fonts", "dev", "build"):
        items = extra.get(key)
        assert isinstance(items, list) and items, f"缺 {key} 依赖组：{extra}"
        for item in items:
            assert "==" not in item, f"依赖不许锁死版本：{item}"


def case_ci_workflow_runs_the_project_gates() -> None:
    """R5-04：Windows CI 要逐个直跑测试、冒烟、自检反向注入、版本一致性。

    项目约定是**逐个脚本直跑**（`python -B tests/test_x.py` 看末行 N/M passed），
    不用 pytest —— workflow 里出现 pytest 就是写错了。
    """
    wf = ROOT / ".github" / "workflows"
    assert wf.is_dir(), "仓库根没有 .github/workflows"
    files = sorted(wf.glob("*.yml")) + sorted(wf.glob("*.yaml"))
    assert files, "没有 workflow 文件"
    text = "\n".join(_read(f) for f in files)
    assert "windows-latest" in text, "不是 Windows runner"
    assert "tests/test_" in text, "没有逐个直跑测试脚本"
    # 只在**命令**里查 pytest：注释与步骤名里解释「不用 pytest」不算违规。
    commands = "\n".join(
        line
        for line in text.splitlines()
        if not line.lstrip().startswith("#") and "name:" not in line
    )
    assert "pytest" not in commands, "项目约定逐个脚本直跑，命令里不许出现 pytest"
    assert "tools/smoke_test.py" in text, "没有冒烟步骤"
    assert "--selftest" in text, "没有自检步骤"
    assert "ui.html" in text, "自检反向注入没注入 ui.html"
    assert "check_version.py" in text, "没有版本一致性检查"


def case_version_check_tool_agrees_with_repo() -> None:
    """版本一致性脚本要存在，并且在当前仓库上跑得通。

    查的是：`huoban/__init__.py` 的 `__version__` == `CHANGELOG.md` 最新条目；
    CI 里 tag 构建时再要求 `GITHUB_REF_NAME`（vX.Y.Z）与它一致。
    """
    tool = ROOT / "tools" / "check_version.py"
    assert tool.is_file(), "没有 tools/check_version.py"
    proc = subprocess.run(
        [sys.executable, "-B", str(tool)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


_CASES = [
    case_pyproject_declares_dependency_groups,
    case_ci_workflow_runs_the_project_gates,
    case_version_check_tool_agrees_with_repo,
]


def main() -> int:
    failed = 0
    for case in _CASES:
        try:
            case()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
