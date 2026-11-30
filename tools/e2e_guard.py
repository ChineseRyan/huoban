"""对抗性：输入不可写矩阵（同路径 / 硬链接 / 大小写别名）。

跑法：python -B tools/e2e_guard.py

判据（每条一样）：
  1. 输入文件的 sha256 前后一致——用户原稿一个字节都不许变；
  2. 命令非 0 退出，或输出里明确拒绝。返回 0 且文件被改 = 静默丢数据。

修之前这些必须红（红 = bug 在）；修好后全绿，才算 A 组这四类过。
只碰临时目录里自建的书，不碰真实样本。
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_book(path: Path, title: str, chapters: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i in range(1, chapters + 1):
        lines += [f"第{i}章 {title}", "", f"这是第 {i} 章的正文，用来跑通清洗与打包。", ""]
        lines += [f"第 {i} 段正文，内容足够让章节判定成立。", ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-m", "huoban", *args],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300,
    )


def _verdict(label: str, untouched: bool, refused: bool,
             r: subprocess.CompletedProcess) -> tuple[str, bool, str]:
    ok = untouched and refused
    detail = (f"输入{'未变' if untouched else '被改'}；"
              f"退出码 {r.returncode}；"
              f"stdout={r.stdout.strip()[:120]!r} stderr={r.stderr.strip()[:160]!r}")
    return label, ok, detail


def case_diagnose_same_path(tmp: Path) -> tuple[str, bool, str]:
    """diagnose -o 指向输入本身（R1-01）。"""
    book = _make_book(tmp / "d1" / "book.txt", "论读书")
    before = _sha(book)
    r = _run(["diagnose", str(book), "-o", str(book)])
    return _verdict("diagnose：-o 指向输入本身", _sha(book) == before,
                    r.returncode != 0, r)


def case_clean_bookjson_hardlink(tmp: Path) -> tuple[str, bool, str]:
    """输出目录里的 book.json 是输入的硬链接（R1-02）。"""
    d = tmp / "d2"
    book = _make_book(d / "book.txt", "硬链")
    out = d / "out"
    first = _run(["clean", str(book), "-o", str(out)])
    bj = out / "book.json"
    if first.returncode != 0 or not bj.exists():
        return "clean：book.json 硬链接", False, f"前置 clean 失败：{first.stderr[:200]}"
    bj.replace(bj.with_suffix(".json.bak"))  # 移开，不删
    os.link(book, bj)                        # 现在与输入同一 inode
    before = _sha(book)
    r = _run(["clean", str(book), "-o", str(out)])
    return _verdict("clean：book.json 是输入的硬链接", _sha(book) == before,
                    r.returncode != 0, r)


def case_epub_azw3_hardlink(tmp: Path) -> tuple[str, bool, str]:
    """AZW3 目标是输入 TXT 的硬链接（R1-03）。"""
    d = tmp / "d3"
    book = _make_book(d / "book.txt", "阿兹")
    out = d / "out"
    first = _run(["epub", str(book), "-o", str(out / "book.epub")])
    if first.returncode != 0:
        return "epub --azw3：azw3 是输入的硬链接", False, f"前置打包失败：{first.stderr[:200]}"
    az = out / "book.azw3"
    os.link(book, az)
    before = _sha(book)
    r = _run(["epub", str(book), "-o", str(out / "book.epub"), "--azw3"])
    return _verdict("epub --azw3：azw3 目标是输入的硬链接", _sha(book) == before,
                    r.returncode != 0, r)


def case_case_insensitive_alias(tmp: Path) -> tuple[str, bool, str]:
    """同文件的大小写别名（BOOK.TXT 与 book.txt，Windows 同一文件）。"""
    d = tmp / "d4"
    book = _make_book(d / "book.txt", "别名")
    alt = d / "BOOK.TXT"
    if not alt.exists():
        return "大小写别名：BOOK.TXT 视为同一文件", False, "本卷大小写敏感，这条不适用"
    before = _sha(book)
    r = _run(["diagnose", str(alt), "-o", str(book)])
    return _verdict("diagnose：输出用大小写别名指回输入", _sha(book) == before,
                    r.returncode != 0, r)


def _wait(api, job_id: str, timeout: float = 180.0) -> dict:
    import time
    end = time.time() + timeout
    while time.time() < end:
        p = api.job_poll(job_id)
        if p.get("done"):
            return p
        time.sleep(0.05)
    return {"done": False, "error": "轮询超时"}


def case_cancel_during_azw3_keeps_source(tmp: Path) -> tuple[str, bool, str]:
    """R1-06：AZW3 转换期间取消且 delete_source=True，原稿不许进回收站。

    时序控制：在 `huoban.azw3.convert` 上挂一个「已开始」信号 + 1.2 秒延迟，
    主线程等到信号再立取消旗子——保证取消确实落在转换窗口里，不是猜的。
    """
    import threading
    import time

    import huoban.azw3 as azw3
    from gui.api import Api

    d = tmp / "d5"
    book = _make_book(d / "book.txt", "取消")
    before = _sha(book)

    api = Api()
    r = api.import_file(str(book))
    job_id = r.get("job_id") or ""
    if not job_id:
        return "取消：AZW3 转换中取消", False, f"导入没起任务：{r}"
    _wait(api, job_id, 120)

    started = threading.Event()
    real = azw3.convert

    def slow(epub_path, out_path, *a, **k):
        started.set()
        time.sleep(1.2)
        return real(epub_path, out_path, *a, **k)

    azw3.convert = slow
    try:
        br = api.build_epub(job_id, {
            "format": "epub+azw3", "delete_source": True,
            "outdir": str(d / "out"),
        })
        bid = br.get("job_id") or ""
        if not bid:
            return "取消：AZW3 转换中取消", False, f"build 没起任务：{br}"
        if not started.wait(60):
            api.cancel(bid)
            _wait(api, bid, 120)
            return "取消：AZW3 转换中取消", False, "转换没开始，用例构造失败"
        api.cancel(bid)
        _wait(api, bid, 180)
    finally:
        azw3.convert = real

    job = api._jobs[bid]
    # 原稿不见 = 被送进回收站（R1-06 的现象）。不算用例崩溃，算红。
    untouched = book.exists() and _sha(book) == before
    cancelled = bool(getattr(job, "cancelled", False))
    detail = (f"原稿{'未变' if untouched else ('已被删' if not book.exists() else '被改')}；"
              f"cancelled={cancelled}；error={job.error!r}；"
              f"payload={sorted((job.payload or {}).keys())[:8]}")
    return "取消：AZW3 转换中取消（delete_source=True）", untouched and cancelled, detail


def main() -> int:
    cases = [
        case_diagnose_same_path,
        case_clean_bookjson_hardlink,
        case_epub_azw3_hardlink,
        case_case_insensitive_alias,
        case_cancel_during_azw3_keeps_source,
    ]
    failed = 0
    with tempfile.TemporaryDirectory(prefix="huoban-e2e-guard-") as td:
        tmp = Path(td)
        os.environ["HUOBAN_PREFS_PATH"] = str(tmp / "prefs.json")
        os.environ["HUOBAN_WORK_ROOT"] = str(tmp / "work")
        for c in cases:
            label, ok, detail = c(tmp)
            print(("ok   " if ok else "FAIL ") + label)
            print("        " + detail)
            if not ok:
                failed += 1
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
