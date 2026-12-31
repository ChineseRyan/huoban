"""AZW3 导出：走本项目自研的 KF8 写入器（`huoban/kf8.py`），不依赖外部程序。

2026-11-28 按 11-27 定的口径切换：原先这里**调用外部 Calibre 的
`ebook-convert`**（可选依赖、没装就不给这个能力）。自研 KF8 在 KPW3 真机上
验收通过（封面、封底、目录完整、点目录跳转、内嵌字体、进度全过）之后，
旧委派通路连同它的环境变量、超时、临时目录逻辑一并删除，**不保留降级**。

调用方拿到的契约不变：`available()` 问「现在能不能导」、`convert()` 转、
失败抛 `Azw3Error`；`Azw3Result` 仍是 `path / size_bytes / seconds`。
"""

from __future__ import annotations

import struct
import time
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

__all__ = [
    "Azw3Error",
    "Azw3Result",
    "Azw3Unavailable",
    "available",
    "convert",
]


class Azw3Unavailable(RuntimeError):
    """保留的类型：老调用方仍 import / catch 它，但自研实现不会再抛。

    以前它表示「本机没装 Calibre」；现在 AZW3 是内置能力，不存在这个状态。
    """


class Azw3Error(RuntimeError):
    """转换真的失败了：输入不对、KF8 拒绝、写盘失败。"""


@dataclass
class Azw3Result:
    """一次成功的转换。`seconds` 是墙钟时间，写进摘要给人看。"""

    path: Path
    size_bytes: int
    seconds: float


def available() -> str:
    """现在永远可用：AZW3 是内置能力，不再探测外部程序。

    返回值保留成字符串（以前是 `ebook-convert` 的路径），调用方只做
    `is not None` 判断；给个稳定的名字便于日志里认出是自研实现。
    """
    return "kf8"


def convert(epub_path: Path | str, out_path: Path | str) -> Azw3Result:
    """把 EPUB 转成 AZW3。成功返回 `Azw3Result`，失败抛 `Azw3Error`。

    参数：
      epub_path  输入 EPUB（通常是本项目刚打出来的那个）
      out_path   输出 AZW3；父目录不存在会自动建

    不打印任何东西 —— 摘要与报错由 CLI / 界面层负责。
    """
    from huoban import kf8

    src = Path(epub_path)
    dst = Path(out_path)
    if not src.is_file():
        raise Azw3Error(f"输入 EPUB 不存在：{src}")
    # 输入永远只读。输出指到输入本身是最容易犯的自杀操作。
    try:
        if dst.exists() and dst.samefile(src):
            raise Azw3Error(f"输出路径与输入文件相同，拒绝写入：{dst}")
    except OSError:
        pass
    started = time.monotonic()
    try:
        got = kf8.build(src, dst)
    except kf8.Kf8Error as exc:
        raise Azw3Error(str(exc)) from exc
    except (
        zipfile.BadZipFile, zlib.error, LookupError, struct.error, RuntimeError,
        EOFError, ValueError, ET.ParseError,
    ) as exc:
        # 兜底：kf8.build 已统一收 Kf8Error；万一有未包装路径漏出底层异常，
        # 这一层也保证「失败一律 Azw3Error」，不把 LookupError/struct.error 交给界面。
        raise Azw3Error(
            f"这个 EPUB 无法转成 AZW3（{exc.__class__.__name__}）：{src.name}",
        ) from exc
    except OSError as exc:
        raise Azw3Error(f"写不出 AZW3：{exc.strerror or exc}") from exc
    return Azw3Result(
        path=Path(got.path),
        size_bytes=got.size_bytes,
        seconds=time.monotonic() - started,
    )
