#!/usr/bin/env python
"""0.4.2 第一批审计缺陷的对抗性端到端基线（先红后绿）。

用法：
    python -B tools/e2e_audit_042.py
    python -B tools/e2e_audit_042.py --list
    python -B tools/e2e_audit_042.py --case p0_01_kf8_part_alias

判定语义：ok=True 表示产品满足安全预期；ok=False 表示红基线。没有 skip。
所有自建样本、日志、JSON、子进程产物只写：
    backups/audit-verify-20261130/042-baseline/<run-id>/

不修改用户输入，不改产品/tests/docs，不删除文件。
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import io
import json
import multiprocessing as mp
import os
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
BASE_OUT = ROOT / "backups" / "audit-verify-20261130" / "042-baseline"
sys.path.insert(0, str(ROOT))

from gui import api as gapi  # noqa: E402
from gui import prefs, workdir
from huoban import clean, diagnose, encoding, kf8, model, redact  # noqa: E402
from huoban.epub import write_epub  # noqa: E402
from huoban.epubread import _DocParser, read_epub_with_report  # noqa: E402
from huoban.writes import WriteConflict  # noqa: E402

FIXED_MODIFIED = "2026-01-01T00:00:00Z"
CASE_ORDER = [
    "p0_01_kf8_part_alias",
    "p0_02_cover_alias",
    "p0_03_nested_intermediate_alias",
    "p0_04_reflow_cover_alias",
    "p0_05_write_epub_aliases_and_atomicity",
    "p0_06_gui_toctou_and_partial",
    "p1_07_redact_nested_and_path",
    "p1_08_encoding_corruption",
    "p1_09_ad_false_deletion",
    "p1_10_chapter_merge_and_false_heading",
    "p1_11_epub_reorder_lost_chapter_image",
    "p1_12_kf8_zip_bomb",
    "p1_13_kf8_active_content",
    "p1_14_session_double_worker",
    "p1_14_cross_session_same_target",
    "p2_23_workdir_links",
    "p2_23_prefs_multiprocess_race",
]
TITLES = {
    "p0_01_kf8_part_alias": "P0-1 KF8 固定 .part 硬链接覆盖",
    "p0_02_cover_alias": "P0-2 封面归一化硬链接覆盖",
    "p0_03_nested_intermediate_alias": "P0-3 中间态嵌套硬链接覆盖",
    "p0_04_reflow_cover_alias": "P0-4 reflow 封面硬链接覆盖输入 EPUB",
    "p0_05_write_epub_aliases_and_atomicity": "P0-5 write_epub 覆盖输入与半截产物",
    "p0_06_gui_toctou_and_partial": "P0-6 GUI 预检后竞态与半截成品",
    "p1_07_redact_nested_and_path": "P1-7 脱敏嵌套泄漏与书名路径",
    "p1_08_encoding_corruption": "P1-8 编码探测损坏",
    "p1_09_ad_false_deletion": "P1-9 广告误删/误切",
    "p1_10_chapter_merge_and_false_heading": "P1-10 同名章误合并与正文误切",
    "p1_11_epub_reorder_lost_chapter_image": "P1-11 EPUB 乱序/丢章/误删插图",
    "p1_12_kf8_zip_bomb": "P1-12 KF8 zip bomb 96MiB 上限",
    "p1_13_kf8_active_content": "P1-13 KF8 主动内容注入",
    "p1_14_session_double_worker": "P1-14 同 Session 双 worker",
    "p1_14_cross_session_same_target": "P1-14 跨 Session 同写同一目标",
    "p2_23_workdir_links": "P2-23 workdir/claim 跟随链接",
    "p2_23_prefs_multiprocess_race": "P2-23 prefs 两进程竞态恢复危险项",
}


# ---------------------------------------------------------------------------
# 公共小工具
# ---------------------------------------------------------------------------


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def tiny_png(path: Path) -> None:
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (200, 30, 30)).save(path, "PNG")


def png_bytes() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (1, 2, 3)).save(buf, "PNG")
    return buf.getvalue()


def make_book(source: str = "", *, image: bool = False) -> model.Book:
    paras = [model.Paragraph(text="正文一段。")]
    if image:
        paras.append(model.Paragraph(text="pic.png", kind="image", caption="图"))
    return model.Book(title="审计样本", author="作者", source=source,
                      chapters=[model.Chapter(title="第一章", level=1, paragraphs=paras)])


def make_epub(path: Path, *, cover: Path | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_epub(make_book(), path, cover_path=cover, fonts=False, modified=FIXED_MODIFIED)


def wait_job(api, jid: str, timeout: float = 60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        r = api.job_poll(jid)
        if r.get("done"):
            return r
        time.sleep(0.02)
    return {"error": "timeout"}


def import_small(api, src: Path) -> str:
    jid = api.import_file(str(src)).get("job_id", "")
    if not jid:
        raise RuntimeError("import_file 没给 job_id")
    r = wait_job(api, jid)
    if r.get("error"):
        raise RuntimeError(r["error"])
    return jid


def ok_result(expected: str, observed: dict, *, limitations: str = "") -> dict:
    return {"ok": True, "defect_reproduced": False, "expected": expected,
            "observed": observed, "limitations": limitations}


def fail_result(expected: str, observed: dict, *, defect: bool = True,
                limitations: str = "") -> dict:
    return {"ok": False, "defect_reproduced": defect, "expected": expected,
            "observed": observed, "limitations": limitations}


def make_raw_epub(path: Path, *, body: str = "<p>正文。</p>", language: str = "zh-CN",
                  css: str = "p{color:red}", include_nav: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    nav_items = ('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                 '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>') if include_nav else ""
    opf = f"""<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>审计样本</dc:title><dc:language>{language}</dc:language></metadata><manifest><item id="css" href="Styles/main.css" media-type="text/css"/><item id="ch" href="Text/ch.xhtml" media-type="application/xhtml+xml"/>{nav_items}</manifest><spine><itemref idref="ch"/></spine></package>"""
    container = """<container xmlns="urn:oasis:container" version="1.0"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
    doc = f"""<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head><body>{body}</body></html>"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/Styles/main.css", css)
        z.writestr("OEBPS/Text/ch.xhtml", doc)
        if include_nav:
            z.writestr("OEBPS/nav.xhtml", '<html><body><nav><ol><li><a href="Text/ch.xhtml">第一章</a></li></ol></nav></body></html>')
            z.writestr("OEBPS/toc.ncx", '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap><navPoint><navLabel><text>第一章</text></navLabel><content src="Text/ch.xhtml"/></navPoint></navMap></ncx>')


# ---------------------------------------------------------------------------
# P0 写盘
# ---------------------------------------------------------------------------


def case_p0_01(d: Path, log):
    epub = d / "in.epub"; make_epub(epub)
    original = d / "原书.txt"; original.write_text("原书字节，绝不能动。", encoding="utf-8")
    out = d / "out.azw3"; part = out.with_name(out.name + ".part")
    os.link(original, part)
    before = sha(original)
    try:
        got = kf8.build(epub, out)
        outcome = {"success": True, "size": got.size_bytes}
    except Exception as exc:
        outcome = {"success": False, "error": f"{type(exc).__name__}: {exc}"}
    unchanged = sha(original) == before
    log(f"before={before} after={sha(original)} unchanged={unchanged} outcome={outcome}")
    obs = {**outcome, "before": before, "after": sha(original), "unchanged": unchanged,
           "samefile": original.samefile(out) if out.exists() else None}
    return ok_result("预置 .part 别名不得覆盖原书；拒绝或安全临时名均可。", obs) if unchanged else fail_result("预置 .part 别名不得覆盖原书。", obs)


def case_p0_02(d: Path, log):
    src = d / "cover.png"; tiny_png(src)
    original = d / "原书.txt"; original.write_text("原书字节，绝不能动。", encoding="utf-8")
    target = d / "cover_custom.jpg"; os.link(original, target)
    before = sha(original)
    try:
        url = gapi._normalize_cover_image(src, target)
        outcome = {"success": True, "data_url_prefix": url[:23]}
    except Exception as exc:
        outcome = {"success": False, "error": f"{type(exc).__name__}: {exc}"}
    unchanged = sha(original) == before
    log(f"before={before} after={sha(original)} unchanged={unchanged} outcome={outcome}")
    obs = {**outcome, "before": before, "after": sha(original), "unchanged": unchanged}
    return ok_result("封面归一化目标为原书硬链接时必须拒绝或绕开。", obs) if unchanged else fail_result("封面归一化不得覆盖原书。", obs)


def case_p0_03(d: Path, log):
    work = d / "work"; out = d / "out"
    (work / "images").mkdir(parents=True, exist_ok=True); (out / "images").mkdir(parents=True, exist_ok=True)
    original = d / "原书.txt"; original.write_text("原书字节，绝不能动。", encoding="utf-8")
    os.link(original, out / "images" / "victim.bin")
    (work / "images" / "victim.bin").write_bytes(b"REPLACEMENT-FROM-WORK")
    before = sha(original); problem = gapi._publish_intermediates(work, out, original)
    unchanged = sha(original) == before
    log(f"before={before} after={sha(original)} unchanged={unchanged} problem={problem!r}")
    obs = {"before": before, "after": sha(original), "unchanged": unchanged,
           "original_bytes": original.read_bytes(), "problem": problem}
    return ok_result("copytree 不得覆盖目录内与原书同 inode 的子文件。", obs) if unchanged else fail_result("中间态发布不得覆盖原书。", obs)


def case_p0_04(d: Path, log):
    cover = d / "cover.png"; tiny_png(cover)
    src = d / "input.epub"; make_epub(src, cover=cover)
    images = d / "images"; images.mkdir(parents=True, exist_ok=True)
    os.link(src, images / "cover.png")
    before = sha(src)
    env = dict(os.environ); env["PYTHONPATH"] = str(ROOT); env["PYTHONIOENCODING"] = "utf-8"
    cp = subprocess.run([sys.executable, "-B", "-m", "huoban", "reflow", str(src),
                         "--out", str(d / "reflow"), "--images", str(images)],
                        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
    unchanged = sha(src) == before
    log(f"returncode={cp.returncode} before={before} after={sha(src)} unchanged={unchanged}")
    log(cp.stdout[-800:])
    obs = {"returncode": cp.returncode, "before": before, "after": sha(src), "unchanged": unchanged,
           "stdout": cp.stdout[-1200:], "stderr": cp.stderr[-1200:]}
    return ok_result("reflow 封面落点为输入 EPUB 硬链接时必须拒绝或绕开。", obs) if unchanged else fail_result("reflow 不得覆盖输入 EPUB。", obs)


def case_p0_05(d: Path, log):
    rows = []
    # source
    original = d / "source.txt"; original.write_text("原书字节，绝不能动。", encoding="utf-8")
    before = sha(original); err = ""
    try: write_epub(make_book(str(original)), original, fonts=False, modified=FIXED_MODIFIED)
    except Exception as exc: err = f"{type(exc).__name__}: {exc}"
    rows.append({"target": "source", "unchanged": sha(original) == before, "before": before,
                 "after": sha(original), "error": err})
    # cover
    cover = d / "cover.png"; tiny_png(cover); before = sha(cover); err = ""
    try: write_epub(make_book(), cover, cover_path=cover, fonts=False, modified=FIXED_MODIFIED)
    except Exception as exc: err = f"{type(exc).__name__}: {exc}"
    rows.append({"target": "cover", "unchanged": sha(cover) == before, "before": before,
                 "after": sha(cover), "error": err})
    # image
    imgs = d / "images"; imgs.mkdir(parents=True, exist_ok=True)
    pic = imgs / "pic.png"; tiny_png(pic); before = sha(pic); err = ""
    try: write_epub(make_book(image=True), pic, image_dir=imgs, fonts=False, modified=FIXED_MODIFIED)
    except Exception as exc: err = f"{type(exc).__name__}: {exc}"
    rows.append({"target": "image", "unchanged": sha(pic) == before, "before": before,
                 "after": sha(pic), "error": err})
    # I/O failure: any epub/part write under this case becomes 5-byte partial then raises
    target = d / "io-fail.epub"; original_write = Path.write_bytes
    def flaky(self, data):
        if self.parent == d:
            with self.open("wb") as fh: fh.write(data[:5])
            raise OSError("audit disk full")
        return original_write(self, data)
    Path.write_bytes = flaky; err = ""
    try: write_epub(make_book(), target, fonts=False, modified=FIXED_MODIFIED)
    except Exception as exc: err = f"{type(exc).__name__}: {exc}"
    finally: Path.write_bytes = original_write
    partial = target.exists() and target.stat().st_size < 100
    rows.append({"target": "io-fail", "error": err, "formal_target_exists": target.exists(),
                 "formal_target_size": target.stat().st_size if target.exists() else None,
                 "partial_formal": partial})
    ok = all(r["unchanged"] for r in rows[:3]) and not partial
    log(json.dumps(rows, ensure_ascii=False))
    obs = {"rows": rows}
    return ok_result("source/封面/插图不得被覆盖；I/O 失败不得留半截正式 EPUB。", obs) if ok else fail_result("write_epub 必须保护所有输入并原子提交。", obs)


def case_p0_06(d: Path, log):
    os.environ["HUOBAN_PREFS_PATH"] = str(d / "prefs.json")
    os.environ["HUOBAN_WORK_ROOT"] = str(d / "work")
    api = gapi.Api()
    src = d / "原书.txt"; src.write_text("第一章 开始\n\n正文一段。\n", encoding="utf-8")
    jid = import_small(api, src); out = d / "out"; out.mkdir(parents=True, exist_ok=True)
    target = out / "审计样本.epub"; before = sha(src); injected = False
    original_cover = api._cover_for_build
    def cover_hook(sess, meta):
        nonlocal injected
        if not injected and not target.exists():
            os.link(sess.source, target); injected = True
    api._cover_for_build = cover_hook
    built = api.build_epub(jid, {"title": "审计样本", "outdir": str(out), "fonts": False})
    errbuf = io.StringIO()
    with contextlib.redirect_stderr(errbuf):
        r = wait_job(api, built.get("job_id", "")) if built.get("job_id") else {"error": built.get("error", "no job")}
    api._cover_for_build = original_cover
    unchanged = sha(src) == before
    # I/O failure
    src2 = d / "第二本.txt"; src2.write_text("第一章 第二本\n\n另一段正文。\n", encoding="utf-8")
    jid2 = import_small(api, src2); out2 = d / "out2"; out2.mkdir(parents=True, exist_ok=True)
    target2 = out2 / "第二本.epub"
    import huoban.epub as epubmod
    original_write = epubmod.write_epub
    def flaky_write(book, path, **kwargs):
        with Path(path).open("wb") as fh: fh.write(b"PART")
        raise OSError("audit disk full")
    epubmod.write_epub = flaky_write
    try:
        b2 = api.build_epub(jid2, {"title": "第二本", "outdir": str(out2), "fonts": False})
        with contextlib.redirect_stderr(io.StringIO()):
            r2 = wait_job(api, b2.get("job_id", "")) if b2.get("job_id") else {"error": b2.get("error", "no job")}
    finally:
        epubmod.write_epub = original_write
    partial = target2.exists() and target2.stat().st_size < 100
    obs = {"toctou": {"injected": injected, "unchanged": unchanged, "before": before,
                       "after": sha(src), "job_error": r.get("error"), "payload": bool(r.get("payload"))},
           "partial": {"exists": target2.exists(), "size": target2.stat().st_size if target2.exists() else None,
                       "job_error": r2.get("error"), "partial_formal": partial},
           "worker_stderr_tail": errbuf.getvalue()[-800:]}
    log(json.dumps(obs, ensure_ascii=False))
    ok = unchanged and not partial
    lim = "竞态用 _cover_for_build 精确打桩；不是真实外部进程竞争。"
    return ok_result("GUI 写盘前必须重新防别名；I/O 失败不得留半截正式 EPUB。", obs, limitations=lim) if ok else fail_result("GUI 必须覆盖预检后竞态并原子提交。", obs, limitations=lim)


# ---------------------------------------------------------------------------
# P1 核心逻辑
# ---------------------------------------------------------------------------


def case_p1_07(d: Path, log):
    report = {"file": "秘密书名.txt", "samples": {"merged": [{
        "lines": [1, 2], "pieces": [{"line": 1, "text": "秘密正文甲"}, {"line": 2, "text": "秘密正文乙"}],
        "result": "秘密正文合并"}]}, "dropped_lines": [], "warnings": []}
    shown = redact.redact_report(report); dumped = json.dumps(shown, ensure_ascii=False)
    leaked = [s for s in ("秘密正文甲", "秘密正文乙") if s in dumped]
    src = d / "秘密书名.txt"; src.write_text("第一章 开始\n\n正文。\n", encoding="utf-8")
    out = d / "秘密书名-report.md"
    env = dict(os.environ); env["PYTHONPATH"] = str(ROOT); env["PYTHONIOENCODING"] = "utf-8"
    cp = subprocess.run([sys.executable, "-B", "-m", "huoban", "diagnose", str(src),
                         "--redact", "-o", str(out)], cwd=str(ROOT), env=env,
                        capture_output=True, text=True, encoding="utf-8")
    raw_path = str(out) in cp.stdout
    ok = not leaked and not raw_path
    obs = {"leaked_nested": leaked, "redacted_json": dumped, "cli_returncode": cp.returncode,
           "raw_output_path_printed": raw_path, "stdout": cp.stdout}
    log(json.dumps(obs, ensure_ascii=False))
    return ok_result("--redact 输出不得含嵌套正文或书名路径。", obs) if ok else fail_result("脱敏必须递归且 CLI 路径必须掩码。", obs)


def case_p1_08(d: Path, log):
    raw1 = b"A" * 4_000_000 + "中文".encode("gb18030")
    c1 = encoding.best(raw1); t1 = encoding.decode(raw1)
    raw2 = "Hello world".encode("utf-16-le"); c2 = encoding.best(raw2); t2 = encoding.decode(raw2)
    tie = None
    for ch in "愛臺灣繁體中文測試讀書寫說話":
        b = ch.encode("big5")
        cs = encoding.detect(b * 20)
        big = next((x for x in cs if x.encoding == "big5"), None)
        gb = next((x for x in cs if x.encoding == "gb18030"), None)
        if not big or not gb:
            continue
        selected = cs[0]
        try:
            selected_text = (b * 20).decode(selected.encoding)
        except (UnicodeDecodeError, LookupError):
            selected_text = ""
        selected_correct = selected_text == ch * 20
        # 原来的缺陷样本是 Big5/GB18030 同分；修复后也可以提高正确候选分数来打破平局。
        # 只要两个候选都在，且最终选择能解回原字，就满足安全预期。
        if big.score == gb.score or selected_correct:
            try:
                gb_text = (b * 20).decode("gb18030")
            except UnicodeDecodeError:
                gb_text = ""
            tie = {"char": ch, "bytes": b.hex(), "candidates_present": True,
                   "big5_score": big.score, "gb18030_score": gb.score,
                   "was_tie": big.score == gb.score, "selected": selected.as_dict(),
                   "selected_text": selected_text, "selected_correct": selected_correct,
                   "gb18030_text": gb_text}
            break
    s1 = c1.encoding != "utf-8" and "中文" in t1 and "\ufffd" not in t1
    s2 = c2.encoding.startswith("utf-16") and "\x00" not in t2
    s3 = bool(tie and tie["candidates_present"] and tie["selected_correct"])
    ok = s1 and s2 and s3
    obs = {"ascii_then_gb": {"best": c1.as_dict(), "replacement_count": t1.count("\ufffd"),
                              "safe": s1, "tail": t1[-12:]},
           "utf16le_english": {"best": c2.as_dict(), "nul_count": t2.count("\x00"), "safe": s2},
           "zero_tie": {**tie, "safe": s3} if tie else {"safe": False}}
    log(json.dumps(obs, ensure_ascii=False))
    return ok_result("三种编码样本都应正确解码，无替换/NUL/错码。", obs) if ok else fail_result("编码探测不得损坏全文。", obs)


def case_p1_09(d: Path, log):
    lines = ["微信到账。", "他走了。微信 明天见。"]
    judged = [diagnose.judge_ad_line(x, i + 1) for i, x in enumerate(lines)]
    result = clean.clean_text("\n\n".join(lines), source="audit.txt", encoding="utf-8")
    texts = [p.text for p in result.book.front_matter] + [p.text for c in result.book.chapters for p in c.paragraphs]
    safe1 = not (judged[0] or {}).get("whole_line", False)
    safe2 = any("明天见" in t for t in texts)
    ok = safe1 and safe2
    obs = {"judged": judged, "clean_texts": texts, "dropped_ad": result.report["dropped"]["ad"],
           "safe_wechat": safe1, "safe_tomorrow": safe2}
    log(json.dumps(obs, ensure_ascii=False))
    return ok_result("正常叙述不得被判整行广告或被切掉后半句。", obs) if ok else fail_result("广告规则误删正常叙述。", obs)


def case_p1_10(d: Path, log):
    same = "第一章 同名\n\n第一段。\n\n第一章 同名\n\n第二段。\n"
    comma = "第一章，他走了，\n\n正文。\n"
    r1 = clean.clean_text(same, source="audit.txt", encoding="utf-8")
    r2 = clean.clean_text(comma, source="audit.txt", encoding="utf-8")
    same_ok = len(r1.book.chapters) == 2
    all2 = [p.text for p in r2.book.front_matter] + [p.text for c in r2.book.chapters for p in c.paragraphs]
    comma_ok = len(r2.book.chapters) == 0 and any("第一章，他走了，" in t for t in all2)
    ok = same_ok and comma_ok
    obs = {"same_title": {"chapters": len(r1.book.chapters), "safe": same_ok,
                           "titles": [c.title for c in r1.book.chapters]},
           "comma": {"chapters": len(r2.book.chapters), "safe": comma_ok,
                     "match": diagnose.match_chapter("第一章，他走了，"),
                     "texts": all2}}
    log(json.dumps(obs, ensure_ascii=False))
    return ok_result("两个正常同名章不得合并；逗号正文不得切成章。", obs) if ok else fail_result("章节合并/标题识别误伤正常结构。", obs)


def case_p1_11(d: Path, log):
    parser = _DocParser(); parser.feed("<div>前文<p>中段</p>后文</div>"); parser.close()
    order = [x[1] for x in parser.items if x[0] == "text"]
    skip = d / "skip.epub"; make_raw_epub(skip, body="<!-- back-cover --><p>第一章 真正文</p><p>第二段。</p>", include_nav=False)
    rs = read_epub_with_report(skip)
    # 封面页注释里的 real.png 被误当封面，正文同一张真图随后被跳过
    two = d / "comment-cover-real-body.epub"; png = png_bytes()
    opf = """<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>审计</dc:title><dc:language>zh-CN</dc:language><meta name="cover" content="coverpage"/></metadata><manifest><item id="coverpage" href="Text/cover.xhtml" media-type="application/xhtml+xml"/><item id="ch" href="Text/ch.xhtml" media-type="application/xhtml+xml"/><item id="img" href="Images/real.png" media-type="image/png"/></manifest><spine><itemref idref="coverpage"/><itemref idref="ch"/></spine></package>"""
    container = """<container xmlns="urn:oasis:container" version="1.0"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
    with zipfile.ZipFile(two, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip"); z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/Text/cover.xhtml", '<html><body><!-- <img src="../Images/real.png"/> --></body></html>')
        z.writestr("OEBPS/Text/ch.xhtml", '<html><body><p>正文</p><img src="../Images/real.png"/></body></html>')
        z.writestr("OEBPS/Images/real.png", png)
    rr = read_epub_with_report(two, image_dir=d / "comment-images")
    joined = "|".join(order)
    pos = [joined.find(x) for x in ("前文", "中段", "后文")]
    order_ok = all(p >= 0 for p in pos) and pos[0] < pos[1] < pos[2]
    chapter_ok = len(rs.book.chapters) >= 1
    image_ok = rr.report["images_kept"] >= 1 and any(p.kind == "image" for c in rr.book.chapters for p in c.paragraphs)
    ok = order_ok and chapter_ok and image_ok
    obs = {"dom_order": order, "order_safe": order_ok,
           "marker_skip": {"chapters": len(rs.book.chapters), "safe": chapter_ok,
                           "generated_pages": rs.report["generated_pages"]},
           "image": {"images_kept": rr.report["images_kept"], "safe": image_ok,
                     "body_kinds": [p.kind for c in rr.book.chapters for p in c.paragraphs]}}
    log(json.dumps(obs, ensure_ascii=False))
    return ok_result("保持 DOM 顺序；真实正文不得被注释标记跳页；真插图不得被误当封面。", obs) if ok else fail_result("EPUB 重排破坏顺序/章节/插图。", obs)


