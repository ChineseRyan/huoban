#!/usr/bin/env python3
r"""发版前七条链路检查：`docs/release-link-checklist.md` 变成可执行的一条命令。

**文档是事实来源**：下面 `_LINKS` 的映射是对 `docs/release-link-checklist.md`
那张表的可执行投影，改了文档（加/删/改链路、改通过标准）要同步这里。脚本也会
读文档、核对七条编号仍在，文档与映射对不上会报环境错误。

每条链路的「自动检查」真跑，输出一张表：

    链路 | 自动检查 | 结果 | 说明
    结果 ∈ 绿 / 红 / 人工 / 跳过
    - 绿：对应自动检查全部通过
    - 红：任何一条自动检查失败（指出是哪条链路、哪个检查）
    - 人工：只能人工确认，不给自动结果，**不许用任何自动检查冒充**，不影响退出码，
      但必须列出来、明说「这条没验」
    - 跳过：例如第 7 条没找到发行包 `dist/huoban/huoban.exe`；**不是通过**，不影响
      退出码，但必须列出来

第 1 条 / 第 4 条：机器只测自动那半段（拖放注册+事件注入 / 同名冲突逻辑），
人拖 / 人看弹窗长相那半段在说明里标明仍需人，不冒充。第 6 条 Kindle 可用
**只能人**，`kind=人工`。

退出码：
    0  没有任何「自动」项红（人工项/跳过不算红，但会列出）
    1  任何一条自动项红 / 文档与映射对不上
    2  环境或用法错误

`--json` 可选，机器可读。库代码只返回数据；打印只在本入口脚本。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
DOC = ROOT / "docs" / "release-link-checklist.md"
TESTS = ROOT / "tests"
PACKAGED_EXE = ROOT / "dist" / "huoban" / "huoban.exe"
PACKAGED_UI = ROOT / "dist" / "huoban" / "_internal" / "gui" / "ui.html"

GREEN = "绿"
RED = "红"
MANUAL = "人工"
SKIPPED = "跳过"

# ---------------------------------------------------------------------------
# 链路映射（docs/release-link-checklist.md 的可执行投影；改文档要同步这里）
# ---------------------------------------------------------------------------

# 1 冷启动拖文件：机器测「注册 + 事件注入」那半段；人拖那半段仍需人。
DROP_CASES = [
    "case_ui_drop_listener_blocks_the_default_action",
    "case_register_drop_retries_when_listener_count_stays_zero",
    "case_register_drop_succeeds_when_count_becomes_one",
    "case_register_drop_never_double_registers_an_existing_listener",
    "case_drop_event_with_files_but_no_path_writes_diagnostic",
    "case_drop_event_with_path_does_not_log",
    "case_drop_event_without_files_does_not_log",
    "case_drop_callback_dispatches_the_path_to_the_page",
    "case_drop_callback_failure_is_logged_and_swallowed",
    "case_drop_callback_failure_before_paths_says_so",
]

# 2 偏好生效：偏好页设「只出 AZW3」→ 产物只有一个 .azw3。
PREFS_CASES = [
    "case_ui_prefs_format_always_keeps_one_lit",
    "case_ui_azw3_locked_swallows_the_click",
    "case_ui_azw3_locked_tick_uses_no_disabled",
    "case_ui_azw3_tick_initial_comes_from_the_backend",
]

# 3 输出到指定目录：④ 页「输出到」→ 成品落在那里。
OUTDIR_CASES = [
    "case_build_writes_epub_to_custom_outdir",
    "case_build_outdir_falls_back_when_unusable",
    "case_ui_meta_outdir_starts_empty",
    "case_ui_meta_outdir_follows_prefs_and_clears",
]

# 4 同名冲突：目标已有旧成品 → 弹窗 → 长按左按钮旧文件进回收站；点右按钮关窗不改。
#   机器测逻辑；人看弹窗长相那半段仍需人。
CONFLICT_CASES = [
    "case_product_overwrite_still_asks_even_with_delete_source",
    "case_overwrite_confirmation_keeps_part_names_out_of_the_done_page",
    "case_ui_overwrite_toast_stays_until_undo",
    "case_ui_overwrite_hold_waits_one_thousand_ms",
    "case_ui_overwrite_confirm_only_after_the_hold",
    "case_ui_overwrite_dialog_has_both_copy_sets",
    "case_ui_overwrite_dialog_has_no_filled_primary_button",
    "case_discard_recycles_the_product_dir",
]

_LINKS = [
    {"n": 1, "name": "冷启动拖文件", "kind": "auto",
     "note": "机器测「注册+事件注入」那半段；**人拖**那半段仍需人，不算验过",
     "gui_cases": DROP_CASES, "scripts": []},
    {"n": 2, "name": "偏好生效", "kind": "auto", "note": "机器",
     "gui_cases": PREFS_CASES, "scripts": []},
    {"n": 3, "name": "输出到指定目录", "kind": "auto", "note": "机器",
     "gui_cases": OUTDIR_CASES, "scripts": []},
    {"n": 4, "name": "同名冲突", "kind": "auto",
     "note": "机器测逻辑；**人看弹窗长相**那半段仍需人，不算验过",
     "gui_cases": CONFLICT_CASES, "scripts": []},
    {"n": 5, "name": "原稿安全", "kind": "auto", "note": "机器",
     "gui_cases": [],
     "scripts": [TESTS / "test_writes.py", TESTS / "test_epub.py"]},
    {"n": 6, "name": "Kindle 可用", "kind": "manual",
     "note": "**只能人**：只出 AZW3 → 传进 KPW3 → 能打开、目录能跳、排版正常；这条没验",
     "gui_cases": [], "scripts": []},
    {"n": 7, "name": "打包完整性", "kind": "auto",
     "note": "`dist/huoban/huoban.exe --selftest` + 反向注入（挪走 `_internal/gui/ui.html`）",
     "gui_cases": [], "scripts": [], "packaged": True},
]


def _run(cmd: list[str], timeout: float = 600.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def _today() -> str:
    import datetime  # noqa: PLC0415

    return datetime.date.today().strftime("%Y%m%d")


def gui_fingerprint(root: Path) -> str:
    """相关源码/界面/测试/工具文件的内容指纹（SHA256）；任一字节变化指纹即变。"""
    root = Path(root)
    fixed = [
        root / "tests" / "test_gui.py",
        root / "gui" / "ui.html",
        root / "platform_layer.py",
        root / "tools" / "e2e_ui.py",
        root / "tools" / "e2e_ink.py",
        root / "tools" / "ui_resize_check.js",
        root / "tools" / "dom_session.js",
    ]
    paths = list(fixed)
    for sub in ("gui", "huoban"):
        if (root / sub).is_dir():
            paths.extend(p for p in sorted((root / sub).rglob("*.py")) if "__pycache__" not in p.parts)
    h = hashlib.sha256()
    h.update((sys.executable + "|" + os.environ.get("CHROME", "")).encode("utf-8"))
    for p in sorted(set(paths), key=lambda x: x.as_posix()):
        h.update(str(p.relative_to(root)).encode("utf-8") if p.is_relative_to(root) else str(p).encode("utf-8"))
        h.update(p.read_bytes() if p.is_file() else b"<missing>")
    return h.hexdigest()


def parse_gui_output(stdout: str, exit_ok: bool) -> dict:
    """把 `test_gui.py` 的逐条输出解析成 case -> bool 字典（与原解析规则一致）。"""
    results: dict[str, bool] = {}
    for line in (stdout or "").splitlines():
        m = re.match(r"^(ok|FAIL|ERROR)\s+(case_\w+)", line.strip())
        if m:
            results[m.group(2)] = m.group(1) == "ok"
    results["__exit__"] = exit_ok
    return results


def _cache_worthy(results: dict) -> bool:
    """只有整本绿、无失败且解析到用例的结果才允许写入或读出缓存。"""
    case_vals = [v for k, v in results.items() if k.startswith("case_") and isinstance(v, bool)]
    return bool(results.get("__exit__")) and bool(case_vals) and all(case_vals)


def _write_gui_cache(cache_file: Path, fp: str, results: dict) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {"fingerprint": fp, "created_at": time.time(), "results": results}
    with open(cache_file, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False)


def store_gui_cache(stdout: str, root: Path = ROOT, cache_file: Path | None = None) -> bool:
    """供并行 runner 在 `test_gui.py` 实跑全绿后登记缓存；不合格不写入。"""
    results = parse_gui_output(stdout, True)
    results.pop("__source__", None)
    if not _cache_worthy(results):
        return False
    target = Path(cache_file) if cache_file is not None else Path(root) / "backups" / "gui-test-cache.json"
    try:
        _write_gui_cache(target, gui_fingerprint(root), results)
    except OSError:
        return False
    return True


def _read_gui_cache(cache_file: Path, fp: str, max_age_s: float = 2 * 3600) -> dict | None:
    try:
        if not cache_file.is_file():
            return None
        with open(cache_file, encoding="utf-8") as f:
            entry = json.load(f)
        if entry.get("fingerprint") != fp:
            return None
        if time.time() - float(entry.get("created_at", 0)) > max_age_s:
            return None
        results = entry.get("results")
        if not isinstance(results, dict) or not _cache_worthy(results):
            return None
        out = dict(results)
        out["__source__"] = "cache"
        return out
    except (OSError, ValueError, TypeError):
        return None


def _run_gui_suite(
    use_cache: bool = True,
    runner=None,
    cache_file: Path | None = None,
    root: Path | None = None,
    tests_dir: Path | None = None,
) -> dict:
    """跑 `test_gui.py` 一次；同指纹本机全绿缓存（2 小时内）可复用，失败与指纹变动绝不复用。"""
    root_p = Path(root) if root is not None else ROOT
    tdir = Path(tests_dir) if tests_dir is not None else root_p / "tests"
    cfile = Path(cache_file) if cache_file is not None else root_p / "backups" / "gui-test-cache.json"
    run = runner if runner is not None else _run
    fp = gui_fingerprint(root_p)

    if use_cache:
        cached = _read_gui_cache(cfile, fp)
        if cached is not None:
            return cached

    proc = run([sys.executable, "-B", str(tdir / "test_gui.py")])
    results = parse_gui_output(proc.stdout or "", proc.returncode == 0)
    results["__source__"] = "run"
    if use_cache and _cache_worthy(results):
        try:
            _write_gui_cache(cfile, fp, {k: v for k, v in results.items() if k != "__source__"})
        except OSError:
            pass
    return results


def _run_script(path: Path) -> tuple[bool, str]:
    proc = _run([sys.executable, "-B", str(path)])
    last = ((proc.stdout or "").strip().splitlines() or [""])[-1]
    return proc.returncode == 0, last


def _selftest(exe: Path) -> tuple[bool, str]:
    proc = _run([str(exe), "--selftest"], timeout=300.0)
    ok = proc.returncode == 0
    return ok, f"--selftest 退出码 {proc.returncode}"


def _packaged_reverse_injection() -> tuple[bool, str]:
    """复制包到临时目录，挪走 `_internal/gui/ui.html`，自检必须失败。

    **绝不删除**：不 `rmtree`；用完把临时目录移到 `backups/trash-<日期>/`（或原样留下）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="w145-pkg-rev-"))
    dst = tmp / "huoban"
    shutil.copytree(ROOT / "dist" / "huoban", dst)
    ui = dst / "_internal" / "gui" / "ui.html"
    if ui.is_file():
        shutil.move(str(ui), str(ui.with_suffix(".moved")))
    proc = _run([str(dst / "huoban.exe"), "--selftest"], timeout=300.0)
    ok = proc.returncode != 0  # 反向注入：必须报错，不许假绿
    # 不删除：移到 backups/trash-<日期>/ 留档
    trash = ROOT / "backups" / f"trash-{_today()}" / f"w145-pkg-rev-{tmp.name}"
    try:
        trash.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), str(trash))
    except OSError:
        pass  # 挪不动就原样留下，绝不删
    return ok, f"挪走 _internal/gui/ui.html 后 --selftest 退出码 {proc.returncode}（要非零）；临时目录移 {trash}"


