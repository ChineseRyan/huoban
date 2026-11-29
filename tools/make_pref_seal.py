"""从偏好页印面母版导出浅 / 深两份着色 PNG。

母版是 `gui/assets/pref_seal_mask_96.png`（只含 alpha，纯白形状）。着色 = 保留 alpha、
RGB 全填主题印色 —— 与关于页印面同一套做法，不重画形状。

用法：python -B tools/make_pref_seal.py
"""
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "gui" / "assets"
MASTER = ASSETS / "pref_seal_mask_96.png"

# 与 docs/design-assets.md 的印色一致：浅色 --seal #A83A2E、深色 --seal #D65E4D
TINTS = {
    "pref_seal_light.png": (0xA8, 0x3A, 0x2E),
    "pref_seal_dark.png": (0xD6, 0x5E, 0x4D),
}


def main() -> int:
    src = Image.open(MASTER).convert("RGBA")
    alpha = np.array(src)[:, :, 3]
    for name, (r, g, b) in TINTS.items():
        out = np.zeros((alpha.shape[0], alpha.shape[1], 4), dtype=np.uint8)
        out[:, :, 0] = r
        out[:, :, 1] = g
        out[:, :, 2] = b
        out[:, :, 3] = alpha
        path = ASSETS / name
        Image.fromarray(out, "RGBA").save(path)
        print("%-24s %s  %d 字节  #%02X%02X%02X" % (name, path.stat().st_size, path.stat().st_size, r, g, b))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
