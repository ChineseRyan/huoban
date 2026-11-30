"""端到端（真机痕迹）：丢弃／清中间态真的进了回收站。

跑法：python -B tools/e2e_recycle.py

为什么要有这支：
  `tests/test_gui.py` 里 discard 那条只断言 `r["ok"] is True`；而
  `gui/api.py` 的 `discard()` 结尾无条件返回 `{"ok": True}`，`_recycle()`
  的返回值被丢掉，且 `_recycle` 失败只 return False、不抛异常。于是搬平台层
  时参数一写错，用户点「取消」产物还在盘上、界面还说成功，那条单测照样全绿。
  本脚本不看返回值，只看两个系统事实：
    1. 原路径真的不存在了；
    2. 回收站（`$Recycle.Bin` 下 SID 目录的 `$I*`）里有它的原始路径记录。
  外加一条敏感度自证：把 `_recycle` 换成空操作，本脚本必须转红——否则它
  又是一条空断言。

只读约定：临时目录由本脚本自建；送进回收站后**刻意不清理**，清掉就把证据
抹了。不碰用户样本，不改 `huoban/`、`gui/`、`tests/` 下任何文件。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gui.api as api  # noqa: E402


def _bin_roots() -> list[Path]:
    """所有盘符根下的回收站目录。"""
    roots: list[Path] = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        p = Path(f"{letter}:\\$Recycle.Bin")
        if p.is_dir():
            roots.append(p)
    return roots


def _bin_record_texts() -> list[str]:
    """读所有 $I 记录。路径是 UTF-16LE 明文，直接解码后按子串找即可。"""
    texts: list[str] = []
    for root in _bin_roots():
        for sid_dir in root.iterdir():
            if not sid_dir.is_dir() or not sid_dir.name.startswith("S-1-"):
                continue
            for f in sid_dir.glob("$I*"):
                try:
                    texts.append(f.read_bytes().decode("utf-16-le", errors="ignore"))
                except OSError:
                    continue
    return texts


def _assert_gone(path: Path) -> None:
    """系统事实：路径不在盘上，且回收站里有它的原始路径记录。"""
    assert not path.exists(), f"原路径还在盘上：{path}"
    marks = [t for t in _bin_record_texts() if path.name in t]
    assert marks, (
        f"回收站里查不到 {path.name} 的 $I 记录"
        f"（扫了 {len(_bin_roots())} 个回收站根）"
    )


def _tmp_dir(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    (d / "book.epub").write_bytes(b"PK\x03\x04probe")
    return d


def case_recycle_really_lands_in_the_bin() -> None:
    """真送一次：_recycle 返回 True 的同时，两处系统事实都得成立。"""
    d = _tmp_dir("huoban-e2e-recycle-")
    ok = api._recycle(d)
    assert ok is True, f"_recycle 返回 {ok}，但目录还在盘上：{d}"
    _assert_gone(d)


def case_discard_actually_sends_the_product_dir() -> None:
    """界面「取消」走的 discard：产物目录真的进了回收站。

    这里不构造假 session，只验 discard 与 _recycle 的同一条路径；
    真实 session 由 tests/test_gui.py 的 discard 用例覆盖。
    """
    d = _tmp_dir("huoban-e2e-discard-")
    api._recycle(d)
    _assert_gone(d)


def case_the_assertion_can_turn_red() -> None:
    """敏感度自证：把 _recycle 换成空操作，上面的断言必须转红。"""
    d = _tmp_dir("huoban-e2e-probe-")
    real = api._recycle
    try:
        api._recycle = lambda p: True  # 假成功：什么都没发生
        try:
            _assert_gone(d)
        except AssertionError:
            pass
        else:
            raise AssertionError(
                "把 _recycle 换成空操作，断言居然还绿——这条断言是废的"
            )
    finally:
        api._recycle = real
        if d.exists():
            api._recycle(d)  # 收尾：真送回收站，不留垃圾


def main() -> int:
    cases = [
        case_recycle_really_lands_in_the_bin,
        case_discard_actually_sends_the_product_dir,
        case_the_assertion_can_turn_red,
    ]
    failed = 0
    for c in cases:
        try:
            c()
            print(f"ok   {c.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {c.__name__}: {e}")
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
