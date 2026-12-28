"""发行资产清单：spec、打包检查与 CI 共用的唯一事实来源。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

THIRD_PARTY_LICENSES = (
    "Pillow-LICENSE.txt",
    "fontTools-LICENSE.txt",
    "webview-LICENSE.txt",
)

GUI_RESOURCES = (
    "gui/ui.html",
    "gui/assets/huoban.ico",
    "gui/assets/about_qr_light.png",
    "gui/assets/about_qr_dark.png",
    "gui/assets/textures/paper_light.png",
    "gui/assets/backgrounds/light_01.png",
)

DIST_ASSETS = (
    "LICENSE",
    "licenses/Pillow-LICENSE.txt",
    "licenses/fontTools-LICENSE.txt",
    "licenses/webview-LICENSE.txt",
) + tuple(GUI_RESOURCES)

CORE_RUNTIME_MODULES = ("platform_layer.py",)

WHEEL_ASSETS = (
    CORE_RUNTIME_MODULES
    + ("huoban/plugins/__init__.py", "huoban/plugins/fonts.py")
    + GUI_RESOURCES
)


def missing_assets(root: Path) -> list[str]:
    """返回源码树缺少的发行输入；0.7.0 起不再要求字体本体与字体许可进包。"""
    root = Path(root)
    required = [Path("LICENSE")]
    required += [Path("build") / "licenses" / name for name in THIRD_PARTY_LICENSES]
    required += [Path(name) for name in GUI_RESOURCES]
    return sorted(path.as_posix() for path in required if not (root / path).is_file())


def require_release_assets(root: Path) -> None:
    """发行构建缺资产就立即失败，不能让“构建成功”掩盖缺资源/缺许可。"""
    missing = missing_assets(root)
    if missing:
        lines = ["发行资产不齐，拒绝构建："]
        lines += [f"  - {name}" for name in missing]
        raise SystemExit("\n".join(lines))


def missing_dist_assets(internal: Path) -> list[str]:
    """检查 PyInstaller 的 `_internal/` 是否带齐发行资产。"""
    internal = Path(internal)
    return sorted(name for name in DIST_ASSETS if not (internal / name).is_file())


def missing_wheel_assets(names) -> list[str]:
    """检查 wheel 成员是否带齐核心模块与 GUI 资源。"""
    have = set(names)
    return sorted(name for name in WHEEL_ASSETS if name not in have)
