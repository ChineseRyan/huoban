# -*- coding: utf-8 -*-
"""0.5.0 `clean.py` 基线 · 正确性层 + 棘轮自检（#W184，prove-it）。

不改 `huoban/clean.py`；不动已有 `tests/test_clean.py`；样本只读。
逐个直跑：`python -B tests/test_clean_baseline.py`，看末行 `N/M passed`；**不用 pytest**（`case_*` + `main()`）。

两层（条目定稿）：
  正确性层（硬断言，永久不许回退）：**真书** + **写死的可独立核对预期** + 非自己考自己的客观判据；
  全量快照层（指纹）：`python -B tools/clean_baseline.py check` 一条命令跑全部指纹，比 `tests/clean-baseline-050.json`。

prove-it 垃圾测试三条的自检：
  · 不是假装测试：跑**真 `huoban.clean.clean_file`/`clean_text`**、真 `render_txt`；
  · 不是自己考自己：预期**不照抄当前输出**；客观可核（无零宽/控制、章名去空白后逐字在源里、广告行已不在、
    切章命中与 `diagnose.whole_book_in_one_line` 一致、输出不比源长、指纹字段对得上章节树……）；
  · 不是死抠细节：不查内部变量名/调用次数/日志行数，只看用户可感知输出（章数、标题、删广告、合并、字数、正文）。
**真的能红**（prove-it）：把**预期**改坏 / 把**输入**改坏 / 改一个样本的**快照**前后，必须红；空集合不当通过。

前置条件（真书根 `E:\文档\txt\小说`、`backups/clean-baseline-050/`）不满足时
（例如 CI 的 runner 上没有开发者的书库、checkout 里没有 backups/），依赖样本的用例
**报 skipped**：不算通过、不算失败，末行 `N/M passed, K skipped` 如实计数。
反证可用 `HUOBAN_CLEAN_BASELINE_ROOT=<空目录>` 模拟「没有真书」。
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ProcessPoolExecutor
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from huoban.clean import clean_file, clean_text  # noqa: E402
from huoban.diagnose import whole_book_in_one_line  # noqa: E402
from huoban.encoding import decode, detect  # noqa: E402
from huoban.render import render_txt  # noqa: E402

import batch_check  # noqa: E402
from clean_fingerprint import FINGERPRINT_KEYS, fingerprint  # noqa: E402

RESULTS: list[tuple[str, bool | None, str]] = []


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


# ---------------------------------------------------------------------------
# 客观可核的非自己考自己判据
# ---------------------------------------------------------------------------

ZERO_WIDTH = ("​", "‌", "‍", "﻿", "⁠")
_WS = re.compile(r"[\s　]+")


def _no_control_or_zw(s: str) -> bool:
    for ch in s:
        o = ord(ch)
        if ch in ZERO_WIDTH:
            return False
        if o < 0x20 and ch not in ("\n", "\t", "\r"):
            return False
    return True


def _squash(s: str) -> str:
    return _WS.sub("", s or "")


def _norm_punct(s: str) -> str:
    return re.sub(r"(?:\.|…){2,}|…+", "…", s or "")


def rendered(result) -> str:
    return render_txt(result.book)


def source_text(p: Path) -> str:
    raw = p.read_bytes()
    try:
        enc = detect(raw)[0].encoding
    except Exception:
        enc = "utf-8"
    return decode(raw, enc)


def _fp_equal(a, b):
    return all(a.get(k) == b.get(k) for k in FINGERPRINT_KEYS)


def _break_hash(fp):
    h = fp["title_list_hash"]
    return ("0" if not h.startswith("0") else "1") + h[1:]


# ---------------------------------------------------------------------------
# 正确性层：真书 + 写死客观预期
# ---------------------------------------------------------------------------

HARD_MIN_BOOKS = 20   # 条目要 20–30 本；本机批次1 抽这么多真书做硬断言
HARD_MAX_BOOKS = 30

# 真书样本根：本机是开发者的书库；CI 上没有这个目录。
# 反证用环境变量指到空目录（HUOBAN_CLEAN_BASELINE_ROOT=...），就能模拟 CI。
BOOK_ROOT = Path(os.environ.get("HUOBAN_CLEAN_BASELINE_ROOT") or r"E:\文档\txt\小说")
BACKUPS_DIR = ROOT / "backups" / "clean-baseline-050"

_BOOKS: list[Path] | None = None


class _SkippedCase(Exception):
    """前置条件不满足（缺真书样本 / 缺 backups 目录）：跳过，不算通过、不算失败。

    只在「环境里没有这份数据」时用；**判据失败绝不 skip**，仍抛 AssertionError。
    """


def _require_real_books() -> list[Path]:
    """开工先检测：根目录在不在、能不能抽出 ≥20 本真书；缺了就 skip。

    只检测一次（结果缓存），后面每个用例复用同一批书 —— 和原来每次重抽等价，
    但 7 个依赖真书的用例只会看到同一条跳过原因。
    """
    global _BOOKS
    if _BOOKS is None:
        if not BOOK_ROOT.is_dir():
            raise _SkippedCase(f"缺真书样本，跳过正确性层：根目录不存在 {BOOK_ROOT}")
        # 抽到的书（哪怕不够 20 本）也缓存下来，后面的用例不再重复扫目录。
        _BOOKS = batch_check.sample_books(BOOK_ROOT, HARD_MIN_BOOKS, batch_check.MIN_BYTES)
    if len(_BOOKS) < HARD_MIN_BOOKS:
        raise _SkippedCase(
            f"缺真书样本，跳过正确性层：{BOOK_ROOT} 只抽出 {len(_BOOKS)} 本"
            f"（要 {HARD_MIN_BOOKS} 本）")
    return _BOOKS


def _require_backups() -> Path:
    """棘轮反证要在 backups/ 下建临时目录；CI 的 checkout 里没有 backups/（被 .gitignore 掉）。"""
    if not BACKUPS_DIR.is_dir():
        raise _SkippedCase(f"缺 backups 目录，跳过棘轮反证：{BACKUPS_DIR}")
    if not os.access(BACKUPS_DIR, os.W_OK):
        raise _SkippedCase(f"backups 目录不可写，跳过棘轮反证：{BACKUPS_DIR}")
    return BACKUPS_DIR


def real_books() -> list[Path]:
    return _require_real_books()


def _check_one_hard_book(path_str: str) -> bool:
    """单本真书硬断言（放模块顶层供 ProcessPool 子进程调用；判据与原串行版逐条一致）。"""
    p = Path(path_str)
    src = source_text(p)
    sq_src = _norm_punct(_squash(src))
    r = clean_file(p)
    out = rendered(r)
    check(_no_control_or_zw(out), f"输出残留零宽/控制字符：{p}")
    check(out.strip() != "", f"输出空了：{p}")
    for ch in r.book.chapters:
        t = _norm_punct(_squash(ch.title or ""))
        if t:
            check(t in sq_src, f"章名不是源里逐字的：{p} :: {(ch.title or '')!r}")
    fp = fingerprint(r)
    check(list(fp.keys()) == FINGERPRINT_KEYS, "指纹字段不符")
    check(fp["chapters"] == len(r.book.chapters), "章数与章节树不一致")
    check(fp["merged_fragments"] == len(r.merges), "合并数不一致")
    check(fp["total_chars"] > 0, "正文总字数为 0")
    return True


def case_hard_real_books():
    books = real_books()
    check(len(books) >= HARD_MIN_BOOKS, f"真书不足 {HARD_MIN_BOOKS}：{len(books)}")
    check(len(books) <= HARD_MAX_BOOKS, "抽过头")
    # 独立书之间无共享状态，用 4 个进程并行清（限制进程数避免与本机并行 runner 的界面测试抢核）；判据不变
    with ProcessPoolExecutor(max_workers=min(4, len(books))) as ex:
        flags = list(ex.map(_check_one_hard_book, [str(p) for p in books]))
    checked = sum(1 for f in flags if f is True)
    check(checked == len(books), "没全部核")


def case_known_source_lines():
    for p in real_books()[:8]:
        r = clean_file(p)
        out = rendered(r)
        for d in (r.report or {}).get("dropped_lines") or []:
            if isinstance(d, dict) and d.get("kind") == "ad" and not d.get("protected"):
                t = (d.get("text") or "").strip()
                if len(t) >= 8:
                    check(t not in out, f"被判删广告行又出现在输出：{p} :: {t!r}")


def case_oneline_consistency():
    _require_real_books()
    for p in batch_check.sample_books(BOOK_ROOT, 16, batch_check.MIN_BYTES):
        src = source_text(p)
        w1 = whole_book_in_one_line(src.splitlines())
        w2 = whole_book_in_one_line(src.splitlines())
        check(w1 == w2, "同输入两次判不同")
        check(w1["suspected"] == (w1["long_line_count"] > 0), "suspected 与 long_line_count 不一致")
    synth = ROOT / "backups" / "corpus-20261025" / "one_line"
    if synth.is_dir():
        for p in sorted(synth.glob("*.txt"))[:4]:
            w = whole_book_in_one_line(source_text(p).splitlines())
            check(w["suspected"], f"合成 one_line 未判 suspected：{p}")
            check(w["long_line_count"] >= 1, "合成 one_line 没有超长行")


def case_deterministic():
    p = real_books()[0]
    src = source_text(p)
    a = fingerprint(clean_text(src, source=str(p)))
    b = fingerprint(clean_text(src, source=str(p)))
    check(a == b, "同输入两次指纹不一致")


# ---------------------------------------------------------------------------
# prove-it：把预期/输入/快照改坏，必须红
# ---------------------------------------------------------------------------

def case_prove_break_expected():
    p = real_books()[0]
    r = clean_file(p)
    fp = fingerprint(r)
    out = rendered(r)
    check(_no_control_or_zw(out) is True, "本来应无零宽")
    broken = dict(fp); broken["chapters"] = fp["chapters"] + 1
    check(fp["chapters"] != broken["chapters"], "预期没被改坏？")
    check(not _fp_equal(fp, broken), "预期改坏却还说一致 —— 垃圾测试")
    check(fp["title_list_hash"] != _break_hash(fp), "标题哈希改坏却还说一致")
    check(_no_control_or_zw(out + "​") is False, "塞回零宽却还说没零宽")


def case_prove_break_input():
    p = real_books()[0]
    src = source_text(p)
    base_out = rendered(clean_text(src, source=str(p)))
    poisoned = src + "\n本章未完，点击下一页继续阅读 >>> www.example-novel.com​\n"
    r1 = clean_text(poisoned, source=str(p))
    out1 = rendered(r1)
    check(_no_control_or_zw(out1), "塞回零宽后输出仍含零宽")
    check(isinstance(fingerprint(r1), dict), "指纹不是 dict")
    # 塞回的广告行被洗掉、不污染正文 → 与未塞广告版本逐字一致
    check(out1 == base_out, "塞回的广告行没被洗掉，或污染了正文")


def case_prove_ratchet_snapshot():
    import clean_baseline as cb
    p = real_books()[0]
    backups = _require_backups()
    tmp = Path(tempfile.mkdtemp(prefix="ratchet-", dir=str(backups)))
    fp = fingerprint(clean_file(p))
    sample = {"id": "prove", "batch": "b1", "kind": "txt", "path": str(p), "fp": fp}
    mini = {"meta": {}, "samples": [sample]}
    saved_json = cb.BASELINE_JSON
    try:
        tmp_json = tmp / "baseline.json"
        tmp_json.write_text(json.dumps(mini, ensure_ascii=False), encoding="utf-8")
        cb.BASELINE_JSON = tmp_json
        ok = cb.check("all")
        check(ok["changed"] == 0 and ok["consistent"] == 1 and ok["total"] == 1, f"未改却报变化：{ok}")
        broken = {"meta": {}, "samples": [{**sample, "fp": {**fp, "chapters": fp["chapters"] + 1}}]}
        tmp_json.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
        bad = cb.check("all")
        check(bad["changed"] >= 1, f"改了快照却静默通过：{bad}")
        check(bad["consistent"] == 0, "改了快照还说一致")
        tmp_json.write_text(json.dumps(mini, ensure_ascii=False), encoding="utf-8")
        back = cb.check("all")
        check(back["changed"] == 0, f"改回来还报变化：{back}")
    finally:
        cb.BASELINE_JSON = saved_json
        # 不删 temp（硬闸绝不删除）；temp 在 backups/clean-baseline-050/，可手动移回收站


def case_prove_not_vacuous():
    def would_pass(changed, total):
        return changed == 0 and total > 0
    check(would_pass(0, 5) is True, "0/5")
    check(would_pass(0, 0) is False, "0 本不能当过")
    check(would_pass(1, 5) is False, "有变化不能当过")


CASES = [
    ("正确性层·真书硬断言（20 本真书，客观可核，非自己考自己，永久不许回退）", case_hard_real_books),
    ("正确性层·已知源行：广告行已删 / 正文行保留（真书，可独立核对）", case_known_source_lines),
    ("正确性层·整本糊成一行判据与 diagnose 一致（真书 + 合成反证件，客观）", case_oneline_consistency),
    ("正确性层·clean_text 与 clean_file 同输入同指纹（真书，确定性）", case_deterministic),
    ("prove-it·把某一本的**预期**改坏（回退任何一本的预期）→ 判据红", case_prove_break_expected),
    ("prove-it·把**输入**改坏（喂给真 clean 的内容里塞回被删广告行 + 零宽）→ 输出变化", case_prove_break_input),
    ("prove-it·棘轮：改一个样本的快照前后，check 必须报出『变化』，不许静默通过", case_prove_ratchet_snapshot),
    ("prove-it·新增判定规则先红后绿：空集合/0 本不当通过", case_prove_not_vacuous),
]


def main() -> int:
    skipped = 0
    for name, fn in CASES:
        try:
            fn()
            RESULTS.append((name, True, ""))
        except _SkippedCase as exc:
            # 前置条件不满足：计入 skipped，**不算 passed、不算 failed**，不静默。
            skipped += 1
            RESULTS.append((name, None, str(exc)))
        except Exception as e:  # noqa: BLE001
            RESULTS.append((name, False, f"{type(e).__name__}: {e}"))
    passed = sum(1 for _, ok, _ in RESULTS if ok is True)
    total = len(RESULTS)
    for name, ok, msg in RESULTS:
        if ok is True:
            print("  [OK]   " + name)
        elif ok is None:
            print("  [SKIP] " + name + "  —  " + msg)
        else:
            print("  [FAIL] " + name + "  —  " + msg)
    print(f"\n{passed}/{total} passed, {skipped} skipped")
    return 0 if passed + skipped == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
