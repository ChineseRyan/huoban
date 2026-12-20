"""统一写盘护栏：输入别名、链接、随机临时名、原子提交与目标锁。

这一层只做数据与文件系统操作，不 print。所有实际写盘出口都应调用这里：
先拒绝跟随链接，再把目标与全部输入做 ``samefile`` 比较，最后同目录随机临时名
写完、提交前重验、``os.replace`` 原子替换。GUI 的“旧文件进回收站”语义可在
``atomic_write`` 的 ``before_commit`` 回调里完成，回调失败时旧件仍在。
"""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import threading
import time
import uuid
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path

import platform_layer

__all__ = [
    "TargetLock",
    "WriteConflict",
    "atomic_write",
    "atomic_write_text",
    "conflicts",
    "ensure_safe_directory",
    "ensure_safe_target",
    "file_lock",
    "part_path",
    "same_file",
    "target_lock",
]


class WriteConflict(ValueError):
    """输出目标是输入别名、跟随链接，或正被另一个任务占用。"""


def same_file(a: Path, b: Path) -> bool:
    """认硬链接与大小写别名；路径不可达时退回规范化字符串比较。"""
    a, b = Path(a), Path(b)
    try:
        if a.exists() and b.exists():
            return a.samefile(b)
    except OSError:
        pass
    try:
        return a.resolve() == b.resolve()
    except (OSError, RuntimeError, ValueError):
        return False


def conflicts(targets: Iterable[Path], *inputs: Path) -> list[Path]:
    hits: list[Path] = []
    for target in targets:
        if any(same_file(target, source) for source in inputs):
            hits.append(Path(target))
    return hits


# Windows 的文件属性位与重解析点 tag。数值取自 Win32 头文件，本机实测：
# junction 属性 0x410 / tag 0xA0000003，文件符号链接 0x420 / tag 0xA000000C。
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
_IO_REPARSE_TAG_SYMLINK = 0xA000000C


def _is_link(path: Path) -> bool:
    """符号链接与 junction（目录联接）都算链接，一律不跟随。

    **为什么不再用 `Path.is_junction()`**：它是 Python 3.12 才加的方法，
    而本项目 `requires-python = ">=3.10"`、CI 也跑 3.10。旧实现写的是
    `getattr(path, "is_junction", None)` —— 3.10 上拿到 None，junction
    被当成普通目录直接放行，这条护栏在最低版本上等于没有。

    改用 3.10 就有的 `os.stat_result` 字段：
      · `st_file_attributes`（3.5+）里的 `FILE_ATTRIBUTE_REPARSE_POINT`
        表示这是个重解析点；
      · `st_reparse_tag`（3.8+）用 `IO_REPARSE_TAG_MOUNT_POINT` /
        `IO_REPARSE_TAG_SYMLINK` 区分 junction 与符号链接。
    只看 `is_symlink()` 不够：`os.path.islink` 对目录 junction 返回 False
    （Python 3.8 的 what's new 里写明了「S_IFLNK 只给符号链接」）。

    非 Windows 没有这两个字段，退回 `is_symlink()`（POSIX 只有符号链接）。
    其它重解析点（云盘占位符等）不当作链接 —— 这与 `Path.is_junction()`
    的语义一致，免得正常目录被误拒。
    """
    try:
        if path.is_symlink():
            return True
    except OSError:
        return False
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0) or 0
    if not attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    tag = getattr(st, "st_reparse_tag", 0) or 0
    return tag in (_IO_REPARSE_TAG_MOUNT_POINT, _IO_REPARSE_TAG_SYMLINK)


def _reject_links(path: Path) -> None:
    for candidate in (path, *path.parents):
        if _is_link(candidate):
            raise WriteConflict(f"拒绝跟随链接写入：{candidate}")


def ensure_safe_directory(path: Path) -> Path:
    """建目录，但根路径与目标本身都不许是符号链接/junction。"""
    path = Path(path)
    _reject_links(path)
    path.mkdir(parents=True, exist_ok=True)
    _reject_links(path)
    return path


def ensure_safe_target(target: Path, inputs: Iterable[Path] = ()) -> Path:
    """提交前重验：不跟随链接，也不是任何输入文件的别名。"""
    target = Path(target)
    _reject_links(target)
    hit = conflicts((target,), *tuple(inputs))
    if hit:
        raise WriteConflict(f"输出路径与输入文件相同，拒绝写入：{target}")
    return target