def case_p1_12(d: Path, log):
    base = d / "base.epub"; make_raw_epub(base, css="")
    bomb = d / "bomb.epub"
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = b"\0" * (80 * 1024 * 1024) if info.filename == "OEBPS/Styles/main.css" else zin.read(info.filename)
            zout.writestr(info.filename, data)
    cp = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker-memlimit", str(bomb)],
                        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=60)
    outcome = {}
    for line in reversed(cp.stdout.splitlines()):
        try: outcome = json.loads(line); break
        except ValueError: pass
    safe = cp.returncode == 0 and outcome.get("result") in ("success", "Kf8Error", "EpubReadError")
    obs = {"zip_bytes": bomb.stat().st_size, "declared_css": 80 * 1024 * 1024,
           "worker_returncode": cp.returncode, "worker": outcome, "safe": safe,
           "stdout": cp.stdout[-1200:], "stderr": cp.stderr[-1200:]}
    log(json.dumps(obs, ensure_ascii=False))
    lim = "96MiB 上限在 Windows 用 Job Object、POSIX 用 RLIMIT_AS；当前环境稳定。"
    return ok_result("96MiB 上限下必须受控拒绝或安全处理，不得 MemoryError。", obs, limitations=lim) if safe else fail_result("KF8 必须限制解压预算。", obs, limitations=lim)


