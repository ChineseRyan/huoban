"""中间态文件的落点：`%LOCALAPPDATA%\\huoban\\work\\<书标识>\\`。

**为什么中间态要挪走**（todo/0.4.0.md 口径 5「单文件输出」）：产物目录里默认只许
有成品一个文件（偏好「只留成书」勾上 —— 2026-11-27 起这是默认值）。`book.json`、
`report.json`、封面封底 png、`images\\` 这些过程文件即使要留，也落在用户目录下的
work 区，产物目录就干净了。

**没勾「只留成书」时**，`gui/api._publish_intermediates` 会把 work 区这份复制到
产物目录（用户要看着它们）。那份是复制品，改它、删它都不影响下次打包；
**work 这份始终是权威副本** —— 重跑复用、归属判断、报告复查读的都是它。

**书标识**（2026-11-26 管家按条目定）：源文件**绝对路径**（规范化、casefold）
的 sha1 前 16 位 —— 如 `sha1(abspath.casefold())[:16]`。

为什么**只**用路径、不含书名/作者/输出目录：条目第 5 条约束要求「改书名 / 改封面
后重新打包能复用已有中间态」。书名会变、作者会变、输出目录会变，只有源文件路径
在改书名时不变，所以标识只能由它算。代价是「源文件被搬到别处 = 换了一本书，
重新洗一遍」—— 这条可接受，已由管家确认。

**归属判断**（约束 1）：产物目录属于哪本书，靠 work 目录里那份 `claim.json`
（记着 `source` 与它用的产物目录）比对，**不靠目录名反推**。老版本留下的目录
没有 claim，`api._dir_owner` 会退回读产物目录里的 `book.json` 兜底。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from huoban.writes import WriteConflict, same_file


def work_root() -> Path:
    """work 区的根：`%LOCALAPPDATA%\\huoban\\work`。

    环境变量 `HUOBAN_WORK_ROOT` 可以整根换掉 —— 给测试隔离用（测试绝不能往用户
    真实的偏好/中间态目录里写东西），也顺带给了将来"便携模式"一个口子。
    环境变量缺失时退回 `~/.huoban/work`，与 `gui/prefs.py` 的口径一致：
    找不到路径不许挡启动。
    """
    override = os.environ.get("HUOBAN_WORK_ROOT")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "huoban" / "work"
    return Path.home() / ".huoban" / "work"


def _norm(path: Path | str) -> str:
    """规范化成"算标识用"的字符串：绝对路径 + casefold。

    Windows 路径大小写不敏感，`D:\\书.TXT` 与 `d:\\书.txt` 是同一个文件，
    算出的标识必须一致，否则同一个源文件会得到两个 work 目录。
    解析失败（路径不可达）时退回 `absolute()`，绝不抛。
    """
    p = Path(path)
    try:
        abs_path = str(p.resolve())
    except (OSError, ValueError):
        abs_path = str(p.absolute())
    return abs_path.casefold()


def book_key(source: Path | str) -> str:
    """一本书的标识：`sha1(规范化绝对路径)[:16]`。

    只哈希路径，不含书名/作者/输出目录 —— 理由见模块文档。
    """
    return hashlib.sha1(_norm(source).encode("utf-8")).hexdigest()[:16]


def work_dir(source: Path | str) -> Path:
    """这本书的 work 目录（不保证已存在）。"""
    return work_root() / book_key(source)


def ensure(source: Path | str) -> Path:
    """建好并使用这本书的 work 目录，返回它。

    建不出来就抛 OSError —— 由调用方决定怎么说人话。这里不吞异常：
    中间态落不下时打包本身就该失败，比"悄悄写到别处"清楚。
    """
    d = work_dir(source)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _claim_path(source: Path | str) -> Path:
    return work_dir(source) / "claim.json"


def write_claim(source: Path | str, outdir: Path | str) -> bool:
    """记下"这本书用的产物目录是哪个"，供归属判断用。

    写不进去只返回 False（权限、目录不可建）；但**目标若是输入文件本身**
    （硬链接/大小写别名）必须抛出去：静默跳过会让导入报成功、而归属记录
    没落盘 —— 下一趟同源重导认不出这个目录，会增生 `(2)`（R1-10 的症状）。

    为什么要有这份记录：产物目录里现在只有成品，没地方记"这目录是谁的"了。
    记录放在 work 区（用户看不见），归属判断查它即可，不靠目录名反推。
    """
    try:
        d = ensure(source)
        claim = d / "claim.json"
        # 输入永远只读：claim.json 被做成源文件的硬链接时，写它会把原稿换成
        # 一行 JSON。这种情况不许静默降级 —— 原稿一个字节都不许动，而且
        # 导入必须当场失败、让用户看见。
        if same_file(claim, source):
            raise WriteConflict(
                f"归属记录 {claim} 的落点就是你要处理的原书本身（硬链接），"
                "写它会覆盖原稿。请删掉那个硬链接再导入。"
            )
        claim.write_text(
            json.dumps(
                {"source": _norm(source), "outdir": _norm(outdir)},
                ensure_ascii=False, indent=2,
            ) + "\n",
            encoding="utf-8",
        )
        return True
    except OSError:
        return False


def read_claim(source: Path | str) -> dict:
    """读这本书的 claim；没有/坏了都返回空字典（不抛）。"""
    try:
        data = json.loads(_claim_path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def owner_of(outdir: Path | str) -> str:
    """这个产物目录属于哪个源文件（返回规范化后的源路径；认不出返回 ""）。

    做法：扫 work 区里所有 `claim.json`，看谁记的 outdir 等于它。
    规模是"用户处理过的书数"，几十到几百，一次目录遍历足够快；
    而且只在挑选产物目录时调用，不在热路径上。
    """
    target = _norm(outdir)
    root = work_root()
    try:
        entries = list(root.iterdir())
    except OSError:
        return ""
    for entry in entries:
        claim = entry / "claim.json"
        if not claim.is_file():
            continue
        try:
            data = json.loads(claim.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if str(data.get("outdir") or "") == target:
            src = str(data.get("source") or "")
            return src
    return ""


def claimed_outdirs() -> set[str]:
    """work 区里所有"已被某本书认领"的产物目录（规范化字符串）。"""
    out: set[str] = set()
    root = work_root()
    try:
        entries = list(root.iterdir())
    except OSError:
        return out
    for entry in entries:
        claim = entry / "claim.json"
        if not claim.is_file():
            continue
        try:
            data = json.loads(claim.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if isinstance(data, dict) and data.get("outdir"):
            out.add(str(data["outdir"]))
    return out
