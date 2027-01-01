#!/usr/bin/env python3
"""设计资产登记门禁行为测试：python -B tests/test_check_design_assets.py"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_tool():
    path = ROOT / "tools" / "check_design_assets.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("check_design_assets", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TOOL = _load_tool()


def _write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _require_tool():
    assert TOOL is not None, "tools/check_design_assets.py 尚未实现"
    return TOOL


def case_real_repo_assets_are_registered() -> None:
    """仓库当前 gui/assets/ 全部登记合规。"""
    mod = _require_tool()
    result = mod.check_assets(ROOT)
    assert result["ok"] is True, f"当前仓库资产登记不合规：{result}"


def case_unregistered_root_asset_is_flagged() -> None:
    mod = _require_tool()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "gui" / "assets" / "huoban.ico", "ico")
        _write(root / "gui" / "assets" / "brand_new.png", "png")
        _write(root / "docs" / "design-assets.md", "# 设计资产\n| 文件 |\n| `huoban.ico` |\n")
        r = mod.check_assets(root)
        assert r["ok"] is False
        assert r["unregistered"] == ["brand_new.png"], f"漏报新资产：{r}"


def case_texture_family_and_exclusion_lists() -> None:
    """底纹按清单里的族表与 light/dark 规则判定；标了故意不入库的文件不许出现。"""
    mod = _require_tool()
    doc = (
        "# 设计资产\n## 成品清单\n### 纸质底纹（`gui/assets/textures/`）\n"
        "命名 `<族>_<light|dark>.png`。\n"
        "| 版式 | 纹理族 |\n|---|---|\n| 章 | paper（宣纸） |\n| 栏 | metal |\n\n"
        "质检不合格、**故意不入库**的一张：`cloth_light`。\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tex = root / "gui" / "assets" / "textures"
        _write(tex / "paper_light.png", "ok")
        _write(tex / "metal_dark.png", "ok")
        _write(tex / "paper_blue.png", "bad variant")
        _write(tex / "silk_dark.png", "bad family")
        _write(tex / "cloth_light.png", "explicitly excluded")
        _write(root / "docs" / "design-assets.md", doc)
        r = mod.check_assets(root)
        assert r["ok"] is False
        assert r["unregistered"] == ["textures/paper_blue.png", "textures/silk_dark.png"], r["unregistered"]
        assert r["excluded_present"] == ["textures/cloth_light.png"], r["excluded_present"]


def case_background_stem_table_registration() -> None:
    mod = _require_tool()
    doc = (
        "# 设计资产\n### 整幅背景（`gui/assets/backgrounds/`）\n"
        "| 文件 | 界面名 |\n|---|---|\n| `light_01` | 远山 |\n\n"
        "`light_03` 质检不合格，未入库。\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bg = root / "gui" / "assets" / "backgrounds"
        _write(bg / "light_01.png", "ok")
        _write(bg / "light_02.png", "unregistered")
        _write(bg / "light_03.png", "excluded")
        _write(root / "docs" / "design-assets.md", doc)
        r = mod.check_assets(root)
        assert r["unregistered"] == ["backgrounds/light_02.png"], r
        assert r["excluded_present"] == ["backgrounds/light_03.png"], r


def case_cli_json_and_exit_codes() -> None:
    mod = _require_tool()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "gui" / "assets" / "new.png", "png")
        _write(root / "docs" / "design-assets.md", "# 设计资产\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mod.main(["--root", str(root), "--json"])
        assert rc == 1, f"未登记资产退出码应为 1，实际 {rc}"
        data = json.loads(buf.getvalue())
        assert data["unregistered"] == ["new.png"]
        (root / "gui" / "assets" / "new.png").unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            rc_ok = mod.main(["--root", str(root)])
        assert rc_ok == 0


_CASES = [
    case_real_repo_assets_are_registered,
    case_unregistered_root_asset_is_flagged,
    case_texture_family_and_exclusion_lists,
    case_background_stem_table_registration,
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
