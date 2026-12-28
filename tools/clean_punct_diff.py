"""0.7.0 行首禁则标点并段的基线前后快照与逐段核对工具。

只读真书/EPUB 样本与 tests/clean-baseline-050.json；不修改任何输入文件，也不自动改基线 JSON。
输出含真书段落的快照必须放在 git 忽略的 backups/ 下，绝不提交 git。

用法（开发机 Python）：
  python -B tools/clean_punct_diff.py snapshot --out backups/test-0.7.0/before.json
  python -B tools/clean_punct_diff.py snapshot --out backups/test-0.7.0/after.json
  python -B tools/clean_punct_diff.py verify --before ... --after ... --report backups/test-0.7.0/report.json
  python -B tools/clean_punct_diff.py selftest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import clean_fingerprint  # noqa: E402
from huoban import clean as clean_mod  # noqa: E402
from huoban.epubread import read_epub_with_report  # noqa: E402
from huoban.render import render_txt  # noqa: E402

LEADING_FORBIDDEN = frozenset("，。、；：？！”’」』）】》")
HEADING_KINDS = frozenset({"heading", "title"})
DEFAULT_WORK = ROOT / "backups" / "test-0.7.0" / "reflow-txt"
MAX_CHAIN = 24


def _blocks(book) -> list[list[str]]:
    out: list[list[str]] = []

    def add_paras(paras):
        for p in paras or []:
            out.append(["P", str(getattr(p, "kind", "body") or "body"), p.text or ""])

    add_paras(getattr(book, "front_matter", []))
    for ch in getattr(book, "chapters", []) or []:
        if (ch.title or "").strip():
            out.append(["H", str(getattr(ch, "level", 1)), ch.title])
        add_paras(ch.paragraphs)
    add_paras(getattr(book, "tail_matter", []))
    return out


def _is_blank_block(e: list[str]) -> bool:
    return e[0] == "P" and (e[1] == "blank" or not e[2].strip())


def _with_gaps(blocks: list[list[str]]) -> list[list]:
    """非空块序列：每项 [tag, kind, text, 前面相邻的空段数]。"""
    items: list[list] = []
    blanks = 0
    for b in blocks:
        if _is_blank_block(b):
            blanks += 1
            continue
        items.append([b[0], b[1], b[2], blanks])
        blanks = 0
    return items


def _plain(s: str) -> str:
    return s.lstrip("　 ")


def _merge_text(texts: list[str]) -> str:
    acc = ""
    for t in texts:
        acc = clean_mod._join(acc, _plain(t))
    return clean_mod.normalize_quotes(clean_mod.normalize_punctuation(acc))


def _chain_matches(chain: list[list], target: list) -> bool:
    if len(chain) < 2 or chain[0][:2] != target[:2] or chain[0][0] != "P":
        return False
    kind = chain[0][1]
    if kind in HEADING_KINDS or kind == "sep":
        return False
    for item in chain[1:]:
        if item[1] != kind or item[0] != "P":
            return False
        body = _plain(item[2])
        if not body or body[0] not in LEADING_FORBIDDEN:
            return False
    return _merge_text([it[2] for it in chain]) == _plain(target[2])


def _match_end(b: list[list], a: list, i: int, j: int) -> int | None:
    n = len(b)
    for end in range(i + 2, min(i + MAX_CHAIN, n) + 1):
        chain = b[i:end]
        if a[j][3] == b[i][3] and _chain_matches(chain, a[j]):
            return end
    return None


def _verify_seq(before_blocks: list, after_blocks: list, examples: list[dict]) -> tuple[int, int, int]:
    """返回 (预期并段处数, 被并掉的非空块数, 无法解释的处数)。"""
    b, a = _with_gaps(before_blocks), _with_gaps(after_blocks)
    n, m = len(b), len(a)
    i = j = 0
    merges = absorbed = bad = 0

    def note_bad(reason: str, bi: int, aj: int):
        nonlocal bad
        bad += 1
        if len(examples) < 10:
            examples.append({
                "reason": reason,
                "before": b[bi][2][:40] if bi < n else "<EOF>",
                "after": a[aj][2][:40] if aj < m else "<EOF>",
            })

    while i < n and j < m:
        if b[i][:3] == a[j][:3]:
            if b[i][3] != a[j][3]:
                note_bad("段前空段数量变化但文本未并段", i, j)
            i += 1
            j += 1
            continue
        end = _match_end(b, a, i, j)
        if end is not None:
            merges += 1
            absorbed += end - i - 1
            i = end
            j += 1
            continue
        note_bad("出现非行首禁则并段或内容变化", i, j)
        i += 1
        j += 1
    while i < n:
        note_bad("基线侧多出未匹配块", i, j)
        i += 1
    while j < m:
        note_bad("结果侧多出未匹配块", i, j)
        j += 1
    return merges, absorbed, bad


def _clean_sample(item: tuple[str, str, str, str]) -> tuple[str, dict | None, list | None, str]:
    sid, kind, raw_path, work_raw = item
    try:
        p = Path(raw_path)
        if kind == "epub":
            imported = read_epub_with_report(p)
            txt = render_txt(imported.book)
            work = Path(work_raw)
            work.mkdir(parents=True, exist_ok=True)
            dst = work / (p.stem + ".txt")
            dst.write_text(txt, encoding="utf-8")
            res = clean_mod.clean_file(dst)
        else:
            res = clean_mod.clean_file(p)
        return sid, clean_fingerprint.fingerprint(res), _blocks(res.book), ""
    except Exception as exc:  # noqa: BLE001 - 单样本失败如实记入快照供核对
        return sid, None, None, f"{type(exc).__name__}: {exc}"


def _clean_py_sha() -> str:
    return hashlib.sha256((ROOT / "huoban" / "clean.py").read_bytes()).hexdigest()


def snapshot(out_path: Path, work_dir: Path) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    base = json.loads((ROOT / "tests" / "clean-baseline-050.json").read_text(encoding="utf-8"))
    tasks = [(s["id"], s["kind"], s["path"], str(work_dir)) for s in base["samples"]]
    workers = max(2, (os.cpu_count() or 4) - 1)
    samples: dict[str, dict] = {}
    errors: dict[str, str] = {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for sid, fp, blocks, err in ex.map(_clean_sample, tasks):
            if err:
                errors[sid] = err
            else:
                samples[sid] = {"fp": fp, "blocks": blocks}
    payload = {
        "clean_py_sha256": _clean_py_sha(),
        "count": len(samples),
        "errors": errors,
        "samples": samples,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def _compare_fingerprints(before: dict, after: dict) -> dict[str, dict]:
    out = {}
    for sid in before["samples"]:
        if sid not in after["samples"]:
            continue
        bf, af = before["samples"][sid]["fp"], after["samples"][sid]["fp"]
        diff = {k: {"baseline": bf.get(k), "current": af.get(k)} for k in clean_fingerprint.FINGERPRINT_KEYS if bf.get(k) != af.get(k)}
        if diff:
            out[sid] = diff
    return out


def verify(before_path: Path, after_path: Path, report_path: Path | None) -> int:
    before = json.loads(before_path.read_text(encoding="utf-8"))
    after = json.loads(after_path.read_text(encoding="utf-8"))
    b_ids, a_ids = set(before["samples"]), set(after["samples"])
    only_before = sorted(b_ids - a_ids)
    only_after = sorted(a_ids - b_ids)
    new_errors = {sid: err for sid, err in after["errors"].items() if before["errors"].get(sid) != err}
    same_code = before.get("clean_py_sha256") == after.get("clean_py_sha256")

    changed = 0
    total_merges = total_absorbed = unexplained = 0
    bad_samples = []
    for sid in sorted(b_ids & a_ids):
        bs, as_ = before["samples"][sid], after["samples"][sid]
        if bs["blocks"] == as_["blocks"]:
            continue
        changed += 1
        examples: list[dict] = []
        merges, absorbed, bad = _verify_seq(bs["blocks"], as_["blocks"], examples)
        total_merges += merges
        total_absorbed += absorbed
        unexplained += bad
        if bad:
            bad_samples.append({"id": sid, "bad": bad, "examples": examples})

    non_determinism = bool(same_code and changed)
    fp_diff = _compare_fingerprints(before, after)
    ok = not (only_before or only_after or new_errors or unexplained or non_determinism)
    summary = {
        "ok": ok,
        "samples_total": len(before["samples"]),
        "unchanged_samples": len(b_ids & a_ids) - changed,
        "changed_samples": changed,
        "expected_punct_merges": total_merges,
        "absorbed_blocks": total_absorbed,
        "unexplained_points": unexplained,
        "unexplained_samples": len(bad_samples),
        "only_before": only_before[:20],
        "only_after": only_after[:20],
        "new_errors": dict(list(new_errors.items())[:20]),
        "new_error_count": len(new_errors),
        "fingerprint_changed_samples": len(fp_diff),
        "same_clean_py": same_code,
        "bad_sample_examples": bad_samples[:30],
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(text, encoding="utf-8")
    print(f"样本 {len(before['samples'])}：不变 {summary['unchanged_samples']} / 有变化 {changed} / 预期行首标点并段 {total_merges} 处（吸收 {total_absorbed} 块）")
    print(f"指纹变化样本 {len(fp_diff)}；无法解释变化点 {unexplained}（涉及 {len(bad_samples)} 本）；新增错误 {len(new_errors)}")
    print("VERDICT:", "PASS（全部变化均为行首禁则标点并段）" if summary["ok"] else "FAIL（有非预期变化或样本异常，禁止更新基线）")
    return 0 if ok else 1


def _b_entry(tag: str, kind: str, text: str) -> list:
    return [tag, kind, text]


def _selftest_cases() -> list[tuple[str, list, list, bool]]:
    good = [_b_entry("P", "body", "他在门口站住"), _b_entry("P", "blank", ""), _b_entry("P", "body", "，没有进去。")]
    good_after = [_b_entry("P", "body", "他在门口站住，没有进去。")]
    chain = [
        _b_entry("P", "body", "他在门口站住"),
        _b_entry("P", "body", "，没有进去"),
        _b_entry("P", "body", "。天色很暗。"),
    ]
    chain_after = [_b_entry("P", "body", "他在门口站住，没有进去。天色很暗。")]
    chap_cross = [
        _b_entry("H", "1", "第二章 起"),
        _b_entry("P", "body", "，新章第一句"),
    ]
    return [
        ("跨空行逗号并段合法", good, good_after, True),
        ("连续三片合并合法", chain, chain_after, True),
        ("跨章标题焊接必须拒", chap_cross, [chap_cross[1]], False),
        ("重复块不是合法并段", good, good + good_after, False),
        ("段前空段被吞但未并段必须拒", [_b_entry("P", "body", "甲。"), _b_entry("P", "blank", ""), _b_entry("P", "blank", ""), _b_entry("P", "body", "乙。")], [_b_entry("P", "body", "甲。"), _b_entry("P", "body", "乙。")], False),
        ("文字被改必须拒", good, [_b_entry("P", "body", "他在门口站住，没有出来。")], False),
        ("左引号开头的行被强并必须拒", [_b_entry("P", "body", "他说了一句"), _b_entry("P", "body", "“下一句开始”")], [_b_entry("P", "body", "他说了一句“下一句开始”")], False),
    ]


def selftest() -> int:
    cases = _selftest_cases()
    ok_count = 0
    for name, b, a, expect_ok in cases:
        got_m, _got_a, got_bad = _verify_seq(b, a, [])
        passed = (got_m == 1 and got_bad == 0) if expect_ok else (got_bad > 0 and got_m == 0)
        ok_count += int(passed)
        if not passed:
            print(f"FAIL {name}: got merges={got_m} bad={got_bad}, expect_ok={expect_ok}")
    print(f"\n{ok_count}/{len(cases)} passed")
    return 0 if ok_count == len(cases) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--work", type=Path, default=DEFAULT_WORK)
    v = sub.add_parser("verify")
    v.add_argument("--before", type=Path, required=True)
    v.add_argument("--after", type=Path, required=True)
    v.add_argument("--report", type=Path, default=None)
    sub.add_parser("selftest")
    ns = ap.parse_args()
    if ns.command == "snapshot":
        snap = snapshot(ns.out.resolve(), ns.work.resolve())
        print(f"snapshot saved: samples={snap['count']} errors={len(snap['errors'])} out={ns.out}")
        return 0 if not snap["errors"] else 1
    if ns.command == "verify":
        return verify(ns.before.resolve(), ns.after.resolve(), ns.report.resolve() if ns.report else None)
    return selftest()


if __name__ == "__main__":
    raise SystemExit(main())