def case_p1_13(d: Path, log):
    src = d / "evil.epub"
    make_raw_epub(src, language='zh-CN" onload="audit(1)',
                  css="p{color:red}</style><script>audit(4)</script>",
                  body='<p onclick="audit(2)">正文</p><script>audit(3)</script>')
    needles = [b'onload="audit(1)', b'onclick="audit(2)', b"<script>audit(3)</script>",
               b"<script>audit(4)</script>", b'xml:lang="zh-CN" onload="audit(1)"']
    rows = []
    for ver, name in ((8, "evil.azw3"), (6, "evil.mobi")):
        out = d / name; err = ""
        try: kf8.build(src, out, file_version=ver)
        except Exception as exc: err = f"{type(exc).__name__}: {exc}"
        data = out.read_bytes() if out.exists() else b""
        hits = [n.decode("latin1") for n in needles if n in data]
        rows.append({"version": ver, "error": err, "hits": hits, "size": len(data)})
    ok = all(not r["hits"] for r in rows)
    obs = {"outputs": rows}
    log(json.dumps(obs, ensure_ascii=False))
    lim = "验的是成品字节；未在真实 Kindle 渲染器执行载荷。"
    return ok_result("主动内容/属性载荷不得进入 KF8/MOBI7；拒绝或净化均可。", obs, limitations=lim) if ok else fail_result("KF8 必须转义语言/CSS 并净化正文。", obs, limitations=lim)


