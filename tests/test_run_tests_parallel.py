#!/usr/bin/env python3
"""并行测试 runner 与 test_gui 缓存复用行为测试。

逐个直跑：python -B tests/test_run_tests_parallel.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str, rel: str):
    path = ROOT / rel
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RTP = _load_script("run_tests_parallel_under_test", "tools/run_tests_parallel.py")
CRL = _load_script("check_release_links_under_test", "tools/check_release_links.py")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _require_rtp():
    assert RTP is not None, "tools/run_tests_parallel.py 尚未实现"
    return RTP


def case_worker_env_isolates_dirs_and_keeps_chrome() -> None:
    mod = _require_rtp()
    base = {"CHROME": "D:/chrome/chrome.exe", "KEEP_ME": "1"}
    with tempfile.TemporaryDirectory() as tmp:
        wa = Path(tmp) / "wA"
        wb = Path(tmp) / "wB"
        ea = mod.build_worker_env(base, wa)
        eb = mod.build_worker_env(base, wb)
        assert base == {"CHROME": "D:/chrome/chrome.exe", "KEEP_ME": "1"}, "不能改原环境字典"
        for key in ("TEMP", "TMP", "LOCALAPPDATA"):
            assert ea[key] != eb[key], f"两个 worker 的 {key} 撞车了"
            assert ea[key] and eb[key]
        for huoban_key in ("HUOBAN_PREFS_PATH", "HUOBAN_WORK_ROOT", "HUOBAN_FONT_PLUGIN_DIR"):
            assert huoban_key not in ea and huoban_key not in eb, (
                f"不应强设 {huoban_key}：会截胡测试对默认路径/环境优先级的验证"
            )
        assert ea["CHROME"] == "D:/chrome/chrome.exe" and ea["KEEP_ME"] == "1"
        assert Path(ea["TEMP"]).is_dir(), "worker TEMP 目录应已建好"


def case_parallel_lanes_truly_overlap_and_isolate() -> None:
    """solo 车道与并行池同时跑：用起止时间区间重叠证明真并发，不靠脆弱墙钟阈值。"""
    mod = _require_rtp()
    script_tpl = (
        "import json, os, time\n"
        "from pathlib import Path\n"
        "start = time.time()\n"
        "time.sleep(0.8)\n"
        "end = time.time()\n"
        "out = Path(os.environ['LOCALAPPDATA']).parent / 'recs' / __REC__\n"
        "out.parent.mkdir(parents=True, exist_ok=True)\n"
        "with open(out, 'w', encoding='utf-8') as f:\n"
        "    json.dump({'start': start, 'end': end, 'temp': os.environ['TEMP']}, f)\n"
        "print('1/1 passed')\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        tests_dir = base / "tests"
        log_dir = base / "logs"
        scripts = {"test_gui.py": "gui-rec.json", "test_b.py": "b-rec.json", "test_c.py": "c-rec.json"}
        for sname, rec_name in scripts.items():
            body = script_tpl.replace("__REC__", repr(rec_name))
            _write(tests_dir / sname, body)
        res = mod.run_suite(tests_dir, log_dir, base, jobs=2, solo_names=("test_gui.py",), timeout=30)
        assert res["ok"] is True, f"假测试应全绿：{res}"

        recs = []
        for rec_name in scripts.values():
            matches = list(log_dir.glob(f"*/recs/{rec_name}"))
            assert len(matches) == 1, f"找不到隔离沙箱里的 {rec_name}：{matches}"
            with open(matches[0], encoding="utf-8") as f:
                recs.append(json.load(f))
        # 若完全串行，三个区间互不重叠；真并发下至少一个与其它区间重叠
        overlaps = sum(
            1 for i in range(len(recs)) for j in range(i + 1, len(recs))
            if max(recs[i]["start"], recs[j]["start"]) < min(recs[i]["end"], recs[j]["end"])
        )
        assert overlaps >= 2, f"未观察到并发重叠区间：{recs}"
        assert len({r["temp"] for r in recs}) == 3, "各脚本 TEMP 未隔离"


def case_parallel_runner_fails_when_any_script_fails() -> None:
    mod = _require_rtp()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        tests_dir = base / "tests"
        _write(tests_dir / "test_ok.py", "print('2/2 passed')\n")
        _write(tests_dir / "test_bad.py", "print('1/2 passed')\nraise SystemExit(1)\n")
        log_dir = base / "logs"
        res = mod.run_suite(tests_dir, log_dir, base, jobs=2, solo_names=(), timeout=30)
        assert res["ok"] is False and res["failed"] == 1, res
        bad = [r for r in res["results"] if r["name"] == "test_bad.py"][0]
        ok = [r for r in res["results"] if r["name"] == "test_ok.py"][0]
        assert bad["rc"] == 1 and bad["summary"] == "1/2 passed"
        assert ok["rc"] == 0 and ok["summary"] == "2/2 passed"
        with contextlib.redirect_stdout(io.StringIO()):
            rc_main = mod.main(["--tests-dir", str(tests_dir), "--log-dir", str(log_dir), "--jobs", "1"])
        assert rc_main == 1


def _make_gui_repo(root: Path) -> None:
    _write(root / "gui" / "ui.html", "<html>v1</html>\n")
    _write(root / "tests" / "test_gui.py", "# gui test\n")


def case_gui_cache_reuse_and_fingerprint_invalidation() -> None:
    """首次全绿实跑写缓存；同指纹第二次直接复用不起子进程；改 ui.html 或 --no-cache 重跑；失败不写缓存。"""
    assert CRL is not None
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _make_gui_repo(root)
        cache_file = root / "cache.json"
        calls = []

        def fake_runner(cmd, timeout=600.0):
            calls.append(cmd)
            return SimpleNamespace(returncode=0, stdout="ok   case_a\nok   case_b\n\n2/2 passed, 0 skipped\n", stderr="")

        r1 = CRL._run_gui_suite(use_cache=True, runner=fake_runner, cache_file=cache_file, root=root, tests_dir=root / "tests")
        assert r1["__source__"] == "run" and r1["case_a"] is True and len(calls) == 1

        r2 = CRL._run_gui_suite(use_cache=True, runner=fake_runner, cache_file=cache_file, root=root, tests_dir=root / "tests")
        assert r2["__source__"] == "cache" and r2["case_a"] is True and len(calls) == 1, "同指纹应命中缓存且不重跑"

        # 不传 --no-cache 的强制刷新也不重跑？不：use_cache=False 必须强制实跑
        r3 = CRL._run_gui_suite(use_cache=False, runner=fake_runner, cache_file=cache_file, root=root, tests_dir=root / "tests")
        assert r3["__source__"] == "run" and len(calls) == 2, "use_cache=False 必须强制实跑"

        # 改相关文件使指纹变化 -> 缓存失效重跑
        _write(root / "gui" / "ui.html", "<html>v2</html>\n")
        r4 = CRL._run_gui_suite(use_cache=True, runner=fake_runner, cache_file=cache_file, root=root, tests_dir=root / "tests")
        assert r4["__source__"] == "run" and len(calls) == 3, f"ui.html 改动后必须重跑：{calls}"

        # 失败结果不写缓存：先改指纹，runner 返回失败，下一次同指纹仍应实跑
        _write(root / "gui" / "ui.html", "<html>v3</html>\n")

        def fail_runner(cmd, timeout=600.0):
            calls.append(cmd)
            return SimpleNamespace(returncode=1, stdout="FAIL case_a\n\n1/2 passed, 0 skipped\n", stderr="")

        f1 = CRL._run_gui_suite(use_cache=True, runner=fail_runner, cache_file=cache_file, root=root, tests_dir=root / "tests")
        assert f1["__exit__"] is False
        before = len(calls)
        f2 = CRL._run_gui_suite(use_cache=True, runner=fail_runner, cache_file=cache_file, root=root, tests_dir=root / "tests")
        assert f2["__exit__"] is False and len(calls) == before + 1, "失败结果绝不能被缓存复用"


_CASES = [
    case_worker_env_isolates_dirs_and_keeps_chrome,
    case_parallel_lanes_truly_overlap_and_isolate,
    case_parallel_runner_fails_when_any_script_fails,
    case_gui_cache_reuse_and_fingerprint_invalidation,
]


def main() -> int:
    failed = 0
    for case in _CASES:
        try:
            case()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
