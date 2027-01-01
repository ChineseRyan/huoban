#!/usr/bin/env python3
r"""分组并行跑 `tests/test_*.py`（脚本之间并行，每个脚本内部照旧逐个直跑）。

调度与隔离：
- `test_gui.py` 等 `--solo` 指定的重界面脚本走独立车道（默认只放它一个，内部照旧串行）；
- 其余脚本放进 `--jobs` 个 worker 的并行池（默认 2 个，与 solo 车道同时开跑）；
- 每个脚本各拿一套独立的 OS 级沙箱目录（`TEMP`/`TMP` 与 `LOCALAPPDATA` 指到本脚本专属目录），
  **不预设任何 `HUOBAN_*` 应用级覆盖变量**——默认路径与覆盖优先级测试按原生逻辑走，
  只是默认根目录各自落在不同沙箱里，不会互抢 `prefs.json` 或临时文件；`CHROME` 原样透传；
- 每个脚本完整输出写到 `<log_dir>/<脚本名>.log`；全部跑完打印汇总与真实墙钟耗时，
  任一脚本退出码非零则整体退出码 1（环境错误 2）。
- `test_gui.py` 实跑全绿时顺带写入 `check_release_links.py` 的同指纹缓存，供随后 `cut_tag` 复用。

逐个直跑示例：`python -B tools/run_tests_parallel.py --jobs 2`
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"


def build_worker_env(base_env: dict[str, str], work_dir: Path) -> dict[str, str]:
    """返回本脚本专属的隔离环境副本：只改 OS 级目录变量，不预设 HUOBAN_* 覆盖开关。"""
    work_dir = Path(work_dir)
    tmp_dir = work_dir / "tmp"
    local_app = work_dir / "localappdata"
    for d in (work_dir, tmp_dir, local_app):
        d.mkdir(parents=True, exist_ok=True)
    env = dict(base_env)
    env.update({
        "TEMP": str(tmp_dir),
        "TMP": str(tmp_dir),
        "TMPDIR": str(tmp_dir),
        "LOCALAPPDATA": str(local_app),
    })
    return env


def _store_gui_cache(script_name: str, rc: int, stdout_text: str, root: Path, cache_file: Path | None) -> None:
    if script_name != "test_gui.py" or rc != 0:
        return
    try:
        if str(TOOLS) not in sys.path:
            sys.path.insert(0, str(TOOLS))
        import check_release_links  # noqa: PLC0415 - 同目录工具按需导入

        if cache_file is None:
            check_release_links.store_gui_cache(stdout_text, Path(root))
        else:
            check_release_links.store_gui_cache(stdout_text, Path(root), Path(cache_file))
    except Exception:  # noqa: BLE001 - 缓存只是加速，写失败不改变测试结论
        return


def run_one_script(
    script: Path,
    log_dir: Path,
    root: Path,
    timeout: float = 900.0,
    gui_cache_file: Path | None = None,
) -> dict:
    """在隔离环境里跑一个测试脚本，完整输出落盘。"""
    script = Path(script)
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    work_dir = log_dir / f"work-{script.stem}"
    env = build_worker_env(dict(os.environ), work_dir)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, "-B", str(script)],
            cwd=str(root), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = f"TIMEOUT after {timeout}s\n{exc.stdout or ''}\n{exc.stderr or ''}"
        rc = -1

    seconds = time.monotonic() - t0
    log_file = log_dir / f"{script.stem}.log"
    with open(log_file, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)
    lines = [ln.strip() for ln in out.splitlines() if "passed" in ln]
    summary = lines[-1] if lines else out.strip().splitlines()[-1][:120] if out.strip() else "(无输出)"
    _store_gui_cache(script.name, rc, out, Path(root), gui_cache_file)
    return {
        "name": script.name,
        "rc": rc,
        "ok": rc == 0,
        "seconds": round(seconds, 2),
        "summary": summary,
        "log": str(log_file),
    }


def run_suite(
    tests_dir: Path,
    log_dir: Path,
    root: Path,
    jobs: int = 2,
    solo_names: tuple[str, ...] = ("test_gui.py",),
    timeout: float = 900.0,
    gui_cache_file: Path | None = None,
) -> dict:
    """solo 车道与并行池同时起跑，全部结束后汇总。"""
    t_all = time.monotonic()
    scripts = sorted(Path(tests_dir).glob("test_*.py"), key=lambda p: p.name)
    if not scripts:
        raise ValueError(f"没有找到测试脚本：{tests_dir}")
    solo = [p for p in scripts if p.name in solo_names]
    pool = [p for p in scripts if p.name not in solo_names]

    def job(p: Path):
        return run_one_script(p, Path(log_dir), Path(root), timeout, gui_cache_file)

    with ThreadPoolExecutor(max_workers=1) as solo_ex, ThreadPoolExecutor(max_workers=max(1, jobs)) as pool_ex:
        futs = [solo_ex.submit(job, p) for p in solo] + [pool_ex.submit(job, p) for p in pool]
        results = sorted((f.result() for f in futs), key=lambda r: r["name"])

    wall = time.monotonic() - t_all
    passed = sum(1 for r in results if r["ok"])
    return {
        "ok": passed == len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "total": len(results),
        "wall_seconds": round(wall, 2),
        "jobs": jobs,
        "solo_names": list(solo_names),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="分组并行直跑 tests/test_*.py（脚本内照旧串行、环境沙箱隔离）")
    ap.add_argument("--tests-dir", type=Path, default=ROOT / "tests")
    ap.add_argument("--log-dir", type=Path, default=ROOT / "backups" / "parallel-tests")
    ap.add_argument("--root", type=Path, default=ROOT, help="子进程工作目录（默认项目根）")
    ap.add_argument("--jobs", type=int, default=2, help="非 solo 并行池 worker 数（默认 2，另加 solo 车道）")
    ap.add_argument("--solo", default="test_gui.py", help="单独车道的脚本名，逗号分隔（默认 test_gui.py）")
    ap.add_argument("--timeout", type=float, default=900.0, help="单脚本超时秒数（默认 900）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 汇总")
    args = ap.parse_args(argv)

    solo_names = tuple(s.strip() for s in args.solo.split(",") if s.strip())
    try:
        res = run_suite(args.tests_dir, args.log_dir, args.root, args.jobs, solo_names, args.timeout)
    except (OSError, ValueError) as exc:
        print(f"环境或用法错误：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for r in sorted(res["results"], key=lambda x: -x["seconds"]):
            tag = "PASS" if r["ok"] else f"FAIL(rc={r['rc']})"
            print(f"{tag:12s} {r['name']:30s} {r['seconds']:7.1f}s  {r['summary']}")
        print(f"\n{res['passed']}/{res['total']} 脚本通过（失败 {res['failed']}），墙钟耗时 {res['wall_seconds']:.1f}s；"
              f"日志目录 {args.log_dir}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