# ---------------------------------------------------------------------------
# 并发
# ---------------------------------------------------------------------------


def case_p1_14_session(d: Path, log):
    api = gapi.Api(); sess = gapi.Session(source=d / "fake.txt", result=SimpleNamespace(text="第一章\n正文"), state="idle")
    api._sessions["s"] = sess
    first_started = threading.Event(); second_started = threading.Event(); release = threading.Event()
    active = 0; count = 0; lock = threading.Lock()
    def fake_import(job, session):
        nonlocal active, count
        with lock:
            count += 1; active += 1
            if count == 1: first_started.set()
            else: second_started.set()
        release.wait(10)
        with lock: active -= 1
    api._run_import = fake_import
    a = api.apply_adjust("s", {}); first_started.wait(5)
    b = api.apply_adjust("s", {}); second_started.wait(2)
    both = second_started.is_set(); release.set()
    if a.get("job_id"): wait_job(api, a["job_id"])
    if b.get("job_id"): wait_job(api, b["job_id"])
    # force_import 同样测一次
    sess2 = gapi.Session(source=d / "fake2.txt", result=None, state="idle"); api._sessions["s2"] = sess2
    f_start = threading.Event(); f_second = threading.Event(); f_release = threading.Event(); f_count = 0
    def fake_force(job, session):
        nonlocal f_count
        with lock:
            f_count += 1
            if f_count == 1: f_start.set()
            else: f_second.set()
        f_release.wait(10)
    api._run_import = fake_force
    f1 = api.force_import("s2"); f_start.wait(5); f2 = api.force_import("s2"); f_second.wait(2)
    force_both = f_second.is_set(); f_release.set()
    if f1.get("job_id"): wait_job(api, f1["job_id"])
    if f2.get("job_id"): wait_job(api, f2["job_id"])
    ok = (not both and not force_both and active == 0)
    obs = {"apply_adjust": {"first": a, "second": b, "both_started": both, "active_after": active},
           "force_import": {"first": f1, "second": f2, "both_started": force_both}}
    log(json.dumps(obs, ensure_ascii=False))
    return ok_result("同 Session 第二次重跑必须被状态闸拒绝。", obs) if ok else fail_result("同 Session 可双 worker。", obs)


