"""回归用例：仓库文本文件的换行卫生（纯 LF / 无 BOM）。

为什么有这条：0.4.0 r4 做变异时用 `Path.write_text()` 没指定 `newline`，
把 `gui/ui.html` 整份写成了 CRLF（6147 处），当场的用例抓住了才没进仓。
这类事故不看逻辑、只看字节，最容易复发也最容易漏，所以单独立一支。

判据来自 `.gitattributes`：
  · 文本（*.py / *.pyw / *.spec / *.html / *.js / *.md / *.txt / .gitignore /
    .gitattributes）**一律 LF**；
  · `samples/messy.txt`、`samples/report_gbk.md` 是脏样本夹具，**必须保持 CRLF**
    （checkout 悄悄转成 LF 等于换了个样本）。

用法：
    python tools/e2e_lf.py            # 查 git 追踪的全部文本文件
    python tools/e2e_lf.py --only gui/ui.html
    python tools/e2e_lf.py --self-test   # 自证判据有牙齿（造坏样本看它红不红）

只读：本脚本不写任何文件。
"""

from __future__ import annotations

import argparse
import codecs
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LF_SUFFIXES = {".py", ".pyw", ".spec", ".html", ".js", ".md", ".txt"}
LF_NAMES = {".gitignore", ".gitattributes"}

# .gitattributes 里显式声明为 CRLF 的夹具，必须保持原样。
CRLF_FIXTURES = {
    "samples/messy.txt",
    "samples/report_gbk.md",
}


def scan_bytes(data: bytes) -> dict:
    """数一遍字节层面的换行与 BOM。"""
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n")
    cr = data.count(b"\r")
    return {
        "cr": cr,
        "lf": lf,
        "crlf": crlf,
        "lone_lf": lf - crlf,
        "lone_cr": cr - crlf,
        "bom": data.startswith(codecs.BOM_UTF8),
        "ends_lf": data.endswith(b"\n"),
        "bytes": len(data),
    }


def verdict_lf(want: bool, s: dict) -> tuple[bool, str]:
    """`want=True` 期望纯 LF，`want=False` 期望纯 CRLF。"""
    desc = (f"CR={s['cr']} LF={s['lf']} CRLF={s['crlf']} "
            f"裸LF={s['lone_lf']} 裸CR={s['lone_cr']} BOM={s['bom']} "
            f"{s['bytes']:,} 字节")
    if s["bom"]:
        return False, "有 UTF-8 BOM：" + desc
    if want:
        if s["cr"]:
            return False, f"混进了 CR（{s['cr']} 处，其中 CRLF {s['crlf']}）——应为纯 LF：" + desc
        return True, desc
    if s["lone_lf"]:
        return False, f"混行：有 {s['lone_lf']} 个裸 LF——夹具应为纯 CRLF：" + desc
    if s["crlf"] != s["lf"]:
        return False, "行尾不成对（有裸 CR）：" + desc
    return True, desc


def tracked_text_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=str(ROOT),
        capture_output=True,
        check=True,
    ).stdout
    names = [n.decode("utf-8", "surrogateescape") for n in out.split(b"\0") if n]
    keep = []
    for n in names:
        p = Path(n)
        rel = n.replace("\\", "/")
        if rel in CRLF_FIXTURES:
            keep.append(n)
            continue
        if p.suffix.lower() in LF_SUFFIXES or p.name in LF_NAMES:
            keep.append(n)
    return sorted(keep)


def self_test() -> bool:
    """判据自证：四种坏样本必须判红，纯 LF 必须判绿。

    没有这一节，这个脚本收「全仓都绿」时就没人知道它到底会不会红。
    """
    samples = {
        "纯 LF（应绿）": (True, b"a\nb\n"),
        "纯 CRLF（应红）": (True, b"a\r\nb\r\n"),
        "混行（应红）": (True, b"a\nb\r\nc\n"),
        "裸 CR（应红）": (True, b"a\rb\r"),
        "带 BOM（应红）": (True, codecs.BOM_UTF8 + b"a\nb\n"),
        "夹具 CRLF（应绿）": (False, b"a\r\nb\r\n"),
        "夹具被转成 LF（应红）": (False, b"a\nb\n"),
    }
    ok = True
    for label, (want, data) in samples.items():
        passed, why = verdict_lf(want, scan_bytes(data))
        expect_pass = "应绿" in label
        agree = passed == expect_pass
        print(("  ok   " if agree else "  FAIL ") + label + ("  " + why if not agree else ""))
        ok = ok and agree
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="只查某一支（相对仓库根的路径）")
    ap.add_argument("--self-test", action="store_true", help="先用坏样本自证判据")
    ns = ap.parse_args()

    if ns.self_test:
        print("=== 判据自证 ===")
        if not self_test():
            print("✗ 判据本身有问题（坏样本没判红 / 好样本判红），先修判据再谈仓库")
            return 1

    names = [ns.only] if ns.only else tracked_text_files()
    if not names:
        print("✗ 一个文本文件都没找到（git ls-files 返回空？）")
        return 1

    bad = 0
    rows = []
    for n in names:
        p = ROOT / n
        if not p.is_file():
            rows.append((False, n, "文件不存在"))
            bad += 1
            continue
        want_lf = n.replace("\\", "/") not in CRLF_FIXTURES
        ok, why = verdict_lf(want_lf, scan_bytes(p.read_bytes()))
        rows.append((ok, n, why))
        bad += 0 if ok else 1

    # 只打印有问题的与关键文件；全绿时给个汇总，避免刷屏。
    for ok, n, why in rows:
        if not ok:
            print(f"FAIL {n}\n     {why}")
    if ns.only:
        for ok, n, why in rows:
            print(("ok   " if ok else "FAIL ") + n)
            print("     " + why)

    print(f"\n{len(rows) - bad}/{len(rows)} 个文本文件换行卫生通过")
    if bad:
        print("提示：修法要用 newline='' 或读写字节，别用默认的 write_text()（Windows 会把 \\n 翻成 \\r\\n）")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
