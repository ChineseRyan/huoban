"""0.4.1 C 组：仓库级元数据 —— 依赖清单、CI、版本一致性。

这三条不是功能，是「干净机器/新人/自动化」能不能照着跑起来。判据都是文件
存在与关键内容在不在，不读实现细节。
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def case_pyproject_declares_dependency_groups() -> None:
    """R5-03：仓库根要有机器可读的依赖清单，分 runtime/GUI/字体/开发/构建。

    runtime 是纯标准库（零依赖是项目的卖点之一）；GUI、字体、开发、构建各自
    一组 optional-dependencies。pyproject 不写 `==` 锁版本，CI 另用
    `requirements-ci.lock` 约束可复现安装。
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


def _fake_release_tree(module) -> Path:
    """造一棵发行输入齐全的假源码树（0.7.0 起不再要求字体/字体许可证）。"""
    root = Path(tempfile.mkdtemp(prefix="t2e-release-source-"))
    (root / "LICENSE").write_text("MIT", encoding="utf-8")
    for name in ("Pillow-LICENSE.txt", "fontTools-LICENSE.txt", "webview-LICENSE.txt"):
        path = root / "build" / "licenses" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("license", encoding="utf-8")
    for name in module.GUI_RESOURCES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"gui")
    return root


def case_release_licenses_and_fonts_are_mandatory() -> None:
    """B01/B03（0.7.0 口径）：收齐许可与 GUI 资源；发行包不再要求字体。"""
    licenses = ROOT / "build" / "licenses"
    for name in ("Pillow-LICENSE.txt", "fontTools-LICENSE.txt", "webview-LICENSE.txt"):
        assert (licenses / name).is_file(), f"缺第三方许可通知：{name}"
    spec = _read(ROOT / "build" / "gui.spec")
    assert "LICENSE" in spec and "licenses" in spec, "spec 没纳入项目/第三方许可"
    assert "require_release_assets" in spec, "spec 没调用发行资产硬校验"
    datas_block = spec.split("datas =", 1)[1].split("hiddenimports", 1)[0]
    assert "fonts" not in datas_block, "spec 不应再把字体/字体许可证打进包"
    module_path = ROOT / "build" / "release_assets.py"
    assert module_path.is_file(), "没有统一发行资产清单"
    spec_obj = importlib.util.spec_from_file_location("release_assets", module_path)
    module = importlib.util.module_from_spec(spec_obj)
    spec_obj.loader.exec_module(module)
    assert not hasattr(module, "REQUIRED_FONTS"), "不应再要求发行字体"
    assert not any(str(name).startswith("fonts/") for name in module.DIST_ASSETS), module.DIST_ASSETS
    assert module.missing_assets(ROOT) == [], module.missing_assets(ROOT)
    complete = _fake_release_tree(module)
    assert module.missing_assets(complete) == [], module.missing_assets(complete)


def case_pyproject_package_data_covers_gui() -> None:
    """B02：wheel 必须带 ui.html、图标、纹理、背景与二维码。"""
    text = _read(ROOT / "pyproject.toml")
    try:
        import tomllib
    except ImportError:  # pragma: no cover - 3.10 由 CI 的静态回退覆盖
        assert "[tool.setuptools.package-data]" in text, text
        assert "ui.html" in text and "assets/" in text, text
        return
    data = tomllib.loads(text)
    package_data = (
        data.get("tool", {}).get("setuptools", {}).get("package-data", {})
    )
    patterns = package_data.get("gui") or []
    assert "ui.html" in patterns, patterns
    assert any(pattern.startswith("assets/") for pattern in patterns), patterns


