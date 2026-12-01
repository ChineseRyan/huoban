"""中间态落点 `gui/workdir.py` 的用例。

钉 todo/0.4.0.md「实现落点」第 3 条与第 5 条的实现约束：

- work 区 = `%LOCALAPPDATA%\\huoban\\work\\<书标识>\\`，`HUOBAN_WORK_ROOT` 可整根换掉（测试隔离）；
- 书标识 = `sha1(源文件绝对路径 casefold)[:16]`，**只由路径决定**（改书名/改封面不变）；
- 归属判断靠 work 里的 `claim.json`（记 source + outdir），不靠目录名反推。

所有用例都把 `HUOBAN_WORK_ROOT` 指到临时目录，**绝不碰真实的 %LOCALAPPDATA%**。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gui import workdir as W  # noqa: E402
from huoban.writes import WriteConflict  # noqa: E402


def _tmp() -> Path:
    return Path(tempfile.mkdtemp(prefix="t2e-work-"))


class _Env:
    """临时把 HUOBAN_WORK_ROOT 指到某处，退出时还原。"""

    def __init__(self, value: str | None):
        self.value = value
        self.old = None

    def __enter__(self):
        self.old = os.environ.get("HUOBAN_WORK_ROOT")
        if self.value is None:
            os.environ.pop("HUOBAN_WORK_ROOT", None)
        else:
            os.environ["HUOBAN_WORK_ROOT"] = self.value
        return self

    def __exit__(self, *exc):
        if self.old is None:
            os.environ.pop("HUOBAN_WORK_ROOT", None)
        else:
            os.environ["HUOBAN_WORK_ROOT"] = self.old


# ---------------------------------------------------------------------------
# 书标识
# ---------------------------------------------------------------------------


def case_book_key_is_16_hex_chars():
    src = _tmp() / "西游记.txt"
    src.write_text("书", encoding="utf-8")
    key = W.book_key(src)
    assert len(key) == 16, key
    assert all(c in "0123456789abcdef" for c in key), key


def case_book_key_is_deterministic():
    src = _tmp() / "书.txt"
    src.write_text("x", encoding="utf-8")
    assert W.book_key(src) == W.book_key(src)


def case_book_key_ignores_case_of_the_path():
    """Windows 路径大小写不敏感：同一个文件必须算出同一个标识。"""
    root = _tmp()
    src = root / "书.txt"
    src.write_text("x", encoding="utf-8")
    a = W.book_key(src)
    b = W.book_key(str(src).upper())
    c = W.book_key(str(src).lower())
    assert a == b == c, (a, b, c)


def case_book_key_depends_only_on_the_path_not_the_content_or_title():
    """改书名/改封面/改内容都不该换 work 目录 —— 只有换路径才算换书。"""
    root = _tmp()
    src = root / "原名.txt"
    src.write_text("第一版内容", encoding="utf-8")
    k1 = W.book_key(src)
    src.write_text("第二版内容", encoding="utf-8")      # 内容变了
    assert W.book_key(src) == k1, "内容变了不该换 work 目录"
    # 路径没动 → 标识不动（书名是运行时猜的，不参与）
    assert W.book_key(src) == k1


def case_book_key_differs_for_different_paths():
    root = _tmp()
    a = root / "甲.txt"
    b = root / "乙.txt"
    a.write_text("x", encoding="utf-8")
    b.write_text("x", encoding="utf-8")
    assert W.book_key(a) != W.book_key(b)


# ---------------------------------------------------------------------------
# 落点
# ---------------------------------------------------------------------------


def case_work_root_honours_the_env_override():
    target = _tmp() / "自定义work"
    with _Env(str(target)):
        assert W.work_root() == target, W.work_root()


def case_work_root_defaults_under_localappdata():
    old = os.environ.get("LOCALAPPDATA")
    try:
        os.environ.pop("HUOBAN_WORK_ROOT", None)
        os.environ["LOCALAPPDATA"] = r"C:\Users\某人\AppData\Local"
        assert W.work_root() == Path(r"C:\Users\某人\AppData\Local") / "huoban" / "work"
        assert ROOT not in W.work_root().parents, "work 区落进程序目录了"
    finally:
        if old is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old


def case_work_dir_is_root_plus_key():
    root = _tmp()
    with _Env(str(root)):
        src = root / "书.txt"
        src.write_text("x", encoding="utf-8")
        assert W.work_dir(src) == root / W.book_key(src), W.work_dir(src)


def case_ensure_creates_the_dir():
    root = _tmp()
    with _Env(str(root)):
        src = root / "书.txt"
        src.write_text("x", encoding="utf-8")
        d = W.ensure(src)
        assert d.is_dir(), d


# ---------------------------------------------------------------------------
# 归属判断
# ---------------------------------------------------------------------------


def case_claim_roundtrips():
    root = _tmp()
    with _Env(str(root / "work")):
        src = root / "书.txt"
        src.write_text("x", encoding="utf-8")
        out = root / "书_gui"
        assert W.write_claim(src, out) is True
        data = W.read_claim(src)
        assert data.get("source"), data
        assert data.get("outdir"), data


def case_owner_of_finds_the_claiming_book():
    root = _tmp()
    with _Env(str(root / "work")):
        src = root / "书.txt"
        src.write_text("x", encoding="utf-8")
        out = root / "书_gui"
        W.write_claim(src, out)
        got = W.owner_of(out)
        assert got, "认领的目录必须能查回源文件"
        assert got == W._norm(src), (got, W._norm(src))


def case_owner_of_returns_empty_for_unknown_dir():
    root = _tmp()
    with _Env(str(root / "work")):
        assert W.owner_of(root / "谁也不知道_gui") == ""


def case_owner_of_ignores_broken_claim_files():
    root = _tmp()
    with _Env(str(root / "work")):
        d = root / "work" / "坏掉的"
        d.mkdir(parents=True, exist_ok=True)
        (d / "claim.json").write_text("{ 这不是 JSON", encoding="utf-8")
        assert W.owner_of(root / "随便_gui") == ""      # 不许抛


def case_two_books_get_different_work_dirs_and_claims():
    root = _tmp()
    with _Env(str(root / "work")):
        a = root / "甲.txt"
        b = root / "乙.txt"
        a.write_text("x", encoding="utf-8")
        b.write_text("y", encoding="utf-8")
        W.write_claim(a, root / "同名_gui")
        W.write_claim(b, root / "同名 (2)_gui")
        assert W.work_dir(a) != W.work_dir(b)
        assert W.owner_of(root / "同名_gui") == W._norm(a)
        assert W.owner_of(root / "同名 (2)_gui") == W._norm(b)


# ---------------------------------------------------------------------------


def case_ensure_rejects_junction_work_root() -> None:
    """A15：work 根是 junction 时不许跟随写到外部。"""
    root = _tmp()
    real = root / "real"
    real.mkdir()
    link = root / "link"
    cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)],
                        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    src = root / "书.txt"
    src.write_text("样本", encoding="utf-8")
    with _Env(str(link)):
        try:
            W.ensure(src)
        except (OSError, WriteConflict):
            pass
        else:
            raise AssertionError("work junction 没有被拒绝")
    assert not (real / W.book_key(src)).exists(), "写入穿过 junction 到了外部"


def case_ensure_rejects_junction_without_the_python312_helper() -> None:
    """3.10 没有 `Path.is_junction()`：junction 照样必须被拒（A15 的版本回归）。

    为什么必须有这条：`Path.is_junction()` 是 Python 3.12 才加的方法，而
    `pyproject.toml` 声明 `requires-python = ">=3.10"`、CI 也跑 3.10。
    旧实现写的是 `getattr(path, "is_junction", None)` —— 在 3.10 上拿到
    None，junction 被当成普通目录直接放行，这条护栏在最低版本上等于没有
    （CI 上就是这么红的）。

    两种解释器各走一条路，别看混：
      · **3.12 上（`had=True`）**：环境里有这个方法，先 `del Path.is_junction`
        把属性摘掉，**模拟** 3.10 的现场，跑完在 `finally` 里还原；
      · **真 3.10 上（`had=False`）**：本来就没有这个属性，什么都不用删，
        直接跑真实环境 —— 所以这里不能用 `Path.is_junction` 直接取值，
        那行在 3.10 上本身就是 `AttributeError`，专门防 3.10 的用例反而会崩。
    """
    root = _tmp()
    real = root / "real"
    real.mkdir()
    link = root / "link"
    cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)],
                        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    src = root / "书.txt"
    src.write_text("样本", encoding="utf-8")

    had = hasattr(Path, "is_junction")          # 3.12：True；3.10：False
    saved = getattr(Path, "is_junction", None)
    if had:
        del Path.is_junction                    # 只在 3.12 上需要「模拟 3.10」
    try:
        with _Env(str(link)):
            try:
                W.ensure(src)
            except (OSError, WriteConflict):
                pass
            else:
                raise AssertionError(
                    "没有 Path.is_junction 时 junction 没有被拒绝"
                )
        assert not (real / W.book_key(src)).exists(), "写入穿过 junction 到了外部"
    finally:
        if had:
            Path.is_junction = saved            # 3.12 上还原；3.10 上本来就无此属性


def case_write_claim_refuses_symlink_and_keeps_external() -> None:
    """A15：claim.json 符号链接不得把 JSON 写到外部文件。"""
    root = _tmp()
    src = root / "书.txt"
    src.write_text("样本", encoding="utf-8")
    external = root / "external.json"
    external.write_text("BEFORE", encoding="utf-8")
    with _Env(str(root / "work")):
        d = W.ensure(src)
        os.symlink(external, d / "claim.json")
        try:
            W.write_claim(src, root / "out")
        except (OSError, WriteConflict):
            pass
        else:
            raise AssertionError("claim 符号链接没有被拒绝")
    assert external.read_text(encoding="utf-8") == "BEFORE", "外部文件被 claim JSON 覆盖"


_CASES = [
    case_book_key_is_16_hex_chars,
    case_book_key_is_deterministic,
    case_book_key_ignores_case_of_the_path,
    case_book_key_depends_only_on_the_path_not_the_content_or_title,
    case_book_key_differs_for_different_paths,
    case_work_root_honours_the_env_override,
    case_work_root_defaults_under_localappdata,
    case_work_dir_is_root_plus_key,
    case_ensure_creates_the_dir,
    case_claim_roundtrips,
    case_owner_of_finds_the_claiming_book,
    case_owner_of_returns_empty_for_unknown_dir,
    case_owner_of_ignores_broken_claim_files,
    case_two_books_get_different_work_dirs_and_claims,
    case_ensure_rejects_junction_work_root,
    # 0.4.5 CI：3.10 没有 Path.is_junction()，junction 也必须照样被拒
    case_ensure_rejects_junction_without_the_python312_helper,
    case_write_claim_refuses_symlink_and_keeps_external,
]


def main() -> int:
    failed = 0
    for case in _CASES:
        try:
            case()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
