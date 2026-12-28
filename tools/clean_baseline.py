# -*- coding: utf-8 -*-
"""`huoban.clean` 全量快照层 + 棘轮 + 正确性层支撑（#W184，0.5.0 第一批）。

**不改 `huoban/clean.py`；样本只读；不提交、不推送。**

三批真书（已核实位置，口径见 #W184 裁定；不写死 124/351/51，按实际可读本数）：
  批次1 124 本章节识别 A/B：根 `E:\\文档\\txt\\小说`，`tools/batch_check.py`
        `sample_books(root,124,MIN_BYTES=307200)` 等距抽 → 124 本真 TXT。
  批次2 真 EPUB 重排往返：`backups/epub-corpus-20261028/epubs-readable.txt`（349 行），
        照 `gate_import.drive_path` 做 `/d/…`、`/e/…`→`X:/…`，**排除 `$RECYCLE.BIN`**、
        `is_file`、可当 zip 打开；**EPUB→`read_epub_with_report`→章节树→`render_txt` 成 TXT
        →喂 `clean.py`**（clean.py 吃 TXT；不把 EPUB 中间态当输入）；重新落一份清单。
        （条目写 351，找不到对应清单；本机实测见产出 list + `stats`。）
  批次3 整本糊成一行：`E:\\文档\\txt\\小说` 真书，`diagnose.whole_book_in_one_line`
        （一行 >3000 字即 `suspected`）筛查（51 本原始集没落盘；命中几本建几本，不凑数；
        命中<3 时附 `backups/corpus-20261025/one_line/` 16 本**合成件作反证**，不顶替真书）。
        13307 本过长时用 `sample_books` 等距抽一批扫。

一条命令：
    python -B tools/clean_baseline.py build   # 扫三批，产 baseline JSON + 清单
    python -B tools/clean_baseline.py check   # 跑全部指纹，比 baseline，输出「一致 N 本 / 变化 M 本 + 差异」
    python -B tools/clean_baseline.py update --batch <key> --sample <id>   # 棘轮：人确认变好后单样本更新
    python -B tools/clean_baseline.py stats   # 只报三批来源/数量
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from concurrent.futures import ProcessPoolExecutor
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from huoban import clean as _clean_mod  # noqa: E402  —— 只调用，不改
from huoban.diagnose import whole_book_in_one_line  # noqa: E402
from huoban.encoding import decode, detect  # noqa: E402
from huoban.epubread import read_epub_with_report  # noqa: E402
from huoban.render import render_txt  # noqa: E402

import batch_check  # noqa: E402  —— 复用 sample_books + DEFAULT_ROOT + MIN_BYTES
from clean_fingerprint import FINGERPRINT_KEYS, fingerprint  # noqa: E402

TXT_ROOT = Path(r"E:\文档\txt\小说")
BATCH1_LIMIT = 124
MIN_BYTES = batch_check.MIN_BYTES

EPUB_CORPUS = ROOT / "backups" / "epub-corpus-20261028"
EPUB_LIST_SRC = EPUB_CORPUS / "epubs-readable.txt"
EPUB_LIST_OUT = ROOT / "tools" / "clean-baseline-050.epub-list.txt"      # 重新落的清单
ONELINE_SYNTH_DIR = ROOT / "backups" / "corpus-20261025" / "one_line"    # 合成反证件

BASELINE_JSON = ROOT / "tests" / "clean-baseline-050.json"
BASELINE_META = ROOT / "tests" / "clean-baseline-050.meta.json"

WORK_TMP = ROOT / "backups" / "clean-baseline-050" / "reflow-txt"        # 落 TXT 临时（不改样本）

# ---------------------------------------------------------------------------
# 批次来源
# ---------------------------------------------------------------------------

def _drive_path(line: str) -> Path:
    """照 `backups/epub-corpus-20261028/gate_import.py::drive_path`：`/e/xxx`→`E:/xxx`。"""
    m = re.match(r"^/([a-zA-Z])(/.*|$)", line)
    if m:
        return Path(m.group(1).upper() + ":" + (m.group(2) or "/"))
    return Path(line)


def batch1_books() -> list[Path]:
    return batch_check.sample_books(TXT_ROOT, BATCH1_LIMIT, MIN_BYTES)


def batch2_epubs() -> tuple[list[Path], dict]:
    raw = [l.strip() for l in EPUB_LIST_SRC.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
    RECY = chr(36) + "RECYCLE.BIN"  # '$RECYCLE.BIN'
    listed = len(raw)
    recycle_excluded = sum(1 for l in raw if RECY in l.upper())
    nonrec = [l for l in raw if RECY not in l.upper()]
    cand = [_drive_path(l) for l in nonrec]
    not_exist = [p for p in cand if not p.is_file()]
    exist = [p for p in cand if p.is_file()]
    good: list[Path] = []
    bad_zip: list[Path] = []
    for p in exist:
        try:
            with zipfile.ZipFile(p) as z:
                z.namelist()
            good.append(p)
        except Exception:
            bad_zip.append(p)
    stats = {
        "source_list": str(EPUB_LIST_SRC), "listed": listed,
        "recyclebin_excluded": recycle_excluded, "not_exist": len(not_exist),
        "is_file": len(exist), "zip_openable": len(good), "bad_zip": len(bad_zip),
        "bad_zip_paths": [str(p) for p in bad_zip],
    }
    return good, stats


def _read_text(p: Path) -> str:
    raw = p.read_bytes()
    try:
        enc = detect(raw)[0].encoding
    except Exception:
        enc = "utf-8"
    return decode(raw, enc)


def batch3_oneline(scan_limit: int | None = None) -> tuple[list[Path], dict]:
    """扫真书找 `whole_book_in_one_line.suspected`。`scan_limit`：等距抽 N 本扫（不一次全扫）。"""
    root = TXT_ROOT
    if not root.is_dir():
        return [], {"root": str(root), "scanned": 0, "hit": 0, "note": "root missing"}
    if scan_limit is not None:
        pool = batch_check.sample_books(root, scan_limit, MIN_BYTES)
    else:
        pool = sorted(p for p in root.rglob("*.txt") if p.is_file() and p.stat().st_size >= MIN_BYTES)
    hits: list[Path] = []
    scanned = 0
    for p in pool:
        scanned += 1
        try:
            raw = p.read_bytes()
        except Exception:
            continue
        # 整本糊成一行只看「有没有 >3000 字的行」，不需要完美解码；快扫用 utf-8+replace
        text = raw.decode("utf-8", errors="replace")
        try:
            r = whole_book_in_one_line(text.splitlines())
        except Exception:
            continue
        if r.get("suspected"):
            hits.append(p)
    info = {"root": str(root), "scanned": scanned, "hit": len(hits),
            "hit_paths": [str(p) for p in hits], "scan_limit": scan_limit}
    # 命中 <3：附合成件作反证（不顶替真书）
    if len(hits) < 3:
        info["synthetic_anti_regression"] = str(ONELINE_SYNTH_DIR)
        info["synthetic_anti_regression_count"] = len(list(ONELINE_SYNTH_DIR.glob("*.txt"))) if ONELINE_SYNTH_DIR.is_dir() else 0
        info["note"] = "hit<3；合成件仅作『必红』反证，不顶替真书覆盖"
    return hits, info


# ---------------------------------------------------------------------------
# 指纹
# ---------------------------------------------------------------------------

def fp_txt_path(p: Path) -> dict:
    return fingerprint(_clean_mod.clean_file(p))


def reflow_epub_to_txt(epub: Path, out_dir: Path) -> Path:
    """EPUB→`read_epub_with_report`→章节树→`render_txt`→写 TXT（只读源；不改 EPUB）。"""
    imported = read_epub_with_report(epub)  # 不传 image_dir：不落图片
    txt = render_txt(imported.book)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 不同目录下可能同名（如许多 out.epub）；并行核对时共用 stem 会互相覆盖，按完整路径哈希隔离。
    tag = hashlib.sha1(str(epub.resolve()).encode("utf-8")).hexdigest()[:12]
    dst = out_dir / f"{epub.stem}-{tag}.txt"
    dst.write_text(txt, encoding="utf-8")
    return dst


def fp_epub_path(epub: Path, work: Path) -> dict:
    txt = reflow_epub_to_txt(epub, work)
    return fingerprint(_clean_mod.clean_file(txt))


def _sample_id(kind: str, p: Path) -> str:
    return f"{kind}:{p}"


# ---------------------------------------------------------------------------
# baseline
# ---------------------------------------------------------------------------

def build(scan_limit: int | None = 128) -> dict:
    b1 = batch1_books()
    b2, b2stats = batch2_epubs()
    b3hits, b3info = batch3_oneline(scan_limit=scan_limit)  # 等距抽 scan_limit 扫；13307 过长
    # 重新落清单（批次2）
    lines = ["# 0.5.0 基线批次2：真 EPUB 清单（从 backups/epub-corpus-20261028/epubs-readable.txt 重新落盘）",
             f"# 源 {EPUB_LIST_SRC} 共 {b2stats['listed']} 行；排除 $RECYCLE.BIN {b2stats['recyclebin_excluded']}；"
             f"不存在 {b2stats['not_exist']}；is_file {b2stats['is_file']}；可读 zip {b2stats['zip_openable']}；"
             f"剩 {len(b2)} 本；BadZipFile {b2stats['bad_zip']}。**不写成 351**。",
             *[str(p) for p in b2]]
    EPUB_LIST_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    samples: list[dict] = []
    workers = max(2, (os.cpu_count() or 4) - 1)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        # 三批独立，并行（AGENTS：独立工作并发）。单本读不了只跳过它，不拖垮整批。
        b1_fps = list(ex.map(_fp_txt_safe, [str(p) for p in b1]))
        b2_fps = list(ex.map(_fp_epub_safe, [(str(p), str(WORK_TMP)) for p in b2]))
        b3_fps = list(ex.map(_fp_txt_safe, [str(p) for p in b3hits]))
        anti_fps = list(ex.map(_fp_txt_safe,
                               [str(p) for p in sorted(ONELINE_SYNTH_DIR.glob("*.txt"))])) \
            if len(b3hits) < 3 and ONELINE_SYNTH_DIR.is_dir() else []
    for p, fp in zip(b1, b1_fps, strict=False):
        if fp is None:
            continue
        samples.append({"id": _sample_id("b1", p), "batch": "b1_chapter_ab", "kind": "txt",
                        "path": str(p), "fp": fp})
    for p, fp in zip(b2, b2_fps, strict=False):
        if fp is None:
            print(f"跳过 EPUB（读不了，不入基线）：{p}", file=sys.stderr)
            continue
        samples.append({"id": _sample_id("b2", p), "batch": "b2_epub_reflow", "kind": "epub",
                        "path": str(p), "fp": fp})
    for p, fp in zip(b3hits, b3_fps, strict=False):
        if fp is None:
            continue
        samples.append({"id": _sample_id("b3", p), "batch": "b3_oneline", "kind": "txt",
                        "path": str(p), "fp": fp})
    # 合成反证件（不计入真书覆盖；合成不顶替真书，仅『必红』反证）
    anti: list[dict] = []
    anti_src = sorted(ONELINE_SYNTH_DIR.glob("*.txt")) if ONELINE_SYNTH_DIR.is_dir() else []
    for p, fp in zip(anti_src, anti_fps, strict=False):
        if fp is None:
            continue
        anti.append({"id": _sample_id("b3synthetic", p), "kind": "txt-synthetic-anti",
                     "path": str(p), "fp": fp})
    samples.extend(anti)

    meta = {
        "version": "0.5.0-clean-baseline-1",
        "fingerprint_keys": FINGERPRINT_KEYS,
        "batch1": {"root": str(TXT_ROOT), "cmd": "batch_check.sample_books(root,124,MIN_BYTES=307200)",
                   "limit": BATCH1_LIMIT, "min_bytes": MIN_BYTES, "count": len(b1)},
        "batch2": {**b2stats, "count": len(b2), "list_out": str(EPUB_LIST_OUT),
                   "chain": "EPUB->read_epub_with_report->render_txt->clean.py (TXT)",
                   "claimed_in_todo": 351},
        "batch3": {**b3info, "count": len(b3hits)},
        "synthetic_anti_regression": len(anti),
        "notes": "只存轻量指纹 JSON；不存整本正文/EPUB；样本只读；不凑数到 124/351/51。",
    }
    BASELINE_JSON.parent.mkdir(parents=True, exist_ok=True)
    BASELINE_JSON.write_text(json.dumps({"meta": meta, "samples": samples}, ensure_ascii=False, indent=1),
                             encoding="utf-8")
    BASELINE_META.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def _fp_txt_safe(p: str):
    try:
        return fingerprint(_clean_mod.clean_file(p))
    except Exception:
        return None


def _fp_epub_safe(args):
    p, work = args
    try:
        return fp_epub_path(Path(p), Path(work))
    except Exception:
        return None


def _load_baseline() -> dict:
    return json.loads(BASELINE_JSON.read_text(encoding="utf-8"))


def _current_fp(sample: dict) -> dict:
    p = Path(sample["path"])
    if sample["kind"] == "epub":
        return fp_epub_path(p, WORK_TMP)
    return fp_txt_path(p)


def _current_fp_safe(sample: dict):
    try:
        return _current_fp(sample), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def check(which: str = "all") -> dict:
    base = _load_baseline()
    selected = [s for s in base["samples"] if which == "all" or s["batch"] == which]
    consistent = 0
    changed: list[dict] = []
    errors: list[dict] = []
    total = len(selected)
    workers = max(2, (os.cpu_count() or 4) - 1)
    with ProcessPoolExecutor(max_workers=workers) as ex:  # 独立样本并行
        results = list(ex.map(_current_fp_safe, selected))
    for s, (cur, err) in zip(selected, results, strict=False):
        if err is not None:
            errors.append({"id": s["id"], "error": err})
            continue
        diffs = {k: {"baseline": s["fp"].get(k), "current": cur.get(k)}
                 for k in FINGERPRINT_KEYS if s["fp"].get(k) != cur.get(k)}
        if diffs:
            changed.append({"id": s["id"], "batch": s["batch"], "diff": diffs})
        else:
            consistent += 1
    return {"consistent": consistent, "changed": len(changed), "errors": len(errors),
            "total": total, "changed_detail": changed, "error_detail": errors}


def update_sample(batch: str, sample_id: str) -> dict:
    """棘轮：**人确认确实变好了**才单样本更新。先 `check` 看 diff，再 update 单条。"""
    base = _load_baseline()
    hit = None
    for s in base["samples"]:
        if s["id"] == sample_id and (not batch or s["batch"] == batch):
            hit = s
            break
    if hit is None:
        raise SystemExit(f"找不到样本：batch={batch} id={sample_id}")
    hit["fp"] = _current_fp(hit)
    BASELINE_JSON.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"updated": sample_id, "fp": hit["fp"]}


def stats() -> dict:
    b1 = len(batch1_books())
    b2, b2stats = batch2_epubs()
    b3hits, b3info = batch3_oneline(scan_limit=512)  # 等距抽 512 扫，报 N + hit（不一次全扫）
    return {"batch1_txt_count": b1, "batch1_root": str(TXT_ROOT),
            "batch2_epub": b2stats, "batch2_count": len(b2),
            "batch3_scan_512": b3info}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["build", "check", "update", "stats"])
    ap.add_argument("--batch", default="all")
    ap.add_argument("--sample", default="")
    args = ap.parse_args()
    if args.command == "build":
        meta = build()
        print(json.dumps(meta, ensure_ascii=False, indent=1))
        return 0
    if args.command == "check":
        out = check("all" if args.batch == "all" else args.batch)
        print(f"一致 {out['consistent']} 本 / 变化 {out['changed']} 本 / 出错 {out['errors']} 本（共 {out['total']}）")
        for c in out["changed_detail"]:
            print("  变化", c["id"])
            for k, v in c["diff"].items():
                print(f"    {k}: baseline={v['baseline']!r} current={v['current']!r}")
        for e in out["error_detail"]:
            print("  出错", e["id"], e["error"])
        return 0 if (out["changed"] == 0 and out["errors"] == 0) else 1
    if args.command == "update":
        print(json.dumps(update_sample(args.batch, args.sample), ensure_ascii=False, indent=1))
        return 0
    if args.command == "stats":
        print(json.dumps(stats(), ensure_ascii=False, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