def case_pyproject_ships_platform_layer_in_wheel() -> None:
    """platform_layer.py 在仓库根，必须声明成 py-modules 才会进 wheel。"""
    assert (ROOT / "platform_layer.py").is_file(), "仓库根没有 platform_layer.py"
    text = _read(ROOT / "pyproject.toml")
    try:
        import tomllib
    except ImportError:  # pragma: no cover - 3.10 退化成文本检查
        assert "py-modules" in text and "platform_layer" in text, text
        return
    data = tomllib.loads(text)
    modules = data.get("tool", {}).get("setuptools", {}).get("py-modules", [])
    assert "platform_layer" in modules, f"pyproject.toml 的 py-modules 漏了 platform_layer：{modules}"


def _write_complete_dist(root: Path, *, omit: tuple[str, ...] = ()) -> None:
    files = (
        "_internal/LICENSE",
        "_internal/licenses/Pillow-LICENSE.txt",
        "_internal/licenses/fontTools-LICENSE.txt",
        "_internal/licenses/webview-LICENSE.txt",
        "_internal/gui/ui.html",
        "_internal/gui/assets/huoban.ico",
        "_internal/gui/assets/about_qr_light.png",
        "_internal/gui/assets/about_qr_dark.png",
        "_internal/gui/assets/textures/paper_light.png",
        "_internal/gui/assets/backgrounds/light_01.png",
    )
    for name in files:
        if name in omit:
            continue
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test-asset")


def _run_asset_checker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "tools" / "check_package_assets.py"), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def case_package_asset_checker_accepts_complete_dist() -> None:
    """B01/B02/B03：完整发行树必须通过资产检查。"""
    root = Path(tempfile.mkdtemp(prefix="t2e-assets-ok-"))
    _write_complete_dist(root)
    proc = _run_asset_checker("--dist", str(root))
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


def case_package_asset_checker_rejects_missing_license() -> None:
    """B01：缺任一许可必须失败，不能只按目录存在判通过。"""
    root = Path(tempfile.mkdtemp(prefix="t2e-assets-missing-license-"))
    _write_complete_dist(
        root,
        omit=("_internal/licenses/webview-LICENSE.txt",),
    )
    proc = _run_asset_checker("--dist", str(root))
    assert proc.returncode != 0, "缺 webview 许可时资产检查仍通过"
    assert "webview-LICENSE.txt" in (proc.stdout + proc.stderr), proc.stdout + proc.stderr


def case_package_asset_checker_rejects_wheel_without_gui() -> None:
    """B02：wheel 缺 GUI 资源时必须被检查器拒绝。"""
    wheel = Path(tempfile.mkdtemp(prefix="t2e-wheel-")) / "huoban-test.whl"
    with zipfile.ZipFile(wheel, "w") as zf:
        zf.writestr("huoban/__init__.py", "")
    proc = _run_asset_checker("--wheel", str(wheel))
    assert proc.returncode != 0, "缺 gui/ui.html 的 wheel 仍通过"
    assert "gui/ui.html" in (proc.stdout + proc.stderr), proc.stdout + proc.stderr


def _write_complete_wheel(path: Path, *, omit: tuple[str, ...] = ()) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for name in (
            "platform_layer.py",
            "huoban/plugins/__init__.py",
            "huoban/plugins/fonts.py",
            "gui/ui.html",
            "gui/assets/huoban.ico",
            "gui/assets/about_qr_light.png",
            "gui/assets/about_qr_dark.png",
            "gui/assets/textures/paper_light.png",
            "gui/assets/backgrounds/light_01.png",
        ):
            if name not in omit:
                zf.writestr(name, "asset")


def case_package_asset_checker_rejects_wheel_without_platform_layer() -> None:
    """wheel 漏了根目录的 platform_layer.py 时必须被检查器拒绝。"""
    wheel = Path(tempfile.mkdtemp(prefix="t2e-wheel-no-platform-")) / "huoban-test.whl"
    _write_complete_wheel(wheel, omit=("platform_layer.py",))
    proc = _run_asset_checker("--wheel", str(wheel))
    assert proc.returncode != 0, "缺 platform_layer.py 的 wheel 仍通过"
    assert "platform_layer.py" in (proc.stdout + proc.stderr), proc.stdout + proc.stderr


