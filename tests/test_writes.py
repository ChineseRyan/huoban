"""统一写盘护栏的回归用例（0.4.2 第一批）。

直跑：python -B tests/test_writes.py
所有样本都在临时目录，绝不碰用户输入。
"""
from __future__ import annotations

import multiprocessing as mp
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from huoban import writes  # noqa: E402
from huoban.writes import WriteConflict, atomic_write, target_lock  # noqa: E402


def _hold_lock(path: str, ready, release) -> None:
    with target_lock(Path(path)):
        ready.set()
        release.wait(10)


def case_atomic_write_refuses_hardlink_input_alias() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "原书.txt"
        src.write_text("原书字节，绝不能动。", encoding="utf-8")
        out = root / "out.epub"
        os.link(src, out)
        try:
            atomic_write(out, b"NEW", inputs=(src,))
        except WriteConflict:
            pass
        else:
            raise AssertionError("硬链接输入别名没有被拒绝")
        assert src.read_text(encoding="utf-8") == "原书字节，绝不能动。"


def case_atomic_write_refuses_symlink_target() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        real = root / "real.bin"
        real.write_bytes(b"OLD")
        link = root / "link.bin"
        os.symlink(real, link)
        try:
            atomic_write(link, b"NEW")
        except WriteConflict:
            pass
        else:
            raise AssertionError("符号链接目标没有被拒绝")
        assert real.read_bytes() == b"OLD"


def case_atomic_write_failure_keeps_old_and_cleans_temp() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        target = root / "out.epub"
        target.write_bytes(b"OLD")
        original = writes.os.replace
        def fail(*_args, **_kwargs):
            raise OSError("audit commit failure")
        writes.os.replace = fail
        try:
            try:
                atomic_write(target, b"NEW")
            except OSError:
                pass
            else:
                raise AssertionError("提交失败没有抛错")
        finally:
            writes.os.replace = original
        assert target.read_bytes() == b"OLD"
        assert not [p for p in root.iterdir() if p.name != target.name], list(root.iterdir())


def case_target_lock_rejects_cross_process_second_owner() -> None:
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / "same.epub"
        ctx = mp.get_context("spawn")
        ready, release = ctx.Event(), ctx.Event()
        child = ctx.Process(target=_hold_lock, args=(str(target), ready, release))
        child.start()
        try:
            assert ready.wait(10), "子进程没有拿到锁"
            try:
                with target_lock(target, blocking=False):
                    raise AssertionError("第二个进程拿到了同一目标锁")
            except WriteConflict:
                pass
        finally:
            release.set()
            child.join(10)
        assert child.exitcode == 0, child.exitcode


def case_target_lock_release_is_idempotent() -> None:
    """后台收摊与调用方同时释放时，第二次 release 必须是无操作。"""
    with tempfile.TemporaryDirectory() as td:
        lease = writes.TargetLock((Path(td) / "same.epub",))
        lease.acquire()
        lease.release()
        lease.release()


def case_target_lock_can_be_released_by_worker_thread() -> None:
    """GUI 主线程拿锁、后台线程收摊释放，不能要求同一个线程释放 RLock。"""
    import threading
    with tempfile.TemporaryDirectory() as td:
        lease = writes.TargetLock((Path(td) / "same.epub",))
        lease.acquire()
        errors = []
        def release():
            try:
                lease.release()
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=release)
        worker.start(); worker.join(5)
        assert not errors, errors


def main() -> int:
    cases = [
        case_atomic_write_refuses_hardlink_input_alias,
        case_atomic_write_refuses_symlink_target,
        case_atomic_write_failure_keeps_old_and_cleans_temp,
        case_target_lock_rejects_cross_process_second_owner,
        case_target_lock_release_is_idempotent,
        case_target_lock_can_be_released_by_worker_thread,
    ]
    failed = 0
    for case in cases:
        try:
            case()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:
            failed += 1
            print(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
