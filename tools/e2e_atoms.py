"""版式原子（静态）：字号五档、圆角 2 的取值集合检查。

跑法：python -B tools/e2e_atoms.py

判据（2026-11-29 开发者定表）：
  字号五档 = 11 / 12 / 13.5 / 15 / 26
    26 是页面标题档（结果页、偏好页、错误页），算在五档里。
    >26 算展示级（欢迎页大标题、成书页签名、书名输入等），本脚本只报不判。
  圆角 = 2，放行 0（直角）与 50%（正圆：印章、圆点）。

口径（可复现）：只读 `gui/ui.html`，剥掉 CSS 注释，取所有
`font-size: Npx` 声明去重。当前 19 档，构成：五档内 5 + 表外界面 9 + 展示级 5。

只读约定：只读 `gui/ui.html`，不写任何文件。
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "gui" / "ui.html"

FONT_STEPS = {11.0, 12.0, 13.5, 15.0, 26.0}
DISPLAY_MIN = 26.0          # >26 算展示级，不参与五档判定
ALLOWED_RADIUS = {"0", "2px", "50%"}


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def _font_sizes(text: str) -> Counter:
    px: Counter = Counter()
    for m in re.finditer(r"font-size:\s*([0-9]*\.?[0-9]+)px", text):
        px[float(m.group(1))] += 1
    return px


def _font_other(text: str) -> Counter:
    other: Counter = Counter()
    for m in re.finditer(r"font-size:\s*([^;}\"']+)", text):
        v = m.group(1).strip()
        if not re.fullmatch(r"[0-9]*\.?[0-9]+px", v):
            other[v] += 1
    return other


def _radii(text: str) -> Counter:
    return Counter(m.group(1).strip().lower()
                   for m in re.finditer(r"border-radius:\s*([^;}\"']+)", text))


def _fmt(values, sizes: Counter) -> str:
    return " / ".join(f"{v:g}px({sizes[v]}处)" for v in values)


def main() -> int:
    text = _strip_css_comments(UI.read_text(encoding="utf-8"))
    sizes = _font_sizes(text)
    other = _font_other(text)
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

    interface = {v for v in sizes if v <= DISPLAY_MIN}
    display = sorted(v for v in sizes if v > DISPLAY_MIN)
    out_of_steps = sorted(interface - FONT_STEPS)

    check(
        not out_of_steps,
        "界面字号只用 11 / 12 / 13.5 / 15 / 26（表：字号五档）",
        f"共 {len(sizes)} 档；表外 {len(out_of_steps)} 档：{_fmt(out_of_steps, sizes)}"
        if out_of_steps else f"共 {len(sizes)} 档，全部在五档内",
    )

    missing = sorted(FONT_STEPS - set(sizes))
    check(
        not missing,
        "五档每一档都真的在用（防「表里有、界面没有」）",
        f"没出现的档：{', '.join(f'{v:g}px' for v in missing)}"
        if missing else "五档全部出现：" + _fmt(sorted(FONT_STEPS), sizes),
    )

    if display:
        print(f"     提示：展示级（>26）现状 {len(display)} 档，只报不判："
              + " / ".join(f"{v:g}px({sizes[v]}处)" for v in display))

    bad_radius = {v for v in radii if v not in ALLOWED_RADIUS}
    check(
        not bad_radius,
        "圆角只有 0 / 2px / 50%（表：圆角 2）",
        "实测：" + " / ".join(f"{v}({radii[v]}处)" for v in sorted(radii))
        + (f"；表外：{' / '.join(sorted(bad_radius))}" if bad_radius else ""),
    )

    if other:
        print(f"     提示：非 px 的 font-size 写法 {sum(other.values())} 处（表外元素，"
              f"需白名单或改表）：")
        for v, n in other.most_common():
            print(f"           {v} × {n}")

    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