def case_package_asset_checker_accepts_wheel_dir() -> None:
    """Windows pwsh 不展开通配符；目录方式必须自己找唯一 wheel。"""
    root = Path(tempfile.mkdtemp(prefix="t2e-wheel-dir-ok-"))
    _write_complete_wheel(root / "huoban-test.whl")
    proc = _run_asset_checker("--wheel-dir", str(root))
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")

    empty = Path(tempfile.mkdtemp(prefix="t2e-wheel-dir-empty-"))
    proc = _run_asset_checker("--wheel-dir", str(empty))
    assert proc.returncode != 0, "空目录仍通过"
    assert "没有 wheel" in (proc.stdout + proc.stderr), proc.stdout + proc.stderr

    multiple = Path(tempfile.mkdtemp(prefix="t2e-wheel-dir-multiple-"))
    _write_complete_wheel(multiple / "one.whl")
    _write_complete_wheel(multiple / "two.whl")
    proc = _run_asset_checker("--wheel-dir", str(multiple))
    assert proc.returncode != 0, "多个 wheel 仍通过"
    assert "无法确定" in (proc.stdout + proc.stderr), proc.stdout + proc.stderr


def case_ci_is_matrixed_locked_and_browser_tested() -> None:
    """B06/B07：版本矩阵、锁依赖、真浏览器与 tag 发布都要在 workflow 里。

    2026-12-01 开发者定：CI 的**测试矩阵只保留 Windows 两档**（Python 3.10 / 3.12），
    不做多 OS 矩阵。0.5.0 另加**一个**轻量 `ubuntu-latest` 跨平台护栏 job：
    只跑纯标准库 CLI import、`tests/test_cli.py` 与硬路径扫描，不装 GUI 依赖、
    不跑浏览器。Mac 仍不跑。

    同一轮定：**CI 不自动建 Release**。发版必须由开发者说过「发版」之后手动做，
    上传的包必须是本地已经验过的那一份；CI 只负责「从干净环境能构建、自检能过」。
    """
    text = _read(ROOT / ".github" / "workflows" / "windows.yml")
    assert "matrix:" in text, "没有 Python 版本矩阵"
    assert "windows-latest" in text, "没有 Windows runner"
    assert "macos" not in text.lower(), "CI 里还有 macOS runner"
    assert text.count("ubuntu-latest") == 1, (
        f"ubuntu-latest 必须恰好一个轻量 job，实际出现 {text.count('ubuntu-latest')} 次"
    )
    cross = re.search(
        r"\n  cross-platform:\n(.*?)(?=\n  [a-z][a-z0-9-]*:\n)", text, re.S,
    )
    assert cross, "找不到 cross-platform 的 ubuntu job"
    block = cross.group(1)
    assert "runs-on: ubuntu-latest" in block, "cross-platform 不是 ubuntu runner"
    for forbidden in ("pywebview", "Pillow", "pip install", "e2e_ui.py", "chrome"):
        assert forbidden.lower() not in block.lower(), (
            f"轻量 ubuntu job 里出现了 {forbidden}（它不是 GUI/浏览器 job）"
        )
    for command in ("import huoban.cli", "tests/test_cli.py", "tools/check_portable_paths.py"):
        assert command in block, f"轻量 ubuntu job 缺命令：{command}"
    assert "windows-latest" not in block, "ubuntu job 里混进了 Windows runner"
    assert '"3.10"' in text and '"3.12"' in text, "Python 矩阵不是 3.10 + 3.12"
    assert "requirements-ci.lock" in text, "CI 没按锁文件安装"
    lock = ROOT / "requirements-ci.lock"
    assert lock.is_file(), "没有 requirements-ci.lock"
    locked = _read(lock)
    for dependency in ("pywebview==6.2.1", "Pillow==11.1.0", "fonttools==4.47.0", "pyinstaller==6.3.0"):
        assert dependency in locked, f"锁文件缺 {dependency}"
    assert "e2e_ui.py" in text, "没有真实浏览器回归"
    assert "tags:" in text and "v*" in text, "没有 tag 发布触发"
    assert "upload-artifact" in text, "没有上传构建资产"
    assert "action-gh-release" not in text and "gh release upload" not in text, (
        "CI 会自动建 Release：发版必须由人用本地验过的包手动做"
    )
    actions = re.findall(r"uses:\s*([^\s]+)", text)
    assert actions, "没有 Actions 引用"
    for ref in actions:
        assert re.search(r"@[0-9a-f]{40}$", ref), f"Actions 没用不可变 SHA：{ref}"


