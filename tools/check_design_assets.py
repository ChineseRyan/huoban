#!/usr/bin/env python3
r"""设计资产登记对照门禁：`gui/assets/` 的成品必须在 `docs/design-assets.md` 登记。

登记判据（以清单自身结构为准，不写死具体文件名）：
- 根目录文件：文件名带扩展名出现在 `docs/design-assets.md` 中；
- `textures/` 底纹：符合 `<族>_<light|dark>.png`，且 `<族>` 在清单「纸质底纹」小节的族表里；
- `backgrounds/` 背景：不带扩展名的文件主干以 `` `主干` `` 形式出现在清单中；
- 其它子目录：文件名或相对 `gui/assets/` 的路径出现在清单中；
- 排除名单：清单里写有「故意不入库」或「未入库」的行内 `` `名字` `` 视为明确排除项，
  这些名字若出现在 `gui/assets/` 里直接判违规（防止把故意不入库的资产又放回去）。

退出码：0 全部已登记且无排除项在场；1 有未登记或排除项在场；2 环境/用法错误。
`check_assets` 只返回数据不 print。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _section_text(text: str, keyword: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    in_sec = False
    for line in lines:
        if line.startswith("### ") or line.startswith("## "):
            if in_sec:
                break
            if keyword in line:
                in_sec = True
        if in_sec:
            out.append(line)
    return "\n".join(out)


def _texture_families(text: str) -> set[str]:
    fams: set[str] = set()
    for line in _section_text(text, "纸质底纹").splitlines():
        if not line.strip().startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 2 or cols[1] == "纹理族":
            continue
        m = re.match(r"^[A-Za-z][A-Za-z0-9_-]*", cols[1])
        if m:
            fams.add(m.group(0))
    return fams


def _exclusion_stems(text: str) -> set[str]:
    stems: set[str] = set()
    for line in text.splitlines():
        if "故意不入库" not in line and "未入库" not in line:
            continue
        for tok in re.findall(r"`([^`]+)`", line):
            if "<" in tok or ">" in tok:
                continue
            stems.add(tok[:-4] if tok.endswith(".png") else tok)
    return stems


def _is_registered_root_or_other(p: Path, rel: str, doc_text: str) -> bool:
    return p.name in doc_text or rel in doc_text


def check_assets(root: Path) -> dict:
    """对照 `gui/assets/` 文件与 `docs/design-assets.md`，返回登记核对结果。"""
    root = Path(root)
    assets_dir = root / "gui" / "assets"
    doc_path = root / "docs" / "design-assets.md"
    if not assets_dir.is_dir() or not doc_path.is_file():
        raise FileNotFoundError("找不到 gui/assets/ 或 docs/design-assets.md")

    doc_text = doc_path.read_text(encoding="utf-8")
    families = _texture_families(doc_text)
    exclusions = _exclusion_stems(doc_text)
    unregistered: list[str] = []
    excluded_present: list[str] = []
    files = [p for p in sorted(assets_dir.rglob("*")) if p.is_file()]

    for p in files:
        rel = p.relative_to(assets_dir).as_posix()
        parent = p.relative_to(assets_dir).parent.as_posix()
        stem = p.stem
        if stem in exclusions:
            excluded_present.append(rel)
            continue
        ok = _is_registered_root_or_other(p, rel, doc_text)
        if parent == "textures":
            m = re.fullmatch(r"([a-z0-9]+)_(light|dark)\.png", p.name)
            ok = bool(m and m.group(1) in families)
        elif parent == "backgrounds":
            ok = f"`{stem}`" in doc_text
        if not ok:
            unregistered.append(rel)

    return {
        "ok": not unregistered and not excluded_present,
        "checked": len(files),
        "unregistered": unregistered,
        "excluded_present": excluded_present,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="设计资产登记对照门禁（gui/assets ↔ docs/design-assets.md）")
    ap.add_argument("--root", type=Path, default=ROOT, help="项目根目录（默认本仓库根）")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args(argv)
    try:
        result = check_assets(args.root)
    except (OSError, ValueError) as exc:
        print(f"环境错误：设计资产核对无法执行：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for rel in result["unregistered"]:
            print(f"UNREGISTERED {rel}：在 docs/design-assets.md 中未按规矩登记")
        for rel in result["excluded_present"]:
            print(f"EXCLUDED {rel}：清单标注故意不入库/未入库，不应放在 gui/assets/ 中")
        print(f"check_design_assets: {'PASS' if result['ok'] else 'FAIL'}（核对 {result['checked']} 个资产文件）")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
