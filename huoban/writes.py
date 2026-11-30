"""写盘前的护栏：任何输出目标都不许与用户输入是同一个文件。

为什么单独一层：这件事原来散在四处各写一遍，其中一处（清洗的三个产物）
只比 `resolve()`，硬链接就从那里漏过去——原稿被章节树 JSON 替换，退出码
还是 0，用户从命令行看不出任何异常。判定收在这里一份，四处只调它。

判据只有 `samefile()`，不是「resolve 后字符串相等」：同一份文件可以有两个
路径（硬链接），也可以有大小写不同的写法；`resolve()` 只解决后者。

为什么不给「目标不存在」兜底成 True：目标不存在就不可能是同一个文件。
`samefile()` 要求两边都存在，所以判之前先看 `exists()`。

库代码只返回数据、不 print：本模块没有 print，异常只带人话，怎么显示由调用方决定。
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

__all__ = ["WriteConflict", "conflicts", "same_file"]


class WriteConflict(ValueError):
    """要写的目标其实是用户的输入文件（同路径 / 硬链接 / 大小写别名）。

    为什么继承 ValueError：这是「用输入不能当输出」的调用错误，不是 I/O 故障；
    CLI 的 `except ValueError` 和 GUI 的 `_friendly_error` 都按人话处理它。
    消息一律写成人能照做的一句话，由抛出处拼好。
    """


def same_file(a: Path, b: Path) -> bool:
    """`a` 与 `b` 是否指向同一个文件。

    两边都存在时用 `samefile()`（认硬链接）；任一边不存在时退回路径比较
    （只有大小写/相对写法差异这一种可能）。路径异常（太长、链接循环）
    一律当「不是同一个」——宁可少拦一次，也不能因为查不了就把正常的写盘拒了。
    """
    try:
        if a.exists() and b.exists():
            return a.samefile(b)
    except OSError:
        pass
    try:
        return a.resolve() == b.resolve()
    except (OSError, RuntimeError):
        return False


def conflicts(targets: Iterable[Path], *inputs: Path) -> list[Path]:
    """返回 `targets` 里与任一输入是同一文件的那些（按出现顺序，不重复）。

    调用方一次传全部输入与全部目标：漏传一个目标就是漏一处覆盖，所以
    这个函数只做判定，不做「先写一半再查」。
    """
    hits: list[Path] = []
    for target in targets:
        if any(same_file(target, source) for source in inputs):
            hits.append(target)
    return hits
