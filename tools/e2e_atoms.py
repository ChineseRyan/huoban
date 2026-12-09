"""版式原子（静态）：字号变量档位、圆角取值集合检查。

跑法：python -B tools/e2e_atoms.py [--ui <另一份 ui.html>]

判据（2026-12-06 字号变量化之后 / 2026-11-29 圆角定表）：
  字号：`gui/ui.html` 的字号已全部走 CSS 变量 `--fs-*`。这里解析 `--fs-*` 的定义值，
        再统计 `var(--fs-*)` 的引用，按**变量值**判档：
    表内 = 11 / 12 / 13.5 / 15 / 26（界面五档）
         + 29 / 30 / 34 / 36 / 44（展示级五档，只报不判）
    半像素档只许 13.5 一处（开发者 2026-12-06 定：13.5 是「禁半像素」的唯一例外）
    白名单（已批，输出逐条列出，不许悄悄放过）：
        --fs-22                .err-title 在 max-height: 600px 的响应式缩版
        --fs-85em              0.85em
        --fs-glyph             calc(var(--blk) * 0.78)
        --fs-prayer-title-small clamp(30px, 7.4vw, 40px)
  圆角 = 2，放行 0（直角）与 50%（正圆：印章、圆点）。

口径（可复现）：只读目标文件，剥掉 CSS 注释；字号看 `--fs-*: <值>` 定义、
`var(--fs-*)` 引用与字面 `font-size: Npx` 三者；圆角看 `border-radius: <值>`。
`--ui` 只给反证用（指向 backups/ 下的副本），默认就是 `gui/ui.html`。

只读约定：不写任何文件。
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "gui" / "ui.html"

FONT_STEPS = {11.0, 12.0, 13.5, 15.0, 26.0}
DISPLAY_STEPS = {29.0, 30.0, 34.0, 36.0, 44.0}
ALLOWED_FS = FONT_STEPS | DISPLAY_STEPS
HALF_PX_ALLOWED = {13.5}
FS_WHITELIST = {
    "--fs-22": "22px · .err-title 矮窗响应式缩版（已批）",
    "--fs-85em": "0.85em · 非 px 变量（已批）",
    "--fs-glyph": "calc(var(--blk) * 0.78) · 非 px 变量（已批）",
    "--fs-prayer-title-small": "clamp(30px, 7.4vw, 40px) · 非 px 变量（已批）",
}
ALLOWED_RADIUS = {"0", "2px", "50%"}

_PX = re.compile(r"^([0-9]*\.?[0-9]+)px$")


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def _font_sizes(text: str) -> Counter:
    """字面 `font-size: Npx`（变量化之后应为 0 处；非零也纳入判档）。"""
    px: Counter = Counter()
    for m in re.finditer(r"font-size:\s*([0-9]*\.?[0-9]+)px", text):
        px[float(m.group(1))] += 1
    return px


def _font_other(text: str) -> Counter:
    """font-size 里既不是 px、也不是 var(--fs-*) 的写法。"""
    other: Counter = Counter()
    for m in re.finditer(r"font-size:\s*([^;}\"']+)", text):
        v = m.group(1).strip()
        if re.fullmatch(r"[0-9]*\.?[0-9]+px", v):
            continue
        if re.fullmatch(r"var\(--fs-[A-Za-z0-9-]+\)", v):
            continue
        other[v] += 1
    return other


def _fs_defs(text: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(--fs-[A-Za-z0-9-]+)\s*:\s*([^;]+);", text)}


def _fs_refs(text: str) -> Counter:
    return Counter(re.findall(r"var\((--fs-[A-Za-z0-9-]+)", text))


def _radii(text: str) -> Counter:
    return Counter(m.group(1).strip().lower()
                   for m in re.finditer(r"border-radius:\s*([^;}\"']+)", text))


def _fmt(values, sizes: Counter) -> str:
    return " / ".join(f"{v:g}px({sizes[v]}处)" for v in values)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ui", default=str(UI), help="要检查的 ui.html（反证时指向 backups/ 的副本）")
    args = ap.parse_args()

    text = _strip_css_comments(Path(args.ui).read_text(encoding="utf-8"))
    literal = _font_sizes(text)
    other = _font_other(text)
    defs = _fs_defs(text)
    refs = _fs_refs(text)
    radii = _radii(text)

    failed = 0
    total = 0

    def check(ok: bool, label: str, detail: str = "") -> None:
        nonlocal failed, total
        total += 1
        if ok:
            print(f"ok   {label}")
            if detail:
                print(f"        {detail}")
        else:
            failed += 1
            print(f"FAIL {label}")
            print(f"        {detail}")

    # ---- 字号：变量值分类 ----
    print("== 字号（CSS 变量 --fs-*） ==")
    table: dict[float, list[str]] = {}
    display: dict[float, list[str]] = {}
    out_of_table: list[str] = []
    whitelisted: list[str] = []
    half_px: set[float] = set()
    dangling = sorted(n for n in refs if n not in defs)

    px_values: dict[str, float] = {}
    for name, value in defs.items():
        m = _PX.match(value)
        if m:
            px = float(m.group(1))
            px_values[name] = px
            if px != int(px):
                half_px.add(px)
            if px in FONT_STEPS:
                table.setdefault(px, []).append(name)
            elif px in DISPLAY_STEPS:
                display.setdefault(px, []).append(name)
            elif name in FS_WHITELIST:
                whitelisted.append(name)
            else:
                out_of_table.append(f"{name}: {value}")
        elif name in FS_WHITELIST:
            whitelisted.append(name)
        else:
            out_of_table.append(f"{name}: {value}")
    for v in literal:
        if v != int(v):
            half_px.add(v)
        if v in FONT_STEPS:
            table.setdefault(v, []).append("字面")
        elif v in DISPLAY_STEPS:
            display.setdefault(v, []).append("字面")
        else:
            out_of_table.append(f"字面 font-size: {v:g}px({literal[v]}处)")

    def _names(names: list[str]) -> str:
        return "、".join(f"{n}(引{refs.get(n, 0)}处)" for n in names)

    print("  表内档位：")
    for px in sorted(FONT_STEPS):
        print(f"    {px:g}px  {_names(table.get(px, [])) or '（没有变量用这一档）'}")
    print("  展示级（只报不判）：")
    for px in sorted(DISPLAY_STEPS):
        if px in display:
            print(f"    {px:g}px  {_names(display[px])}")
    if not display:
        print("    （无）")
    print("  白名单（已批，逐条列出）：")
    for name, why in FS_WHITELIST.items():
        value = defs.get(name, "（未定义）")
        print(f"    {name} = {value} · 引用 {refs.get(name, 0)} 处 · {why}")
    print(f"  表外：{len(out_of_table)} 条" + ("" if not out_of_table else " → " + "；".join(out_of_table)))
    half_list = " / ".join(f"{v:g}px" for v in sorted(half_px)) or "（无）"
    print(f"  半像素档：{half_list}")
    if literal:
        print(f"  字面 font-size：{_fmt(sorted(literal), literal)}")
    else:
        print("  字面 font-size：0 处")
    if other:
        print("  font-size 里的其它写法（非 px、非 var(--fs-*)）：")
        for v, n in other.most_common():
            print(f"    {v} × {n}")
    print()

    check(not out_of_table, "字号表外 0 条（表内 = 五档 + 展示级五档 + 白名单）",
          f"表外 {len(out_of_table)} 条" if out_of_table else "表外 0 条")
    missing = sorted(FONT_STEPS - {px for px in table})
    check(not missing, "界面五档每一档都真的在用（防「表里有、界面没有」）",
          f"没出现的档：{', '.join(f'{v:g}px' for v in missing)}"
          if missing else "五档全部出现：" + _fmt(sorted(FONT_STEPS), Counter(
              {px: len(table.get(px, [])) for px in FONT_STEPS})))
    check(half_px <= HALF_PX_ALLOWED, "半像素档只许 13.5",
          f"半像素档清单：{half_list}")
    check(not dangling, "引用的 --fs-* 都有定义（没有悬空引用）",
          f"悬空：{', '.join(dangling)}" if dangling else f"引用 {sum(refs.values())} 处，全部有定义")

    bad_radius = {v for v in radii if v not in ALLOWED_RADIUS}
    check(
        not bad_radius,
        "圆角只有 0 / 2px / 50%（表：圆角 2）",
        "实测：" + " / ".join(f"{v}({radii[v]}处)" for v in sorted(radii))
        + (f"；表外：{' / '.join(sorted(bad_radius))}" if bad_radius else ""),
    )

    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