def case_version_check_can_require_a_tag() -> None:
    """B07：发版门禁必须能拒绝非 tag 构建与版本错位 tag。"""
    tool = ROOT / "tools" / "check_version.py"
    env = dict(os.environ)
    env.pop("GITHUB_REF_NAME", None)
    env.pop("GITHUB_REF_TYPE", None)
    proc = subprocess.run(
        [sys.executable, "-B", str(tool), "--require-tag"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode != 0, "非 tag 构建通过了发版门禁"
    assert "tag" in (proc.stdout + proc.stderr).lower(), proc.stdout + proc.stderr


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
    assert "tools/fetch_pyodide.py" in text, "CI 没有取得网页版运行时"
    assert "tools/check_web_build.py" in text, "CI 没有网页版构建可复现检查"
    assert "python -m huoban --help" in text, "CI 没有验证 wheel 安装后命令可用"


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


def case_complexity_ratchet_rejects_slack_max_exemptions() -> None:
    tool = ROOT / "tools" / "check_complexity.py"
    spec = importlib.util.spec_from_file_location("check_complexity_under_test", tool)
    assert spec is not None and spec.loader is not None
    cc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cc)

    n = cc.BASELINE_TOTAL
    entries = [
        {"file": "a.py", "function": f"fn_{i}", "rule": "C901", "reason": "fixture"}
        for i in range(n)
    ]
    reg = {"version": 1, "baseline_total": n, "max_exemptions": n, "entries": entries}
    assert cc.registry_problems(reg) == [], cc.registry_problems(reg)

    # 删掉一条豁免后只减 entries、不收紧 max_exemptions：上限留有回升空间，必须拦下
    reg_loose = {**reg, "entries": entries[:-1]}
    problems = cc.registry_problems(reg_loose)
    assert problems, "max_exemptions 比实际豁免条数多（允许涨回去）却未报错"

    # 仓库现行豁免表自身必须已把上限与基线收紧到当前实际条数
    live = __import__("json").loads(
        (ROOT / ".github" / "complexity-exemptions.json").read_text(encoding="utf-8")
    )
    assert live["max_exemptions"] == len(live["entries"]), live["max_exemptions"]
    assert live["baseline_total"] == len(live["entries"]), live["baseline_total"]


_CASES = [
    case_pyproject_declares_dependency_groups,
    case_release_licenses_and_fonts_are_mandatory,
    case_pyproject_package_data_covers_gui,
    case_pyproject_ships_platform_layer_in_wheel,
    case_package_asset_checker_accepts_complete_dist,
    case_package_asset_checker_rejects_missing_license,
    case_package_asset_checker_rejects_wheel_without_gui,
    case_package_asset_checker_rejects_wheel_without_platform_layer,
    case_package_asset_checker_accepts_wheel_dir,
    case_ci_is_matrixed_locked_and_browser_tested,
    case_version_check_can_require_a_tag,
    case_ci_workflow_runs_the_project_gates,
    case_version_check_tool_agrees_with_repo,
    case_complexity_ratchet_rejects_slack_max_exemptions,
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
