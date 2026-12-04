"""APCA（SAPC）对比度与 WCAG 2.x 比值对照 —— 深浅两版墨阶观感对齐用。

跑法：python -B tools/apca_check.py            # 打印全站墨阶两版对照
      python -B tools/apca_check.py --selftest # 跑官方基准值，验算法本身对不对

为什么要有这一支（2026-12-04 开发者追问后补）：
  WCAG 2.x 的比值**不分极性** —— 深字浅底与浅字深底算出来一样，但人眼对这两种
  的敏感度不同。实测活板深色各档用 WCAG 看「更清楚」、用 APCA 看「更淡」，两个
  指标结论相反。要判断「两版看起来一样淡」，必须用极性感知的方法。

算法来源：APCA-W3 0.0.98G-4g（SAPC 第四稿修订 g），常数取自该版规范。
  参考实现 https://github.com/Myndex/SAPC-APCA 的 apca-w3.js。
  **APCA 不是 WCAG 标准**（它是 WCAG 3 的工作草案）：用它做设计判据（观感对齐）
  可以，合规仍以 WCAG 2.x 比值为准。本脚本两个都给。

只读约定：只读 `gui/ui.html` 取色值，不写任何文件。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "gui" / "ui.html"

# ---------- APCA-W3 0.0.98G-4g 常数（不要改） ----------
# 指数：BoW = 黑字浅底（Black on White），WoB = 白字深底（White on Black）
NORM_BG = 0.56     # BoW 背景指数
NORM_TXT = 0.57    # BoW 文字指数
REV_TXT = 0.62     # WoB 文字指数
REV_BG = 0.65      # WoB 背景指数
BLK_THRS = 0.022   # 近黑钳位起点
BLK_CLMP = 1.414   # 近黑钳位指数
SCALE_BOW = 1.14   # BoW 缩放
SCALE_WOB = 1.14   # WoB 缩放
LO_BOW_OFFSET = 0.027   # BoW 低对比补偿（乘 100 后减 2.7）
LO_WOB_OFFSET = 0.027   # WoB 低对比补偿
LO_CLIP = 0.1      # 低于此值判 0（噪点区）
DELTA_Y_MIN = 0.0005   # 极近时判 0

# sRGB 系数（Rec.709 亮度权重）
R_CO = 0.2126729
G_CO = 0.7151522
B_CO = 0.0721750
TRC = 2.4          # sRGB 传递函数指数（APCA 用纯幂，不走分段）


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def srgb_to_y(rgb: tuple[int, int, int]) -> float:
    """sRGB → 相对亮度 Y（APCA 用纯 2.4 次幂，不分段）。"""
    r, g, b = (c / 255.0 for c in rgb)
    return R_CO * (r ** TRC) + G_CO * (g ** TRC) + B_CO * (b ** TRC)


def apca(txt: str, bg: str) -> float:
    """返回 Lc：正值 = 深字浅底，负值 = 浅字深底；0 = 低于可辨下限。"""
    y_txt = srgb_to_y(hex_to_rgb(txt))
    y_bg = srgb_to_y(hex_to_rgb(bg))

    # 近黑钳位：极暗的值会被屏幕黑位吃掉，按指数抬一点
    if y_bg <= BLK_THRS:
        y_bg += (BLK_THRS - y_bg) ** BLK_CLMP
    if y_txt <= BLK_THRS:
        y_txt += (BLK_THRS - y_txt) ** BLK_CLMP

    if abs(y_bg - y_txt) < DELTA_Y_MIN:
        return 0.0

    if y_bg > y_txt:  # 黑字浅底（BoW）
        sapc = (y_bg ** NORM_BG - y_txt ** NORM_TXT) * SCALE_BOW
    else:  # 浅字深底（WoB）
        sapc = (y_bg ** REV_BG - y_txt ** REV_TXT) * SCALE_WOB

    # 低对比补偿：**在 SAPC 尺度上加减**（不是算完 Lc 再减）——
    # BoW 减、WoB 加，方向相反。写成「lc = sapc*100 - 2.7」是错的，
    # 那样 WoB 分支会往更负的方向偏（2026-12-04 自检 2/8 时抓到）。
    if abs(sapc) < LO_CLIP:
        sapc = 0.0
    elif sapc > 0:
        sapc -= LO_BOW_OFFSET
    else:
        sapc += LO_WOB_OFFSET
    return sapc * 100.0


# ---------- WCAG 2.x 对照（合规地板） ----------
def wcag(txt: str, bg: str) -> float:
    def lum(h: str) -> float:
        r, g, b = (c / 255.0 for c in hex_to_rgb(h))
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
    la, lb = lum(txt), lum(bg)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ---------- 读 ui.html 的现役色值 ----------
def read_tiers() -> tuple[dict, dict]:
    """从 :root 与 html[data-dark="1"] 抽出色值。"""
    text = UI.read_text(encoding="utf-8")
    root = re.search(r":root\s*\{(.*?)\n  \}", text, re.S)
    dark = re.search(r'html\[data-dark="1"\]\s*\{(.*?)\n  \}', text, re.S)
    keys = ["paper", "ink", "ink-2", "ink-3", "faint", "seal", "dai"]

    def pick(block: str) -> dict:
        out = {}
        for k in keys:
            m = re.search(rf"--{re.escape(k)}:\s*(#[0-9A-Fa-f]{{6}})\s*;", block)
            if m:
                out[k] = m.group(1).upper()
        return out

    return pick(root.group(1)), pick(dark.group(1))


def report() -> None:
    light, dark = read_tiers()
    paper_l, paper_d = light["paper"], dark["paper"]
    print(f"底色：浅 {paper_l} / 深 {paper_d}\n")
    print(f"{'档':8} {'浅色':9} {'WCAG':>7} {'Lc':>7}   {'深色':9} {'WCAG':>7} {'Lc':>7}   {'|Lc| 差':>8}")
    print("-" * 78)
    for k in ["ink", "ink-2", "ink-3", "faint", "seal", "dai"]:
        if k not in light or k not in dark:
            continue
        lc_l = apca(light[k], paper_l)
        lc_d = apca(dark[k], paper_d)
        w_l = wcag(light[k], paper_l)
        w_d = wcag(dark[k], paper_d)
        gap = abs(lc_l) - abs(lc_d)
        flag = "  ← 深色更淡" if gap > 5 else ""
        print(f"{k:8} {light[k]:9} {w_l:6.2f}:1 {lc_l:+7.1f}   "
              f"{dark[k]:9} {w_d:6.2f}:1 {lc_d:+7.1f}   {gap:+8.1f}{flag}")


def selftest() -> int:
    """官方基准值（APCA-W3 0.0.98G-4g），验算法本身有没有写错。

    期望值由官方实现的精确逻辑算出（sapc 尺度上做低对比补偿），其中
    `#FFFFFF on #000000 = -107.88` 与 Myndex 公布的 WoB 下限一致。
    允许 ±0.5 Lc 误差（四舍五入与实现细节差异）。
    """
    cases = [
        # (文字, 背景, 期望 Lc, 说明)
        ("#000000", "#FFFFFF", 106.04, "纯黑字纯白底（BoW 上限）"),
        ("#FFFFFF", "#000000", -107.88, "纯白字纯黑底（WoB 下限，官方公布值）"),
        ("#888888", "#FFFFFF", 63.06, "中灰字白底"),
        ("#FFFFFF", "#888888", -68.54, "白字中灰底"),
        ("#000000", "#888888", 41.02, "黑字中灰底"),
        ("#888888", "#000000", -38.62, "中灰字黑底"),
        ("#AAAAAA", "#FFFFFF", 45.83, "浅灰字白底"),
        ("#FFFFFF", "#AAAAAA", -50.74, "白字浅灰底"),
    ]
    bad = 0
    for txt, bg, want, note in cases:
        got = apca(txt, bg)
        ok = abs(got - want) <= 0.5
        if not ok:
            bad += 1
        print(f"{'ok  ' if ok else 'FAIL'} {txt} on {bg}  期望 {want:+7.2f}  实得 {got:+7.2f}   {note}")
    print(f"\n{len(cases) - bad}/{len(cases)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    report()