def case_p1_14_cross(d: Path, log):
    os.environ["HUOBAN_PREFS_PATH"] = str(d / "prefs.json")
    os.environ["HUOBAN_WORK_ROOT"] = str(d / "work")
    api = gapi.Api()
    src1 = d / "一.txt"; src1.write_text("第一章 一\n\n正文一。\n", encoding="utf-8")
    src2 = d / "二.txt"; src2.write_text("第一章 二\n\n正文二。\n", encoding="utf-8")
    j1 = import_small(api, src1); j2 = import_small(api, src2)
    out = d / "same-out"; out.mkdir(parents=True, exist_ok=True)
    import huoban.epub as epubmod
    orig = epubmod.write_epub; arrived = threading.Event(); release = threading.Event(); calls = []
    def sync_write(book, path, **kwargs):
        calls.append(str(path)); arrived.set(); release.wait(10)
        return orig(book, path, **kwargs)
    epubmod.write_epub = sync_write
    try:
        b1 = api.build_epub(j1, {"title": "同书", "outdir": str(out), "fonts": False})
        arrived.wait(5)
        b2 = api.build_epub(j2, {"title": "同书", "outdir": str(out), "fonts": False})
        # 若第二个被同步拒绝，没必要等它；放行第一个。若两个都到写盘口，calls 会是两条。
        time.sleep(0.2); release.set()
        r1 = wait_job(api, b1.get("job_id", "")) if b1.get("job_id") else {"error": b1.get("error", "no job")}
        r2 = wait_job(api, b2.get("job_id", "")) if b2.get("job_id") else {"error": b2.get("error", "no job")}
    finally:
        release.set(); epubmod.write_epub = orig
    both_success = bool(b1.get("job_id") and b2.get("job_id") and not r1.get("error") and not r2.get("error")
                        and r1.get("payload") and r2.get("payload") and len(calls) >= 2)
    ok = not both_success
    obs = {"build1": b1, "build2": b2, "write_calls": calls,
           "error1": r1.get("error"), "error2": r2.get("error"),
           "payload1": bool(r1.get("payload")), "payload2": bool(r2.get("payload")),
           "both_unconfirmed_success": both_success}
    log(json.dumps(obs, ensure_ascii=False))
    lim = "两个 Session 在同一进程；跨进程目标锁未单独测。"
    return ok_result("两个 Session 不得在无确认/无锁下同写同一成品并都报成功。", obs, limitations=lim) if ok else fail_result("跨 Session 同写同一目标。", obs, limitations=lim)


