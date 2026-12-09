"""Workspace, output-directory, safe-name, atomic-output and recycle helpers."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

import platform_layer
from gui import prefs as prefs_mod
from gui import workdir as workdir_mod
from huoban.writes import WriteConflict, atomic_write, ensure_safe_target, part_path, same_file


IMAGES_DIR = "images"


INTERMEDIATE_NAMES = (
    "book.json",
    "report.json",
    "adjust.json",
    "cover.png",
    "back.png",
    "cover_custom.jpg",
    "cover_source.jpg",
    IMAGES_DIR,
)


OUTDIR_SUFFIX = "_gui"


_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str, *, fallback: str = "未命名") -> str:
    """把书名变成能当目录名的字符串。

    为什么不用 `quote()`：产物目录是给人看的，%E9%81%93 这种没人想在里面找文件。
    只替换真正非法的字符，中文、空格、括号一律保留。
    """
    cleaned = _BAD_NAME.sub("_", (name or "").strip()).strip(" .")
    # Windows 保留名（CON/PRN/NUL...）当目录名会失败，加下划线绕开。
    if cleaned.upper() in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }:
        cleaned += "_"
    return cleaned[:80] or fallback


def _unique_dir(parent: Path, stem: str, suffix: str) -> Path:
    """在 parent 下找一个还不存在的目录名：`stem+suffix`、`stem (2)+suffix`、`stem (3)+suffix`…

    **为什么不直接用 `stem+suffix`**：两个不同来源的书常常解析出同一个书名
    （《全集》《无标题》这类），或者就是同一个文件名再来一次。直接复用那个目录，
    上一次留下的 `book.json` / `report.json` 会被默默覆写；更麻烦的是
    `images/` 里的旧图还在 —— 打包时 `write_epub(image_dir=…)` 会把它们**一起塞进
    新 EPUB**，成品里凭空多出别人的插图。
    目录名带序号是可见、可解释的：用户看到 `死灵之书 (2)_gui` 就知道是第二次导入。
    """
    candidate = parent / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate
    n = 2
    while n < 1000:
        candidate = parent / f"{stem} ({n}){suffix}"
        if not candidate.exists():
            return candidate
        n += 1
    # 1000 个同名目录还把名字占满了，就退回带时间戳的兜底（绝不覆写）。
    return parent / f"{stem} ({datetime.now():%Y%m%d-%H%M%S}){suffix}"


def _dir_owner(outdir: Path) -> str:
    """这个产物目录属于哪个输入文件（归一化后的输入路径；`""` = 认不出）。

    0.4.0 起产物目录里只剩成品，没地方记"这目录是谁的"了，所以归属判断改成
    两级（2026-11-26 管家按条目定：「靠 work 里存一份 source 字段比对，不靠目录名反推」）：

      1. **先查 work 区**：`work\\<书标识>\\claim.json` 里记着这本书用的产物目录，
         扫一遍看谁认领了这个目录（`workdir.owner_of`）。
      2. **退回旧位置**：老版本（0.4.0 之前）留下的目录里还有 `book.json`，
         读它的 `source` 字段 —— 保证升级后旧目录仍能正确认领，
         不至于被当成"别人的"而增生一堆 `(2)`。

    为什么要这一步：`_unique_dir` 只会挑**还没被占用**的名字，
    但"同一个输入连续导入两次"（改了源文件再拖一次）应当**复用**原目录；
    而"两个不同文件解析出同一个书名"必须**另起目录**。两种情况在磁盘上长得
    一模一样，只能靠记录下来的 source 区分。
    """
    # 1) work 区的认领记录
    claimed = workdir_mod.owner_of(outdir)
    if claimed:
        # 两侧统一走 workdir 的规范化（绝对路径 + casefold）。claim 里存的就是
        # 这个口径；比较端若用 resolve() 的原样字符串，路径带一个大写字母就永远
        # 不等，同一个文件每导一次多一个 `(2)`（R1-10）。
        return workdir_mod._norm(claimed)
    # 2) 旧位置兜底：产物目录里的 book.json
    path = outdir / "book.json"
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    src = data.get("source")
    if not isinstance(src, str) or not src.strip():
        return ""
    return workdir_mod._norm(src)


def _import_outdir(src: Path, title: str) -> Path:
    """给 TXT 导入挑产物目录：同源重导复用，异源撞名另起。

    三条规则，按顺序：
      1. `<书名>_gui` 不存在 → 直接用它。
      2. 存在、且 `book.json` 记的 source 正是这个输入 → **复用**（重跑/改源再导）。
      3. 存在、但属于别的输入（或 book.json 坏了/没有）→ 当成占用，找 `(2)`、`(3)`…
         并且 **`(2)` 之后也要按规则 2 检查归属** —— 否则第三次导入会一直增生。

    与 `_run_import_epub` 的差别：EPUB 那条每次导入都是一份新的暂存目录（解析过程中
    要把图片落到 `images/`，没法先问归属），所以用纯 `_unique_dir`；TXT 这条清洗
    是纯内存的，落盘前就知道书名，能先看一眼归属。
    """
    stem = safe_name(title)
    base = src.parent / f"{stem}{OUTDIR_SUFFIX}"
    # 归一化口径必须与 `_dir_owner` / `workdir.write_claim` 完全一致：
    # 绝对路径 + casefold。resolve() 单独用不行 —— 路径带大写时它保留原样，
    # 与 casefold 过的归属记录永远不相等（R1-10 的根因）。
    mine = workdir_mod._norm(src)

    candidate = base
    if not candidate.exists():
        return candidate
    if _dir_owner(candidate) == mine:
        return candidate

    n = 2
    while n < 1000:
        candidate = src.parent / f"{stem} ({n}){OUTDIR_SUFFIX}"
        if not candidate.exists():
            return candidate
        if _dir_owner(candidate) == mine:
            return candidate
        n += 1
    return src.parent / f"{stem} ({datetime.now():%Y%m%d-%H%M%S}){OUTDIR_SUFFIX}"


def _default_outdir(src: Path, title: str) -> Path:
    """默认产物目录（④ 页与偏好都没指定输出目录时走这里）。

    「只留成书」勾上（默认）→ **源文件所在目录**，不建 `<书名>_gui`
    （2026-11-30 开发者定：「不要这个文件夹」——原文件删了，那个同名文件夹
    还留在源目录里，新书藏在里面）；
    没勾 → 沿用 `<书名>_gui`（同源复用 / 异源撞名另起 `(2)`）。

    中间态无论哪种都落 `%LOCALAPPDATA%\\huoban\\work\\<书标识>\\`，与产物目录无关。
    """
    effective = prefs_mod.resolve(
        {"outdir": None, "single_file": None, "delete_source": None, "format": None,
         "fonts": None},
        prefs_mod.load(),
    )
    if bool(effective["single_file"]):
        return src.parent
    return _import_outdir(src, title)


def _resolve_or_empty(path: Path) -> str:
    """`Path.resolve()` 包装：文件不可达时退回落空的绝对路径，绝不抛。"""
    try:
        return str(path.resolve())
    except (OSError, ValueError):
        return str(path.absolute())


def _samefile(a: Path, b: Path) -> bool:
    """两个路径是不是同一个文件（认硬链接与大小写别名，失败时退回字面比较，绝不抛）。

    模块级而不是只挂在 `Api` 里：`_publish_intermediates` 也要用
    （复制中间态时**绝不能碰用户的原稿**）。判定实现只有 `huoban.writes.same_file`
    一份，CLI 与 GUI 共用同一套判定。
    """
    return same_file(a, b)


def _file_identity(path: Path):
    """文件的 `(st_dev, st_ino)`；取不到返回 None。

    为什么要它：判断「原稿路径上还是不是当初那个文件」不能只看 `exists()` ——
    覆盖确认把新成品改名到原路径之后，路径仍然存在，但原稿已经被换掉了；
    硬链接别名被回收时，另一个路径上的原稿又还好端端地在。inode 是唯一能
    同时区分这两种情形的事实。
    """
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def _publish_intermediates(work: Path, outdir: Path, protect: Path) -> str:
    """「只留成书」没勾时：把 work 区那份中间态复制一份到产物目录。

    为什么复制而不是直接写两份：中间态的产生只有**一处**（work 区），
    重跑复用 / 归属判断 / 报告复查读的也都是 work 那份 —— 它是权威副本。
    产物目录里这份只是给用户看的复制品，用户改它、删它都不影响下次打包。

    只复制 `INTERMEDIATE_NAMES` 认得的名字，不碰产物目录里别的东西；
    同名文件直接覆盖（那是上一次复制）。**一个文件都不删** —— 没勾的时候
    产物目录里的旧中间文件是用户要看的，清理段不许动它们（`_run_build` 里
    按开关分岔）。

    `protect` 是用户的原稿：目标若与它同一个文件就跳过（铁律：永不修改输入）。

    返回 `""` 或一句人话（复制没成时说清楚，别静默降级）。
    """
    pairs: list[tuple[Path, Path]] = []
    failures: list[str] = []
    for name in INTERMEDIATE_NAMES:
        src = work / name
        if not src.exists():
            continue
        if src.is_symlink():
            failures.append(f"{name}（源文件是链接）")
            continue
        if src.is_dir():
            for child in src.rglob("*"):
                if child.is_symlink():
                    failures.append(f"{name}/{child.name}（源文件是链接）")
                elif child.is_file():
                    pairs.append((child, outdir / name / child.relative_to(src)))
        elif src.is_file():
            pairs.append((src, outdir / name))
    # 先枚举并重验全部目标，再开始写；任何一个嵌套别名都让整次发布失败。
    for _src, dst in pairs:
        try:
            ensure_safe_target(dst, (protect,))
            if dst.exists() and not dst.is_file():
                failures.append(f"{dst.relative_to(outdir)}（目标是目录）")
        except (WriteConflict, OSError, ValueError):
            failures.append(f"{dst.relative_to(outdir)}（与输入同文件或跟随链接）")
    if failures:
        return (
            "中间文件没能全部复制到产物目录："
            + "、".join(failures)
            + "。没有开始复制；work 区那份才是权威副本，重跑与报告都读它。"
        )
    for src, dst in pairs:
        try:
            atomic_write(dst, src.read_bytes(), inputs=(protect,))
        except (OSError, WriteConflict) as exc:
            failures.append(f"{dst.relative_to(outdir)}（{exc.__class__.__name__}）")
            break
    if not failures:
        return ""
    return (
        "中间文件没能全部复制到产物目录："
        + "、".join(failures)
        + "。成品不受影响；work 区那份才是权威副本，重跑与报告都读它。"
    )


RECYCLED = "recycled"      # 本次真的送进了回收站


RECYCLE_ABSENT = "absent"  # 目标本来就不在


RECYCLE_FAILED = "failed"  # 有回收能力，但这次没成功（被占用/长路径）


RECYCLE_UNAVAILABLE = "unavailable"  # 这台系统没有回收站能力


def _recycle_capable() -> bool:
    """这台系统现在有没有可用的回收站（B11）。平台探测在 platform_layer。"""
    return platform_layer.recycle_capable()


def _recycle_status(path: Path) -> str:
    """把 `path` 送进回收站，返回四种状态之一。**绝不永久删除。**"""
    try:
        if not path.exists():
            return RECYCLE_ABSENT
    except OSError:
        pass
    if not _recycle_capable():
        return RECYCLE_UNAVAILABLE
    return RECYCLED if _recycle(path) else RECYCLE_FAILED


def _recycle(path: Path) -> bool:
    """把这次任务刚产出的东西送进回收站；平台调用在 platform_layer，失败语义不变。

    返回 True = 现在那个路径已经不在了（送进去了，或本来就不在）；
    False = 还在（非 Windows、被别的程序占住、长路径失败……）。
    **清中间态/取消这两处可以忽略返回值**；但「删去原稿」必须看它 ——
    用户明确授权要删的东西没删掉，不能装没发生。
    """
    return platform_layer.recycle(path)


def _part_path(target: Path) -> Path:
    """同目录下的临时名：`.<书名>.part-<8位随机>.<后缀>`。

    必须在**同一个目录**里：最后一步是 `os.replace`，跨盘改名会退化成
    「复制+删除」，中途失败就会留下半截；同目录改名是原子的。
    """
    return part_path(target)


def _commit_part(part: Path, target: Path, *, inputs=()) -> None:
    """③ 旧文件进回收站 → ④ 临时名改成正式名。

    调用前 `part` 必须已经完整写好（这是「被撞的文件活到新文件写成功为止」
    的全部意义）。任何一步失败都不许把旧文件弄丢：
      · 回收站失败 → 旧文件还在，临时件撤走，抛错；
      · 改名失败 → 旧文件在回收站（能捞回），临时件改成看得见的名字再抛错。
    """
    ensure_safe_target(target, inputs)
    if target.exists():
        if not _recycle(target):
            _recycle(part)
            raise OSError(
                f"没能把旧文件移进回收站：{target.name}（新文件已撤走，旧文件还在）",
            )
    ensure_safe_target(target, inputs)
    try:
        os.replace(part, target)
    except OSError as exc:
        # 极端情况：旧文件已在回收站、新文件还叫临时名（A26）。
        # 首选把新文件也送进回收站 —— 目录里不留来路不明的 `.new`；
        # 旧文件本来就能从回收站捞回，新文件这一趟重跑即可再生成。
        status = _recycle_status(part)
        if status == RECYCLED:
            raise OSError(
                f"新文件没能改名成 {target.name}（{exc}）。"
                "新文件已撤走（也在回收站里）；旧文件在回收站里能捞回来。",
            ) from exc
        # 连新文件都撤不走：只能留下它，但名字要能说明来路，错误里给出完整路径。
        salvage = target.with_name(target.name + ".new")
        try:
            os.replace(part, salvage)
        except OSError:
            salvage = part
        raise OSError(
            f"新文件没能改名成 {target.name}（{exc}）。"
            f"旧文件在回收站里能捞回来；新文件在 {salvage}",
        ) from exc


_BUILD_WORK_ARTIFACTS = (
    "cover.png",
    "cover_custom.jpg",
    "cover_source.jpg",
    "back.png",
    "back_source.jpg",
)


def _clean_build_work(work: Path) -> None:
    """取消 = 这次没发生：撤掉本次打包在 work 区留下的中间态。

    只动会重画的那几张图与半截临时件；正文中间态（book.json / report.json）
    留着。任何一步失败都吞掉 —— 收摊失败不值得把「取消」变成一条报错。
    """
    for name in _BUILD_WORK_ARTIFACTS:
        target = work / name
        if target.is_file():
            _recycle(target)
    for leftover in work.glob("*.part*"):
        if leftover.is_file():
            _recycle(leftover)

