"""端到端：内嵌楷体（0.4.0 r4）产物验收。

用法：
    python tools/e2e_kai.py [--source <书的路径>]

不经过界面，直接走 gui.api.Api 的完整后端链路（import_file → build_epub），
然后拆开产物 EPUB 验三件事：

  1. 字体是 3 份（正文宋 / 标题黑 / 楷体）；
  2. CSS 里有 `huoban-serif` / `huoban-sans` / `huoban-kai` 三条 @font-face；
  3. 楷体那条 @font-face 的 url 指向包内字体文件，且正文回退链里有 `huoban-kai`
     （光有 @font-face 不算数：字体得真被用上才会被选去子集化）。

默认源文件从 work 区 `book.json` 的 `source` 字段找（管家指定的口径）。
输入**只读**；产物落本次临时目录，不碰源文件所在目录。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_BOOK_JSON = Path(os.environ.get("LOCALAPPDATA", "")) / "huoban" / "work" / "4090ae514952076f" / "book.json"


def find_source(cli_source: str) -> Path:
    if cli_source:
        return Path(cli_source)
    if DEFAULT_BOOK_JSON.is_file():
        data = json.loads(DEFAULT_BOOK_JSON.read_text(encoding="utf-8"))
        src = data.get("source") or ""
        if src:
            return Path(src)
    raise SystemExit("没拿到源文件路径：请用 --source 指定（这本要在 work 区 book.json 的 source 里找）")


def poll(api, job_id: str, timeout: float = 600.0) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = api.job_poll(job_id)
        if r.get("done"):
            return r
        if r.get("error"):
            return r
        time.sleep(0.15)
    return {"error": f"轮询超时（{timeout:.0f}s）"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="", help="书的路径；默认从 work 区 book.json 的 source 取")
    ns = ap.parse_args()

    src = find_source(ns.source)
    if not src.is_file():
        raise SystemExit(f"源文件不存在：{src}")

    tmp = Path(tempfile.mkdtemp(prefix="huoban-e2e-kai-"))
    os.environ["HUOBAN_PREFS_PATH"] = str(tmp / "prefs.json")
    os.environ["HUOBAN_WORK_ROOT"] = str(tmp / "work")
    outdir = tmp / "out"
    outdir.mkdir(parents=True, exist_ok=True)

    from gui.api import Api

    api = Api()
    checks: list[dict] = []

    def check(ok: bool, label: str, detail: str = "") -> None:
        checks.append({"ok": ok, "label": label, "detail": detail})

    print(f"源文件（只读）: {src}")
    print(f"临时目录      : {tmp}")

    imp = api.import_file(str(src))
    if not imp.get("job_id"):
        print("✗ 导入没起来：" + str(imp.get("error")))
        return 1
    r = poll(api, imp["job_id"])
    if r.get("error"):
        print("✗ 导入失败：" + str(r.get("error")))
        return 1
    payload = r.get("payload") or {}
    check(True, "导入完成（只读打开源文件）",
          f"编码={((payload.get('encoding') or {}).get('chosen'))}，"
          f"章={((payload.get('stats') or {}).get('chapters'))}")

    meta = {
        "title": "肉蒲团-楷体验收",
        "outdir": str(outdir),
        "format": "epub",
        "fonts": True,          # ④ 页「内嵌字体」勾上 = 显式要求内嵌
    }
    b = api.build_epub(imp["job_id"], meta)
    if not b.get("job_id"):
        print("✗ 打包没起来：" + str(b.get("error")))
        return 1
    r2 = poll(api, b["job_id"], timeout=900)
    if r2.get("error"):
        print("✗ 打包失败：" + str(r2.get("error")))
        return 1
    if (r2.get("payload") or {}).get("needs_confirm"):
        print("✗ 撞上同名冲突，测试环境不该发生：" + json.dumps(r2.get("payload"), ensure_ascii=False))
        return 1

    epubs = sorted(p for p in outdir.iterdir() if p.suffix.lower() == ".epub")
    check(len(epubs) == 1, "产物 EPUB 只有一本", f"{[p.name for p in epubs]}")
    if not epubs:
        for c in checks:
            print(("ok  " if c["ok"] else "FAIL") + " " + c["label"] + "  " + c["detail"])
        return 1
    epub = epubs[0]
    check(True, "产物大小", f"{epub.name} {epub.stat().st_size:,} 字节")

    with zipfile.ZipFile(epub) as z:
        names = z.namelist()
        fonts = [n for n in names if re.match(r"^OEBPS/Fonts/[^/]+$", n)]
        css_names = [n for n in names if n.endswith(".css")]
        css = "\n".join(z.read(n).decode("utf-8", "replace") for n in css_names)
        font_sizes = {n: z.getinfo(n).file_size for n in fonts}

    check(len(fonts) == 3, "包内字体 3 份", json.dumps(font_sizes, ensure_ascii=False))

    faces = dict(re.findall(r"@font-face\s*\{[^}]*?font-family\s*:\s*[\"']([^\"']+)[\"']"
                            r"[^}]*?url\(\s*[\"']?([^\"')]+)", css, re.DOTALL))
    check(
        {"huoban-serif", "huoban-sans", "huoban-kai"} <= set(faces),
        "三条 @font-face 齐全（serif / sans / kai）",
        f"实测 {sorted(faces)}",
    )
    kai_url = faces.get("huoban-kai") or ""
    check(
        bool(kai_url) and ("Fonts/" in kai_url or kai_url.lower().endswith((".ttf", ".otf"))),
        "楷体 @font-face 的 url 指向包内字体",
        f"huoban-kai → {kai_url!r}",
    )

    # 「被用上」才算数：正文回退链里必须出现 huoban-kai（@font-face 定义之外）。
    uses = [m for m in re.finditer(r"font-family\s*:\s*([^;}]+)", css)
            if "huoban-kai" in m.group(1) and "@font-face" not in css[max(0, m.start() - 120):m.start()]]
    check(
        len(uses) > 0,
        "正文回退链引用了 huoban-kai",
        f"找到 {len(uses)} 处：" + " ｜ ".join(m.group(1).strip()[:110] for m in uses[:3]),
    )

    # 楷体子集不该和正文字体是同一份字节（否则是「复制一份内容」而不是真字体）。
    if len(font_sizes) == 3:
        uniq = len({(n, s) for n, s in font_sizes.items()}) == 3 and len(set(font_sizes.values())) >= 2
        check(uniq, "三份字体不是同一个文件的三份拷贝", json.dumps(font_sizes, ensure_ascii=False))

    print()
    ok_n = sum(1 for c in checks if c["ok"])
    for c in checks:
        print(("ok   " if c["ok"] else "FAIL ") + c["label"])
        if c["detail"]:
            print("      " + c["detail"])
    print(f"\n{ok_n}/{len(checks)} 通过")
    print(f"产物：{epub}")
    return 0 if ok_n == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