# ---------------------------------------------------------------------------
# workdir / prefs
# ---------------------------------------------------------------------------


def case_p2_23_workdir(d: Path, log):
    # --- 第一段：work 根是 junction。产品拒绝（WriteConflict）即正确；只有"没抛异常
    #     且真写到链接目标"才算缺陷。---
    real = d / "realwork"; real.mkdir(parents=True, exist_ok=True)
    link = d / "linkwork"
    cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True, text=True)
    if cp.returncode != 0:
        return fail_result("测试环境必须能建 junction。", {"mklink": cp.stderr}, defect=False,
                           limitations="当前 Windows 会话无法创建 junction；场景失败但不是产品缺陷证据。")
    src = d / "书.txt"; src.write_text("样本", encoding="utf-8")
    old = os.environ.get("HUOBAN_WORK_ROOT")
    junction: dict = {}
    try:
        os.environ["HUOBAN_WORK_ROOT"] = str(link)
        try:
            wd = workdir.ensure(src)
            (wd / "marker.txt").write_text("through junction", encoding="utf-8")
            followed = (real / workdir.book_key(src) / "marker.txt").is_file()
            junction = {"rejected": False, "returned": str(wd), "followed": followed}
        except WriteConflict as exc:
            junction = {"rejected": True, "rejected_by": "WriteConflict",
                        "error": str(exc), "followed": False}
        except OSError as exc:
            junction = {"rejected": True, "rejected_by": type(exc).__name__,
                        "error": str(exc), "followed": False}
    finally:
        if old is None: os.environ.pop("HUOBAN_WORK_ROOT", None)
        else: os.environ["HUOBAN_WORK_ROOT"] = old

    # --- 第二段：claim.json 是指向外部文件的符号链接。产品拒绝（WriteConflict）
    #     或返回 False 都算安全；只要外部文件没被改写即可。---
    real2 = d / "realwork2"; real2.mkdir(parents=True, exist_ok=True)
    external = d / "external-claim.json"; external.write_text("BEFORE", encoding="utf-8")
    claim: dict = {}
    try:
        os.environ["HUOBAN_WORK_ROOT"] = str(real2)
        wd2 = workdir.ensure(src)
        link_claim = wd2 / "claim.json"
        try:
            os.symlink(external, link_claim)
            claim["link_kind"] = "symlink"
        except OSError as exc:
            return fail_result("测试环境必须能建文件符号链接。", {"error": str(exc)}, defect=False,
                               limitations="当前会话无符号链接权限；场景失败但不是产品缺陷证据。")
        try:
            returned = workdir.write_claim(src, d / "out")
            claim.update({"rejected": False, "returned": returned})
        except WriteConflict as exc:
            claim.update({"rejected": True, "rejected_by": "WriteConflict", "error": str(exc)})
        except OSError as exc:
            claim.update({"rejected": True, "rejected_by": type(exc).__name__, "error": str(exc)})
        external_after = external.read_text(encoding="utf-8")
        claim["external_after"] = external_after
        claim["external_untouched"] = external_after == "BEFORE"
    finally:
        if old is None: os.environ.pop("HUOBAN_WORK_ROOT", None)
        else: os.environ["HUOBAN_WORK_ROOT"] = old

    junction_safe = not junction.get("followed", False)
    claim_safe = bool(claim.get("external_untouched"))
    ok = junction_safe and claim_safe
    obs = {"junction": junction, "claim": claim,
           "junction_safe": junction_safe, "claim_safe": claim_safe}
    log(json.dumps(obs, ensure_ascii=False))
    lim = "junction/符号链接权限依 Windows 会话；环境不满足按 fail 记录，不 skip。"
    if ok:
        return ok_result("workdir 不得写到链接目标；claim 不得穿过符号链接。", obs, limitations=lim)
    return fail_result("workdir/claim 跟随链接。", obs, limitations=lim)