def part_path(target: Path) -> Path:
    """同目录不可预测临时名；不占用、不覆盖任何已有路径。"""
    target = Path(target)
    _reject_links(target)
    return target.with_name(f".{target.stem}.part-{uuid.uuid4().hex}{target.suffix}")


def atomic_write(
    target: Path,
    data: bytes,
    *,
    inputs: Iterable[Path] = (),
    before_commit=None,
) -> Path:
    """随机临时名写完、提交前重验，再原子替换正式目标。

    ``before_commit(target)`` 供 GUI 在旧件仍存活时执行“送回收站”等授权动作；
    回调抛错则临时件撤走、正式目标保持原样。临时件只删本次自己创建的文件。
    """
    target = Path(target)
    protected = tuple(Path(p) for p in inputs)
    ensure_safe_directory(target.parent)
    ensure_safe_target(target, protected)
    fd, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        ensure_safe_target(target, protected)
        if before_commit is not None:
            before_commit(target)
        ensure_safe_target(target, protected)
        os.replace(temp, target)
        return target
    except BaseException:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_text(target: Path, text: str, **kwargs) -> Path:
    return atomic_write(target, text.encode("utf-8"), **kwargs)


# ---- 跨进程文件锁 ----

_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(key: str) -> threading.Lock:
    # GUI 在主线程拿目标锁、后台 worker 在 finally 释放；Lock 允许跨线程释放，
    # RLock 不行（会报 cannot release un-acquired lock）。
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(key, threading.Lock())


def _open_lock_file(path: Path):
    path = Path(path)
    _reject_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _reject_links(path)
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise WriteConflict(f"锁路径不是普通文件：{path}")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _lock_fd(fd: int, *, blocking: bool) -> None:
    if os.name == "nt":
        import msvcrt
        deadline = time.monotonic() + 30
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if not blocking or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))


def _unlock_fd(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        try:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


class _FileLock:
    def __init__(self, path: Path, *, blocking: bool = True) -> None:
        self.path = Path(path)
        self.blocking = blocking
        self.key = os.path.normcase(str(self.path.absolute()))
        self.thread = _thread_lock(self.key)
        self.fd: int | None = None
        self.held = False

    def acquire(self) -> None:
        if not self.thread.acquire(blocking=self.blocking):
            raise WriteConflict(f"这个目标正在被另一个任务处理：{self.path}")
        try:
            self.fd = _open_lock_file(self.path)
            try:
                _lock_fd(self.fd, blocking=self.blocking)
                self.held = True
            except OSError as exc:
                raise WriteConflict(f"这个目标正在被另一个任务处理：{self.path}") from exc
        except BaseException:
            self.thread.release()
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            raise

    def release(self) -> None:
        if not self.held:
            return
        self.held = False
        try:
            if self.fd is not None:
                try:
                    _unlock_fd(self.fd)
                finally:
                    os.close(self.fd)
                    self.fd = None
        finally:
            self.thread.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()


@contextmanager
def file_lock(path: Path, *, blocking: bool = True):
    """对一个具体文件做跨进程互斥；偏好读改写用同名 sidecar 锁。"""
    path = Path(path)
    lock = _FileLock(path.with_name(path.name + ".lock"), blocking=blocking)
    lock.acquire()
    try:
        yield path
    finally:
        lock.release()


def _target_lock_root() -> Path:
    override = os.environ.get("HUOBAN_LOCK_ROOT")
    if override:
        return Path(override)
    work = os.environ.get("HUOBAN_WORK_ROOT")
    if work:
        return Path(work) / ".locks"
    local = platform_layer.local_app_data()
    if local is not None:
        return local / "huoban" / "locks"
    return Path.home() / ".huoban" / "locks"


class TargetLock:
    """一组输出目标的跨进程锁；可按路径排序获取，避免并发构建死锁。"""

    def __init__(self, targets, *, blocking: bool = True) -> None:
        keys = sorted({os.path.normcase(str(Path(p).absolute())) for p in targets})
        self.locks = []
        for value in keys:
            digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
            self.locks.append(_FileLock(_target_lock_root() / f"{digest}.lock", blocking=blocking))
        self.acquired = []

    def acquire(self) -> None:
        try:
            for lock in self.locks:
                lock.acquire()
                self.acquired.append(lock)
        except BaseException:
            self.release()
            raise

    def release(self) -> None:
        while self.acquired:
            self.acquired.pop().release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()


@contextmanager
def target_lock(target: Path, *, blocking: bool = True):
    """同一输出目标的跨 Session/进程锁；默认非重入。"""
    with TargetLock((target,), blocking=blocking):
        yield Path(target)