def _check_link(link: dict, gui: dict[str, bool]) -> dict:
    n = link["n"]
    kind = link["kind"]
    out = {"n": n, "name": link["name"], "kind": kind, "note": link["note"],
           "checks": [], "result": MANUAL if kind == "manual" else GREEN}

    if kind == "manual":
        out["result"] = MANUAL
        out["checks"].append({"check": "(人工)", "result": MANUAL, "detail": link["note"]})
        return out

    sub_results: list[bool] = []

    for case in link["gui_cases"]:
        ok = bool(gui.get(case))
        sub_results.append(ok)
        out["checks"].append({"check": f"tests/test_gui.py::{case}", "result": GREEN if ok else RED,
                              "detail": "" if ok else "用例红（或没找到该用例/没跑到）"})
    # test_gui 整体也要绿，防止个别用例名对不上却悄悄过
    if link["gui_cases"] and not gui.get("__exit__"):
        sub_results.append(False)
        out["checks"].append({"check": "tests/test_gui.py（整体）", "result": RED,
                              "detail": "test_gui.py 退出码非零"})

    for script in link["scripts"]:
        ok, last = _run_script(script)
        sub_results.append(ok)
        out["checks"].append({"check": f"python -B {script.relative_to(ROOT)}",
                              "result": GREEN if ok else RED, "detail": last})

    if link.get("packaged"):
        if not (PACKAGED_EXE.is_file() and PACKAGED_UI.is_file()):
            out["result"] = SKIPPED
            out["checks"].append({"check": f"{PACKAGED_EXE.relative_to(ROOT)} --selftest",
                                  "result": SKIPPED,
                                  "detail": "没找到发行包，这条跳过（不是通过）"})
            return out
        ok, detail = _selftest(PACKAGED_EXE)
        sub_results.append(ok)
        out["checks"].append({"check": f"{PACKAGED_EXE.relative_to(ROOT)} --selftest",
                              "result": GREEN if ok else RED, "detail": detail})
        rev_ok, rev_detail = _packaged_reverse_injection()
        sub_results.append(rev_ok)
        out["checks"].append({"check": "反向注入（挪走 _internal/gui/ui.html 自检必须失败）",
                              "result": GREEN if rev_ok else RED, "detail": rev_detail})

    out["result"] = RED if (sub_results and not all(sub_results)) or not sub_results and kind == "auto" else GREEN
    if kind == "auto" and not sub_results:
        out["result"] = RED
    return out