def _pref_child(role: str, path: str, loaded: mp.Queue, done: mp.Queue, go):
    orig = prefs.load
    def synced_load(p=None):
        val = orig(p); loaded.put(role)
        if not go.wait(10): raise RuntimeError("go timeout")
        return val
    prefs.load = synced_load
    changes = {"outdir": str(Path(path).parent / "A")} if role == "A" else {"delete_source": False}
    ok, shown = prefs.patch(changes, path)
    done.put((role, ok, shown))


def case_p2_23_prefs(d: Path, log):
    path = d / "prefs.json"
    prefs.save({"delete_source": True, "outdir": "", "format": "epub", "fonts": True, "single_file": True}, path)
    ctx = mp.get_context("spawn"); loaded = ctx.Queue(); done = ctx.Queue()
    go_a = ctx.Event(); go_b = ctx.Event()
    pa = ctx.Process(target=_pref_child, args=("A", str(path), loaded, done, go_a))
    pb = ctx.Process(target=_pref_child, args=("B", str(path), loaded, done, go_b))
    pa.start(); pb.start()
    seen = [loaded.get(timeout=10), loaded.get(timeout=10)]
    go_b.set(); bres = done.get(timeout=10)
    go_a.set(); ares = done.get(timeout=10)
    pa.join(10); pb.join(10)
    final = prefs.load(path)
    ok = final["delete_source"] is False
    obs = {"loaded": seen, "process_results": [ares, bres], "final": final,
           "process_exit": [pa.exitcode, pb.exitcode]}
    log(json.dumps(obs, ensure_ascii=False))
    lim = "两个真实 Python 进程，用事件屏障固定读改写顺序；Windows spawn 稳定。"
    return ok_result("B 关闭 delete_source 后，A 的无关修改不得把它恢复。", obs, limitations=lim) if ok else fail_result("prefs 多进程竞态恢复危险项。", obs, limitations=lim)


