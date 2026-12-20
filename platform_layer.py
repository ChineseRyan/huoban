"""平台相关操作的单独一层。

核心 ``huoban`` 包只处理章节树、清洗与打包；回收站、用户数据目录、
系统字体目录、启动系统程序、读取剪贴板都集中在这里。库函数只返回数据，
不 print；保持原有失败口径，不改变业务行为。
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "font_dirs",
    "local_app_data",
    "open_path",
    "open_url",
    "read_clipboard",
    "recycle",
    "recycle_capable",
]


def local_app_data() -> Path | None:
    """返回 ``%LOCALAPPDATA%``；未设置时返回 ``None``，由调用方保留原 fallback。"""
    value = os.environ.get("LOCALAPPDATA")
    return Path(value) if value else None


def font_dirs(bundled_root: Path) -> list[Path]:
    """可能放字体的目录（按优先级，只返回真实存在的目录，去重）。

    ``bundled_root`` 是随包 ``fonts/`` 的父目录。顺序保持原有行为：随包目录、
    Windows 系统字体、当前用户 Windows 字体、Unix/macOS 常见字体目录。
    """
    root = Path(bundled_root).resolve()
    dirs: list[Path] = [root / "fonts"]

    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        dirs.append(Path(windir) / "Fonts")
    local = local_app_data()
    if local is not None:
        dirs.append(local / "Microsoft" / "Windows" / "Fonts")

    home = Path.home()
    dirs.extend([
        home / ".fonts",
        home / ".local" / "share" / "fonts",
        home / "Library" / "Fonts",
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts"),
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
    ])

    seen: set[str] = set()
    out: list[Path] = []
    for directory in dirs:
        try:
            key = str(directory.resolve()).lower()
        except OSError:
            key = str(directory).lower()
        if key in seen or not directory.is_dir():
            continue
        seen.add(key)
        out.append(directory)
    return out


def recycle_capable() -> bool:
    """这台系统现在有没有可用的回收站；不永久删除。"""
    if os.name != "nt":
        return False
    try:
        import ctypes

        return hasattr(ctypes, "windll")
    except Exception:  # noqa: BLE001
        return False


def recycle(path: Path) -> bool:
    """把 ``path`` 送进系统回收站；失败返回 False，绝不永久删除。

    保持原有 ``gui.api._recycle`` 语义：目标不存在返回 True；任何异常返回
    False。回收失败不抛异常，由调用方决定是否忽略。
    """
    try:
        if not path.exists():
            return True
        import ctypes
        from ctypes import wintypes

        class _SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_uint16),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        op = _SHFILEOPSTRUCTW()
        op.wFunc = 3  # FO_DELETE
        op.pFrom = str(path) + "\0\0"  # pFrom 必须以双 \0 结尾
        # SILENT | NOCONFIRMATION | ALLOWUNDO | NOERRORUI
        op.fFlags = 0x0004 | 0x0010 | 0x0040 | 0x0400
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return rc == 0 and not op.fAnyOperationsAborted
    except Exception:  # noqa: BLE001 - 收摊失败不值得把「取消」变成报错
        return False


def open_path(target: str | Path) -> None:
    """交给系统默认程序打开路径。"""
    os.startfile(str(target))  # noqa: S606 - 平台层专门承载系统调用


def open_url(url: str) -> None:
    """交给系统默认浏览器打开 URL。"""
    os.startfile(url)  # noqa: S606 - 平台层专门承载系统调用


def read_clipboard() -> str:
    """读取剪贴板纯文本；空文本返回 ""，系统错误抛 OSError。"""
    import ctypes
    from ctypes import wintypes

    cf_unicodetext = 13
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # 不声明 restype 的话，句柄会被当成 32 位 int 截断，64 位下指针会坏。
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]

    if not user32.OpenClipboard(None):
        raise OSError("被别的程序占着，稍等一下再试")
    try:
        handle = user32.GetClipboardData(cf_unicodetext)
        if not handle:
            return ""  # 空剪贴板，或者里面只有图片/文件，没有纯文本
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            raise OSError("内容读不出来（锁定失败）")
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