def _check_doc_matches_mapping() -> list[str]:
    """核对 `docs/release-link-checklist.md` 里七条编号仍在（文档是事实来源）。"""
    problems = []
    try:
        text = DOC.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"读不出 {DOC}: {exc}"]
    found = {int(m) for m in re.findall(r"(?m)^\|\s*([1-7])\s", text)}
    want = {link["n"] for link in _LINKS}
    if found != want:
        problems.append(f"文档编号 {sorted(found)} 与映射 {sorted(want)} 不一致（文档是事实来源，改了文档要同步 _LINKS）")
    return problems


def run_checks(use_cache: bool = True) -> dict:
    doc_problems = _check_doc_matches_mapping()
    gui = _run_gui_suite(use_cache=use_cache)
    links = [_check_link(link, gui) for link in _LINKS]
    red = [x for x in links if x["result"] == RED]
    return {
        "ok": not red and not doc_problems,
        "gui_source": gui.get("__source__", "run"),
        "doc_problems": doc_problems,
        "red_links": [x["n"] for x in red],
        "manual_links": [x["n"] for x in links if x["result"] == MANUAL],
        "skipped_links": [x["n"] for x in links if x["result"] == SKIPPED],
        "links": links,
    }


def _print_table(result: dict) -> None:
    print("| 链路 | 自动检查 | 结果 | 说明 |")
    print("|---|---|---|---|")
    for link in result["links"]:
        checks = "<br>".join(c["check"] for c in link["checks"]) or "(无自动检查)"
        print(f"| {link['n']} {link['name']} | {checks} | **{link['result']}** | {link['note']} |")
        for c in link["checks"]:
            mark = c["result"]
            detail = c.get("detail") or ""
            if detail:
                print(f"|   | ↳ {c['check']} | {mark} | {detail} |")
    print()
    src_label = "复用同源码指纹的通过缓存（未重跑）" if result.get("gui_source") == "cache" else "本次实跑"
    print(f"`test_gui.py` 结果来源：{src_label}")
    print(f"总结：红 {result['red_links'] or '无'}；"
          f"人工待人工 {[x['n'] for x in result['links'] if x['result'] == MANUAL]}；"
          f"跳过 {result['skipped_links'] or '无'}；ok={result['ok']}")
    for p in result["doc_problems"]:
        print("文档问题：", p)
    print("人工项不参与退出码，但上面已列出；『跳过』不算通过。")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="发版前七条链路可执行检查（docs/release-link-checklist.md）")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--no-cache", action="store_true", help="强制重跑 test_gui.py，不复用同指纹本机通过缓存")
    ns = ap.parse_args(argv)

    try:
        result = run_checks(use_cache=not ns.no_cache)
    except subprocess.TimeoutExpired as exc:
        print(f"环境或用法错误：检查超时 {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"环境或用法错误：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if ns.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_table(result)

    if result["doc_problems"]:
        return 1
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