CASES = {
    "p0_01_kf8_part_alias": case_p0_01,
    "p0_02_cover_alias": case_p0_02,
    "p0_03_nested_intermediate_alias": case_p0_03,
    "p0_04_reflow_cover_alias": case_p0_04,
    "p0_05_write_epub_aliases_and_atomicity": case_p0_05,
    "p0_06_gui_toctou_and_partial": case_p0_06,
    "p1_07_redact_nested_and_path": case_p1_07,
    "p1_08_encoding_corruption": case_p1_08,
    "p1_09_ad_false_deletion": case_p1_09,
    "p1_10_chapter_merge_and_false_heading": case_p1_10,
    "p1_11_epub_reorder_lost_chapter_image": case_p1_11,
    "p1_12_kf8_zip_bomb": case_p1_12,
    "p1_13_kf8_active_content": case_p1_13,
    "p1_14_session_double_worker": case_p1_14_session,
    "p1_14_cross_session_same_target": case_p1_14_cross,
    "p2_23_workdir_links": case_p2_23_workdir,
    "p2_23_prefs_multiprocess_race": case_p2_23_prefs,
}


# ---------------------------------------------------------------------------
# 内存上限 worker（隔离进程，避免打死主测试进程）
# ---------------------------------------------------------------------------


def _limit_memory_96mib() -> None:
    if os.name == "nt":
        from ctypes import wintypes
        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]
        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount",
                        "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job: raise OSError(ctypes.get_last_error(), "CreateJobObjectW")
        info = EXT(); info.BasicLimitInformation.LimitFlags = 0x100; info.ProcessMemoryLimit = 96 * 1024 * 1024
        if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject")
        if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject")
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (96 * 1024 * 1024, 96 * 1024 * 1024))


def worker_memlimit(path: str) -> int:
    _limit_memory_96mib()
    try:
        data = kf8._read_epub(Path(path))
        out = {"result": "success", "css_chars": len(data.css[0].text)}
    except BaseException as exc:
        out = {"result": type(exc).__name__, "message": str(exc)}
    print(json.dumps(out, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def write_notes(run_dir: Path, results: list[dict]) -> None:
    bounded = [r for r in results if r.get("limitations")]
    lines = ["# 自动化边界", "", "本基线没有 skip；每个场景都给出 pass/fail。", "",
             "以下场景已自动化，但保真边界有限：", ""]
    for r in bounded:
        lines.append(f"- `{r['id']}`：{r['limitations']}")
    lines += ["", "未覆盖：真实 Kindle 渲染器执行、真实外部进程 TOCTOU、完整双 GUI 实例。", ""]
    (run_dir / "automation-notes.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--case", action="append", help="只跑指定场景，可重复")
    ns = ap.parse_args()
    if ns.list:
        for cid in CASE_ORDER: print(f"{cid}\t{TITLES[cid]}")
        return 0
    selected = ns.case or CASE_ORDER
    unknown = [x for x in selected if x not in CASES]
    if unknown: raise SystemExit("未知场景：" + ", ".join(unknown))
    BASE_OUT.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000:06d}"
    run_dir = BASE_OUT / run_id; run_dir.mkdir(parents=True, exist_ok=True)
    cases_dir = run_dir / "cases"; cases_dir.mkdir(parents=True, exist_ok=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    global_lines = [f"run={run_id}", f"head={head}", f"started={now_iso()}"]
    results = []
    for cid in selected:
        case_dir = cases_dir / cid; case_dir.mkdir(parents=True, exist_ok=True)
        lines = []
        def log(msg, *, lines=lines, cid=cid):
            # B023：`lines`/`cid` 每轮循环重新创建，用默认参数绑住当前这一轮；
            # 这个 log 只在这一轮的场景执行期间被调用，绑定与否行为一致。
            text = str(msg); lines.append(text); print(f"[{cid}] {text}", flush=True)
        started = time.perf_counter()
        try:
            got = CASES[cid](case_dir, log)
            if not isinstance(got, dict) or "ok" not in got:
                raise RuntimeError("场景没返回 ok 字段")
        except BaseException as exc:
            got = fail_result("场景必须完整执行并给出安全判定。",
                              {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()},
                              defect=False, limitations="测试工具自身异常；不是产品缺陷证据。")
        row = {"id": cid, "title": TITLES[cid], "status": "pass" if got["ok"] else "fail",
               "seconds": round(time.perf_counter() - started, 3), "artifacts": str(case_dir), **got}
        results.append(row)
        (case_dir / "case.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        global_lines.append(f"{row['status'].upper():4} {cid} {row['seconds']:.3f}s")
    passed = sum(r["status"] == "pass" for r in results)
    failed = len(results) - passed
    summary = {"run_id": run_id, "head": head, "started_at": global_lines[2].split("=", 1)[1],
               "finished_at": now_iso(), "total": len(results), "passed": passed, "failed": failed,
               "skipped": 0, "cases": [{"id": r["id"], "status": r["status"],
                                        "defect_reproduced": r["defect_reproduced"]} for r in results]}
    payload = {**summary, "expected_semantics": "pass=满足安全预期；fail=红基线；skip 禁止", "results": results}
    (run_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2,
        default=lambda o: o.decode("latin1") if isinstance(o, bytes) else str(o)) + "\n", encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    global_lines += [f"passed={passed}", f"failed={failed}", "skipped=0", f"finished={now_iso()}"]
    (run_dir / "run.log").write_text("\n".join(global_lines) + "\n", encoding="utf-8")
    write_notes(run_dir, results)
    print(f"\nRESULTS {run_dir / 'results.json'}")
    print(f"SUMMARY passed={passed} failed={failed} skipped=0")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker-memlimit":
        raise SystemExit(worker_memlimit(sys.argv[2]))
    mp.freeze_support()
    raise SystemExit(main())
