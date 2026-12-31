"""js_api 实现：把清洗跑在后台线程里，前端只轮询。

设计约束（docs/gui-design.md 的「后端：`gui/api.py`」一节）：

1. `util.py` 的 `js_bridge_call` **每次 JS 调用都新起一个线程**，所以 Python 侧
   不能假设串行，也不能在 API 方法里直接跑清洗 —— 一本 8 MB 的书要几十秒，
   会把调用线程占住，前端连"正在处理"都画不出来。
2. 统一规则：**登记 → 起 worker → 立即返回 job_id**。前端只轮询 `job_poll`。
3. `job_poll` 只读、无副作用：前端 300ms 轮询一次，不能每轮都重算报告。

这一层不修改 `huoban/` 里的任何东西，只调用。G1 阶段只用到 `clean_file`。

关于"不把正文送到前端"：这条约束只针对 ② 结果页 —— 它只有数字和警告，一处正文
都不显示，所以 `_summary()` 明确**不转发 samples**，少送一份就少一份泄漏面。

③ 复核页是另一回事：那一页的整个任务就是让人核对自己书里的删改（决定24）。
送形状描述（`redact.shape()` 的 `〔长N 中N 西N〕`）等于让人对着一串"这是什么"
猜自己书里写了什么，根本没法核对。所以复核页给真原文，且**按需给**：列表只送
60 字摘要，点开某一行才取前后文（`review_detail`）。`redact` 的约束是"真书正文
不进 AI 会话"，界面不出门，不受它管。

界面里的「决定N」见 `docs/notes/ui-round2-decisions.md`（N 即该笔记表格的编号）。
"""

from __future__ import annotations

import io
import json
import os
import re
import threading
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import platform_layer

from gui.jobs import (
    Api,
    _technical,
    Session,
    Job,
    InputError,
    Cancelled,
    OneLineBook,
    _PLAIN_TRAP,
    new_job,
    session_worker,
    spawn,
)

from gui.workspace import (
    safe_name,
    _unique_dir,
    _dir_owner,
    _import_outdir,
    _default_outdir,
    _resolve_or_empty,
    _samefile,
    _file_identity,
    _publish_intermediates,
    _recycle_capable,
    _recycle,
    _part_path,
    _commit_part,
    _clean_build_work,
    _BAD_NAME,
    IMAGES_DIR,
    INTERMEDIATE_NAMES,
    OUTDIR_SUFFIX,
    RECYCLED,
    RECYCLE_ABSENT,
    RECYCLE_FAILED,
    RECYCLE_UNAVAILABLE,
    _BUILD_WORK_ARTIFACTS,
)

from gui.review import (
    _brief,
    _rows_del,
    _rows_merge,
    _rows_chap,
    _chapter_rows,
    _font_group,
    _review_groups,
    _groups_of,
    _review_payload,
    _source_lines,
    _detail_del,
    _detail_merge,
    _detail_chap,
    _detail_tree,
    _detail,
    REVIEW_PAGE,
    _BRIEF_LEN,
    _CHAP_CODES,
    _ALERT_BRIEF,
    _TREE_PROSE,
    _DETAILS,
    review_page,
    review_more_page,
    review_detail_page,
)


__all__ = [
    'AZW3_STEP_EPUB',
    'Api',
    'CANCEL_CHECK_LINES',
    'CONFLICT_PRODUCT',
    'CONFLICT_SOURCE',
    'COVER_JPEG_QUALITY',
    'Cancelled',
    'DOC_SUFFIXES',
    'EPUB_SUFFIXES',
    'GLYPH_COUNT',
    'GLYPH_START_RATIO',
    'IMAGES_DIR',
    'INPUT_SUFFIXES',
    'INTERMEDIATE_NAMES',
    'InputError',
    'Job',
    'JsApi',
    'MAX_INPUT_BYTES',
    'OUTDIR_SUFFIX',
    'OneLineBook',
    'Path',
    'RECYCLED',
    'RECYCLE_ABSENT',
    'RECYCLE_FAILED',
    'RECYCLE_UNAVAILABLE',
    'REVIEW_PAGE',
    'Session',
    'TXT_SUFFIXES',
    'TargetLock',
    'WriteConflict',
    '_ABOUT_LINKS',
    '_ABOUT_URLS',
    '_ALERT_BRIEF',
    '_ALERT_LEVELS',
    '_ALERT_MAX_PARTS',
    '_ALERT_TOP',
    '_BAD_NAME',
    '_BRIEF_LEN',
    '_BUILD_ALERT_RULES',
    '_BUILD_WORK_ARTIFACTS',
    '_CHAP_CODES',
    '_DETAILS',
    '_PLAIN_TRAP',
    '_TREE_PROSE',
    '_alerts',
    '_b64',
    '_book_glyphs',
    '_book_meta',
    '_brief',
    '_build_alert_items',
    '_chapter_rows',
    '_clean_build_work',
    '_commit_part',
    '_content_state',
    '_cover_preview',
    '_default_outdir',
    '_detail',
    '_detail_chap',
    '_detail_del',
    '_detail_merge',
    '_detail_tree',
    '_dir_owner',
    '_dumps',
    '_epub_summary',
    '_file_identity',
    '_font_group',
    '_groups_of',
    '_import_outdir',
    '_import_summary',
    '_is_han',
    '_merge_alerts',
    '_meta_author',
    '_modified_from',
    '_normalize_cover_image',
    '_open_external',
    '_part_path',
    '_plan_outputs',
    '_publish_intermediates',
    '_read_clipboard',
    '_recycle',
    '_recycle_capable',
    '_recycle_status',
    '_report_source_recycle',
    '_resolve_or_empty',
    '_review_groups',
    '_review_payload',
    '_rows_chap',
    '_rows_del',
    '_rows_merge',
    '_samefile',
    '_source_lines',
    '_summary',
    '_technical',
    '_unique_dir',
    'atomic_write',
    'atomic_write_text',
    'chapter_groups',
    'clean_file',
    'conflicts',
    'dataclass',
    'datetime',
    'enc_mod',
    'ensure_safe_directory',
    'ensure_safe_target',
    'field',
    'io',
    'json',
    'judge_ad_line',
    'match_chapter',
    'missing_chars',
    'new_job',
    'os',
    'part_path',
    'platform_layer',
    'prefs_mod',
    're',
    'real_stats',
    'review_detail_page',
    'review_more_page',
    'review_page',
    'safe_image_name',
    'safe_name',
    'same_file',
    'save_book',
    'session_worker',
    'spawn',
    'threading',
    'timezone',
    'traceback',
    'uuid',
    'validate_items',
    'workdir_mod',
]


# 中间态落点（%LOCALAPPDATA%\huoban\work\<书标识>\）。见 gui/workdir.py 的模块文档：
# 单文件输出要求产物目录只剩成品，book.json / report.json / 封面封底 / images
# 搬到用户看不见的地方去。
from gui import prefs as prefs_mod
from gui import workdir as workdir_mod
from huoban import encoding as enc_mod
from huoban.clean import clean_file
from huoban.diagnose import judge_ad_line, match_chapter
from huoban.fonts import missing_chars
from huoban.model import chapter_groups, safe_image_name
from huoban.model import save as save_book
from huoban.model import stats as real_stats
from huoban.model import validate_items as validate_items
from huoban.writes import (
    TargetLock,
    WriteConflict,
    atomic_write,
    atomic_write_text,
    conflicts,
    ensure_safe_directory,
    ensure_safe_target,
    part_path,
    same_file,
)

# 输入上限：50 MB。再大就别在界面里等了，先去命令行跑（docs/gui-design.md 的「验收」一节第 5 条）。
MAX_INPUT_BYTES = 50 * 1024 * 1024

# 清洗中途的取消检查点间隔：每这么多步查一次 `job.cancel_requested`
# （todo/0.3.0.md 的「清洗中途检查点」）。取 2000 是量出来的折中：
# 20 万行的书约 100 次检查，点下去在下一次回调内就停（毫秒级）；
# 而回调本身只做取模与读一个布尔，不拖慢清洗。
# 别把它调成 1：那样每行都要进一次 Python 函数，白付几十万次调用。
CANCEL_CHECK_LINES = 2000

# 两条入口共用同一条产线（docs/gui-design.md 的「EPUB 导入」一节）：TXT 走清洗，EPUB 走导入（`epubread`）。
# 导入这条路不跑 clean.py —— 章节边界由 OPF spine + nav/NCX 白送，
# 目录块与广告行基本不存在，再洗一遍只会把正常排版当脏数据。
TXT_SUFFIXES = {".txt", ".text"}
EPUB_SUFFIXES = {".epub"}
INPUT_SUFFIXES = TXT_SUFFIXES | EPUB_SUFFIXES

# 「书稿，但不是活板能读的格式」：Word（含宏文档与模板）、RTF、WPS（金山与
# MS Works 两套后缀同名）、Apple Pages、ODT。单列一行只为了文案 ——
# 用户拖进来的是书稿，只是格式不支持；把它说成"不是书"会让人以为拖错了文件
# （TODO 0.2.2 第 1 条给的文案「虽为书稿，活板无能为力」）。
DOC_SUFFIXES = {".doc", ".docx", ".docm", ".dotm", ".dotx", ".rtf", ".wps", ".odt", ".pages"}

# 导入 EPUB 时把插图落在这个子目录里（CLI reflow 也叫 images/，见 docs/gui-design.md 的「数据契约与产物目录」一节）。

# **产物目录里的中间态名字**：0.4.0 起它们默认全落 work 区
# （`%LOCALAPPDATA%\huoban\work\<书标识>\`，见 gui/workdir.py），产物目录只剩成品。
#
# 这份名单有三个用途，都只认这一处：
#   1. 「只留成书」勾上时，把**老版本留在产物目录里的**这些名字走回收站清掉
#      （升级后复用旧目录时，「产物目录只有成品」才对老书也成立）；
#   2. 「只留成书」没勾时，把 work 区里这些名字复制一份到产物目录（`_publish_intermediates`）；
#   3. 用例 `case_every_intermediate_name_is_declared` 拿它当白名单：
#      构建完扫一遍产物目录，除成品外出现任何名字而它不在这里 → 测试红。
#
# **将来谁新增一个中间态文件，必须往这里加一行** —— 否则第 3 条会红。
# 别把这份名单拆到清理逻辑里去，散开以后就没人记得同步了。

# 仅出 AZW3 时，那一步 EPUB 的跳板名：落在 work 区里、转完立刻走回收站。
# 名字一眼能看出是过程（条目只要求"不许落到用户看得见的地方"，
# 而 work 区本来用户就看不见，这里再点明是过程，方便排查时认出来）。
AZW3_STEP_EPUB = "step.epub"

# 产物目录后缀。CLI 用 `<名>_clean/`，GUI 用 `<名>_gui/`，两者不撞（docs/gui-design.md 的「数据契约与产物目录」一节）。

# Windows 文件名非法字符。书名是从正文里猜出来的，可能带 / 或 : 之类。




def _plan_outputs(format_value, azw3_tick) -> tuple[bool, bool]:
    """按甲方案算这一趟要不要 EPUB、要不要 AZW3。返回 `(要 epub, 要 azw3)`。

    **规则本身只有一处实现**：`gui/prefs.py` 的 `outputs_for()`。
    这里只是把它返回的文件种类元组换成两个布尔（后端写盘要用布尔判断），
    绝不再判一遍「哪个档要不要 AZW3」—— 两处各判一遍迟早会漂。

    `azw3_tick` 的三种取值都有意义：
      · `True`/`False` —— ④ 页那个勾的实际状态；
      · `None` —— 界面没表态（例如 ④ 页还没按新设计接上），按偏好算。
    `format_value` 是「单本」那一层；坏值由 `outputs_for()` 内部清成内置默认。
    """
    kinds = prefs_mod.outputs_for(format_value, azw3_tick)
    return "epub" in kinds, "azw3" in kinds


















# Session / Job moved to gui.jobs.








# 光有类名不够用：用户看不懂 PermissionError，看得懂「文件被别的程序占着」。
# 只登记**知道该怎么办**的那几种，其余落到 _friendly_error 的最后一句。
# 键用类名字符串而不是类型对象：zlib.error 这种要从异常自身取，import 它反而多一条依赖。




def _recycle_status(path: Path) -> str:
    """Facade retaining `gui.api` monkeypatch points for recycle checks."""
    try:
        if not path.exists():
            return RECYCLE_ABSENT
    except OSError:
        pass
    if not _recycle_capable():
        return RECYCLE_UNAVAILABLE
    return RECYCLED if _recycle(path) else RECYCLE_FAILED


# 回收结果的四种状态（B11）。`_recycle` 的布尔返回值把「本来就不在」和
# 「我把它送进去了」混成 True，删稿状态因此会假报；需要区分的调用方用
# `_recycle_status`。








# ---------------------------------------------------------------------------
# 同名覆盖：两段式确认 + 「先写临时名再换名」
# ---------------------------------------------------------------------------

# 冲突的两种来源。这里只给事实，**文案在界面**（设计定案的两套）。
CONFLICT_SOURCE = "source"    # 撞的是用户拖进来的原稿
CONFLICT_PRODUCT = "product"  # 撞的是上次生成的旧书






# 打包过程中落在 work 区、每次打包都会重画的中间态。
# book.json / report.json 不在名单里：它们是「重跑复用 / 报告复查」的权威副本，
# 取消也不撤（撤了下次打开这本书就退回到从头来）。




def _report_source_recycle(status: str, payload: dict) -> None:
    """把「删去原稿」的真实结果写进 ⑤ 页告警（A25/B11）。

    三种非成功状态各有各的说法，不能合并成一句「没能删掉」：
    - absent：原稿在付梓之前就已经不在原处 —— 不是本程序删的，不能邀功；
    - unavailable：这台系统没有回收站 —— 不是这一次失败，是能力缺失；
    - failed：授权了却没删成（被占用、长路径等），原稿还在。
    """
    if status == RECYCLED:
        return
    if status == RECYCLE_ABSENT:
        text = "原稿在付梓之前就已经不在原处了（不是本程序删的），这次没有可回收的内容。"
    elif status == RECYCLE_UNAVAILABLE:
        text = "这台系统没有回收站能力，原稿还在原处，没有被删除。"
    else:
        text = "原稿没能送进回收站（可能正被别的程序占用），原稿还在原处。"
    payload.setdefault("alerts", []).append({"level": "layout", "text": text})


def _content_state(chars: int, images: int) -> str:
    """这本书打开以后有没有东西可读 —— ② 页据此决定要不要顶一条提示。

    三种状态必须分开，不能合成一句"成功"：
    - `text` 有正文，正常结果；
    - `empty` 0 字 0 图：多半是拖错了文件或本来就是空壳，打包会得到一本空白 EPUB；
    - `images_only` 0 字但有图：合法（图集、漫画），但它不是小说，
      说成"拖错了文件"是假话，什么都不说又会让用户在 0 字面前发愣。

    这一层只出结论不出句子，句子在前端拼 —— 与 `kind` 的分工一致。
    """
    if chars > 0:
        return "text"
    return "images_only" if images > 0 else "empty"


# 告警的级别顺序（决定32：先丢东西的，再结构错的，最后只是难看的）。
# 级别由产生告警的那一层判定（huoban/model.py 的 LEVEL_*），这里只管排序与
# 合并 —— 界面不猜级别，也不重新分类。级别不显示成字，只决定先后。
_ALERT_LEVELS = ("loss", "order", "layout")

# 每个 code 的短说法。合并计数只能用短句（决定31：同类合并、按类计数）：
# 原句是"第 37 章「xxx」一个段落都没有"这种带具体位置的句子，同样的问题出现
# 二十次就是二十行几乎一样的话。位置留给复核页，结果页只说"哪一类、有几处"。
#
# 数词放在名词前（"有 4 章一个段落都没有"），而不是拖在句尾（"…，共 4 处"）：
# 中文里后者读起来像附表。{n} 就是 count 字段的合计。
# 简报体：**这时用户已经改不了任何东西了**。这里的每一句话都
# 只带来情绪、不带来动作，所以越短越好、越弱越好 —— 不是"把问题说清楚，责任
# 尽到"，而是"给他一张便条"。一句话不超过十几个字，能省的主语全省：
# 不写"有 N 章……"里的"有"以外的动词，不解释后果（后果就是书还能读）。

# 一级里最多并列几件事，多的直接不写（不许告诉用户"另有 N 类" ——
# 界面没有第二个入口去展开它，这句话只会让人好奇又够不着；这一页的告警本来
# 也不改变任何决定，说不全就少说）。
_ALERT_MAX_PARTS = 2

# 封顶之后谁有资格被挤掉？这几条无论同类里排第几都要留在明面上 ——
# 它们说的不是"哪一章有点问题"，是"这本书整个不对"。
_ALERT_TOP = (
    "no_chapters", "no_chapters_or_matter", "no_chapters_split",
    "oneline", "bad_xhtml", "chapter_empty", "chapter_blank", "font_none",
)

# 打包层的告警是给人看的一句话，不带 code（epub.py / fonts.py 不引界面概念）。
# 这里靠关键片段认领：认出来就能并进"同类合并"，认不出来就原样带出 ——
# 宁可长一点，不可吞掉。改打包层的措辞会让对应条目退化成"原样带出"，
# 不会静默丢失。
_BUILD_ALERT_RULES = (
    ("契约外的段落类型", "bad_kinds", "layout"),
    ("不是数字（按章级处理）", "bad_level_num", "order"),
    ("不在 1/2 之内（按卷级处理）", "bad_level_range", "order"),
    ("不是格式良好的 XML", "bad_xhtml", "loss"),
    ("没有任何章节，也没有前言后记", "no_chapters_or_matter", "loss"),
    ("没有切出章节", "no_chapters_split", "order"),
    ("标题为空：目录里会出现一个空白条目", "empty_title", "order"),
    ("扩展名", "cover_ext", "layout"),
    ("读不出来（", "cover_read", "layout"),
    ("是个空文件", "cover_empty", "layout"),
    ("文件头对不上", "cover_magic", "layout"),
    ("没找到可内嵌的开源中文字体", "font_none", "layout"),
    ("字体子集化没能完成", "font_subset", "layout"),
    ("fontTools 不可用", "font_subset", "layout"),
    ("补字字体", "font_subset", "layout"),
    ("子集化失败", "font_subset", "layout"),
    ("不在内嵌字体里", "font_gap", "layout"),
    ("不是 OFL 开源字体", "font_not_ofl", "layout"),
    ("字体插件配置文件损坏", "font_config", "layout"),
    ("配置文件损坏", "font_config", "layout"),
    ("受管字体副本丢失", "font_absent", "layout"),
    ("受管字体副本不可用", "font_invalid", "layout"),
    ("受管字体副本", "font_subset", "layout"),
    ("指定的字体", "font_absent", "layout"),
    ("文件不存在", "font_absent", "layout"),
    ("无法用于", "font_invalid", "layout"),
    ("无法导入", "font_invalid", "layout"),
    ("不可嵌入", "font_invalid", "layout"),
    ("格式不支持", "font_invalid", "layout"),
    ("文件过大", "font_invalid", "layout"),
    ("是空文件", "font_invalid", "layout"),
    ("插图没能读进来", "image_missing", "loss"),
    ("book.json", "meta_problem", "layout"),
)


def _build_alert_items(warnings: list[str], problems: list[dict] | None) -> list[dict]:
    """⑤ 完成页的告警：打包期才知道的 + 章节树里"东西真丢了"的那几条。

    决定30 是这一段的全部理由：**早就知道的不在这儿说**。章节树的层级不合法、
    标题为空、编号重复这些，在 ② 结果页就已经明摆在用户眼前过；到这里书已经
    落盘，再说一遍只是让最后一页变长，不改变任何决定。所以这里只留两类：
    打包之后才可能知道的（字体、封面、插图），以及"内容真的少了"（数据丢失级）。
    """
    items: list[dict] = []
    for w in warnings or []:
        code, level = "", ""
        for needle, c, lv in _BUILD_ALERT_RULES:
            if needle in w:
                code, level = c, lv
                break
        if not code:
            items.append({"code": "", "level": "layout", "count": 1, "text": w})
            continue
        items.append({"code": code, "level": level, "count": 1, "text": w})
    # 章节树里只挑 loss 级：一个段落都没有 / 全是空行 / 整本没切出章节。
    for it in problems or []:
        if it.get("level") != "loss":
            continue
        items.append({
            "code": it.get("code") or "",
            "level": "loss",
            "count": 1,
            "text": it.get("text") or "",
        })
    return items


def _merge_alerts(items: list[dict]) -> list[dict]:
    """把一条条 {code, level, count, text} 收成最多三行（决定31/32）。

    每级一行；同一级里同类的合并成一句带计数的短话。返回
    [{"level", "text"}]，顺序固定：先丢东西的，再结构错的，最后只是难看的。
    一级没有问题就不出这一行 —— 干净的书这里什么都不显示。
    """
    groups: dict[str, dict] = {}
    for it in items:
        code = it.get("code") or ""
        # 有的告警一条就代表好几处（"行内夹广告 3 行"），产生它的那一层知道
        # 这个数，写在 count 里；没写的按一条算。
        n = int(it.get("count") or 1)
        g = groups.get(code)
        if g is None:
            groups[code] = {
                "level": it.get("level") or "layout",
                "count": n,
                "text": it.get("text") or "",
            }
        else:
            g["count"] += n
    out = []
    for level in _ALERT_LEVELS:
        picked = []
        for code, g in groups.items():
            if g["level"] != level:
                continue
            brief = _ALERT_BRIEF.get(code)
            text = g["text"] if brief is None else brief.format(n=g["count"])
            # 先按"这本书整个不对"排，再按出问题的处数排 —— 简报只有一两行，
            # 排在前面的才有机会被看见。
            picked.append((0 if code in _ALERT_TOP else 1, -g["count"], text))
        picked.sort(key=lambda p: (p[0], p[1]))
        # 多的直接砍掉，不留"另有 N 类"这种半句话。
        parts = [p[2] for p in picked[:_ALERT_MAX_PARTS]]
        if parts:
            out.append({"level": level, "text": "；".join(parts)})
    return out


def _alerts(report: dict, chapters: dict) -> list[dict]:
    """② 结果页的告警：清洗报告的 warning_items + 章前残留段。"""
    items = list(report.get("warning_items") or [])
    # 章前残留段不是章节树的毛病，是切章形态的毛病（决定13）。清洗报告里它只是
    # 一个计数，界面上得跟"目录会跳错"那类并排，所以在这里补成一条。
    front = int(chapters.get("front_paragraphs") or 0)
    if front > 1:
        items.append({
            "code": "front_paragraphs", "level": "order", "count": front, "text": "",
        })
    return _merge_alerts(items)


def _summary(report: dict, *, outdir: Path, report_dir: Path | None = None) -> dict:
    """结果页要的那一份数据。**不含 samples**，理由见模块注释。

    `outdir` 是**产物目录**（成品落这里、界面上"打开目录"点这里）；
    `report_dir` 是 report.json 实际所在（0.4.0 起在 work 区）。
    两者分开是因为单文件输出之后它们不再是同一个地方了 —— 但默认值仍是
    `outdir`，保证老调用点（与既有用例）行为不变。
    """
    oneline = report.get("oneline") or {}
    stats = report.get("stats") or {}
    rdir = report_dir if report_dir is not None else outdir
    return {
        "file": report.get("file") or "",
        "name": Path(report.get("file") or "").name,
        "outdir": str(outdir),
        # 报告与目录一起给，前端不用自己拼路径（拼接字符串最容易在 Windows
        # 上写死一个反斜杠，换个平台就散）。
        # 指向 report.json 而不是 clean-report.md：后者已经不生成了（决定17），
        # 界面上的"看报告"也没了；这份机器可读的照旧落盘，只给排查用。
        "report_path": str(rdir / "report.json"),
        "encoding": report.get("encoding") or {},
        "size_bytes": report.get("size_bytes") or 0,
        "lines": report.get("lines") or {},
        "stats": stats,
        "chapters": report.get("chapters") or {},
        "dropped": report.get("dropped") or {},
        "fixed": report.get("fixed") or {},
        "merged": report.get("merged") or {},
        "verse": report.get("verse") or {},
        "adjust": report.get("adjust") or {},
        "warnings": list(report.get("warnings") or []),
        # 结果页只看这个：按级别合并成最多三行（决定31/32）。
        "alerts": _alerts(report, report.get("chapters") or {}),
        # TXT 这条路永远没有插图，images 恒为 0。
        "content_state": _content_state(int(stats.get("chars") or 0), 0),
        # 整本糊成一行是独立病灶，结果页要能单独顶一条横幅（docs/gui-design.md 的「视图」一节的要点）。
        "oneline": {
            "suspected": bool(oneline.get("suspected")),
            "long_line_count": oneline.get("long_line_count") or 0,
            "lines_with_multiple_chapters": oneline.get("lines_with_multiple_chapters") or 0,
        },
    }


def _book_meta(book) -> dict:
    """④ 元数据页要的初始值。

    `book.title` / `book.author` 是 clean.py 从正文首行猜出来的（猜不出会退回
    文件名），所以这里一定给得出东西 —— 但猜出来不等于对，④ 页把它当**预填值**
    而不是事实，用户可改。

    `paragraphs` 与 `_epub_summary` 必须同口径（用 model.stats），否则用户在 ②
    页看到「24 段」、翻到 ⑤ 页变成「14 段」会以为丢了内容 —— 实测就是这样：
    book.json 里的段落对象含 10 个空行占位段，而写进 EPUB 的 `paragraphs` 只数
    真正输出的段落元素，空行折叠成 `<div class="sep">` 不计。两个数字都对，
    但一个界面里不能出现两种"段"。
    """
    stats = real_stats(book)
    return {
        "title": book.title or "",
        "author": book.author or "",
        "language": "zh-CN",
        "chapters": stats.get("chapters", len(book.chapters)),
        "paragraphs": stats.get("paragraphs", 0),
        # 有没有原书封面决定 ④ 页封面区给不给「用原书封面」这个动作。
        # 由调用方按会话的 extra 覆盖（这里给默认 False，TXT 那条路永远没有）。
        "has_source_cover": False,
        # 原书封底：非自动配色打包时贴回去的那张图（TODO 0.2.2 第 5 条）。
        # 同样由调用方覆盖，TXT 那条路永远没有。
        "has_source_back": False,
    }


def _meta_author(meta: dict, book) -> str:
    """④ 页作者框是唯一真相：请求里带了 author 键，就用框里的值
    （清空 = 用户明确不写作者，不回落清洗时猜的）；根本没带这个键才回落
    book.author。预览封面、成品封面、EPUB 打包三处共用这一条规矩，
    否则会出现「预览是猜的、打出来没有」这种对不上的情况。
    """
    if "author" in meta:
        return str(meta.get("author") or "").strip()
    return (getattr(book, "author", "") or "").strip()


# 付梓动画的字模取多少个字。一个屏幕同时在场的字模不到 20 枚；取 48 个是
# 绕一圈的量，再多也没人记得住顺序。48 个必须是 48 个**互不相同**的字 ——
# 同一个字印两遍，看着就像画面卡住了（试用反馈）。
GLYPH_COUNT = 48

# 从全书的哪个位置起找这段字。取 40% 处：开头是前言、目录、第一回的开场，
# 常常整段是"却说……"这类套路句；40% 处已经在正文中段，随便哪段都像"这本书"。
GLYPH_START_RATIO = 0.4


def _is_han(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def _book_glyphs(book, n: int = GLYPH_COUNT) -> str:
    """从这本书的正文里抽**一段真实文字**，给付梓那一屏的字模压印用。

    为什么是一段真话而不是"高频字"：高频字每本书都是"的一了在"，两本书印
    出来看不出区别 —— 只有从书里抽一段文字，才能做到每本书都不一样。
    字模要的是"这本书在印什么"，那就印它自己的一段话。

    三条规矩：
    1. **优先只从 chapters 里取**，不碰 front_matter —— 书名页、目录、
       "本书由某某整理"都在前言区，印上去就难看了。但整本没切出章节时
       （无章节标记的短篇、或旧版认不出的装饰边框标题）正文全落在
       front_matter，这时必须退而求其次也取它：有真字可印，远好过前端
       回落《兰亭集序》那种每本书都一样的假字。
    2. **只取 body 段**：标题、诗词、注释、分隔线都不是正文的语气。
    3. **从 40% 处开始找**，从那里往后一段一段地把汉字攒起来（标点不进字模：
       字模是一枚一枚的活字，没有标点那一枚）。
    4. **不重复**：中文段落里 48 字必然撞字，所以字模是攒出来的**互不相同**
       的汉字，不是截取一段话。前端那侧在字模表里绕圈取字，表里没有重字，
       绕一圈也不会把同一个字再印第二遍。

    同一本书每次抽到的完全一样 —— 每次付梓都换一套字，会让人以为是随机装饰。
    """
    paras = [
        para.text
        for chapter in book.chapters
        for para in chapter.paragraphs
        if para.kind == "body" and para.text
    ]
    if not paras:
        # 0 章书：正文全在 front_matter，从这里也抽一段真话。
        paras = [
            para.text
            for para in getattr(book, "front_matter", []) or []
            if getattr(para, "kind", "body") == "body" and para.text
        ]
    if not paras:
        return ""
    start = int(len(paras) * GLYPH_START_RATIO)
    ordered = paras[start:] + paras[:start]

    # 全书（或前言区）没有一段够长时接着往后攒，所以两条合成一条循环：
    # 攒够 n 个互不重复的汉字就收工。
    out: list[str] = []
    seen: set[str] = set()
    for text in ordered:
        for ch in text:
            if _is_han(ch) and ch not in seen:
                seen.add(ch)
                out.append(ch)
                if len(out) >= n:
                    return "".join(out)
    return "".join(out)


def _epub_summary(
    result,
    outpath: Path,
    book,
    problems: list[dict],
    *,
    cover_path=None,
    meta_problem: str = "",
    report_dir: Path | None = None,
) -> dict:
    """⑤ 完成页要的那一份数据。

    `problems` 收的是 `model.validate_items()` 的原始结构（每条 {code, level,
    text}），不是 validate() 那句纯文字 —— 决定32 要求告警分级，级别在
    model.py 那一层就判好了，界面不许重新猜。传纯文字进来会让每一条都退化成
    layout 级，等于没有分级。

    `cover_path` 是这次真正打进包里的那张封面（_cover_for_build 已经落盘），
    在这里读成预览图 —— 完成页要让人看见"这本书长什么样"，而封面是这次交付里
    唯一一件看得见摸得着的东西。读不出来就是空串，页面退化成无封面。
    """
    try:
        size = outpath.stat().st_size
    except OSError:
        size = len(result.data)
    # 段数用 model.stats 口径，和 ②④ 两页一致（见 _book_meta 注释）。
    # 不用 result.paragraphs：它数的是 XHTML 里的段落元素，空行折叠后不计。
    stats = real_stats(book)
    warnings = list(result.warnings)
    if meta_problem:
        warnings.append(meta_problem)
    return {
        "epub": str(outpath),
        "name": outpath.name,
        # 文件名与扩展名分开：完成页把书名当大标题，"·epub" 单独做小字
        # （决定35：27px 的大字不该是 `xxx.epub`，扩展名对读者零信息）。
        "stem": outpath.stem,
        "size_bytes": size,
        "entries": len(result.files),
        "chapters": result.chapters,
        "paragraphs": stats.get("paragraphs", result.paragraphs),
        "title": book.title or "未命名",
        "author": book.author or "",
        "fonts": len([n for n in result.files if n.startswith("OEBPS/Fonts/")]),
        "warnings": warnings,
        # 章节树的毛病不影响打包（书能读），但要说出来：打出来了 ≠ 章节切对了。
        # 这里留纯文字给别处用；分级合并后的说法在 alerts 里（决定31/32）。
        "problems": [it.get("text") or "" for it in problems or []],
        "alerts": _merge_alerts(_build_alert_items(warnings, problems)),
        # 完成页的主角之一。空串 = 没封面（用户选了"不要"或图读不出来）。
        "cover": _cover_preview(cover_path),
        "outdir": str(outpath.parent),
        # report.json 的真实位置（0.4.0 起在 work 区，不在产物目录了）。
        # 完成页"看报告"与排查都按这个路径走；不给的话界面会拼到产物目录，
        # 那是个不存在的文件。`_summary` 早就有这个键，这里补上对齐。
        "report_path": str((report_dir if report_dir is not None else outpath.parent) / "report.json"),
        # 两个数字都留着：写进 XHTML 的段落元素数，用来发现"段落被谁吃掉了"。
        "rendered_paragraphs": result.paragraphs,
        # AZW3 是可选的第二步，由 _run_build 填进来：
        # 成功时是 {path, name, size_bytes, seconds}，失败时是 {error}。
        "azw3": None,
    }


def _import_summary(imp_report: dict, book, *, outdir: Path,
                    report_dir: Path | None = None) -> dict:
    """导入 EPUB 的 ② 页数据。

    **不复用 `_summary`**：那份读的是清洗报告（编码、删除行、碎行合并…），
    导入的书一个都没有 —— 导入不做清洗。硬塞一堆 0 进去会让用户以为
    "清洗跑了但什么都没删"，那是假信息。这里如实给导入自己的口径，
    前端按 `kind` 分支画不同的行（docs/gui-design.md 的「EPUB 导入」一节：两条入口共用产线，但不是同一个账单）。
    """
    stats = real_stats(book)
    kept = int(imp_report.get("images_kept") or 0)
    decorative = len(imp_report.get("images_decorative") or [])
    orphan = len(imp_report.get("images_orphan") or [])
    rdir = report_dir if report_dir is not None else outdir
    return {
        # 前端据此决定画哪一套行：txt = 清洗账单，epub = 导入账单。
        "kind": "epub",
        "file": str(book.source or ""),
        "name": book.source.rsplit("\\", 1)[-1].rsplit("/", 1)[-1],
        "outdir": str(outdir),
        # 导入没有 clean-report.md（没洗过），报告就是 report.json。
        "report_path": str(rdir / "report.json"),
        "encoding": {"chosen": book.encoding or "", "confidence": 0.0},
        "size_bytes": 0,
        "lines": {"total": 0, "nonblank": 0},
        "stats": {
            "chapters": stats.get("chapters", 0),
            "paragraphs": stats.get("paragraphs", 0),
            "chars": stats.get("chars", 0),
        },
        "dropped": {},
        "fixed": {},
        "merged": {},
        "verse": {},
        "adjust": {},
        "warnings": list(imp_report.get("warnings") or []),
        # 0 字但有图 = 图集/漫画，与"空壳文件"是两回事，界面文案不同（docs/gui-design.md 的「验收」一节第 5 条）。
        "content_state": _content_state(int(stats.get("chars") or 0), kept),
        "oneline": {"suspected": False, "long_line_count": 0, "lines_with_multiple_chapters": 0},
        # 导入账单：只给计数，不给图片文件名（那些名字来自原书，没必要送进界面）。
        "import": {
            "epub_version": imp_report.get("epub_version") or "",
            "nav_entries": imp_report.get("nav_entries") or 0,
            "chapters": imp_report.get("chapters") or 0,
            "volumes": imp_report.get("volumes") or 0,
            "merged_groups": imp_report.get("merged_groups") or 0,
            "merged_pieces": imp_report.get("merged_pieces") or 0,
            "front_matter_entries": imp_report.get("front_matter_entries") or 0,
            "toc_dropped": imp_report.get("toc_dropped") or 0,
            "continuation_docs": imp_report.get("continuation_docs") or 0,
            "empty_chapters": imp_report.get("empty_chapters") or 0,
            "images_kept": kept,
            "images_decorative": decorative,
            "images_orphan": orphan,
            "cover": bool(imp_report.get("cover")),
            "fonts": imp_report.get("fonts") or 0,
        },
    }


# 复核页每类一次送多少行，滚到底再要下一批（决定27）。一本 8 MB 的书能有
# 两三千条删除行，一次塞进 DOM 在 WebView2 里会明显卡（两万个 <li> 实测能卡
# 一秒以上）。分页之后首屏只有几十个节点，滚动条也短得能看出"还有多少没看"。

# 列表行只做"认得出是哪一条"，60 字足够看清开头；要看全文点开那一行。








# 属于"切章"这一类的告警码。front_paragraphs 不在 warning_items 里 ——
# 它是 _alerts() 从 chapters.front_paragraphs 现算的，这里照同一口径补一条。






























# ---------- 关于页外链（`todo/0.3.0.md` 的「【设计】“关于”页重设计」· 外链通道方案 C） ----------
#
# 放行范围写死在 Python 侧、逐字比对：前端传什么都不能把它放宽。
# 三条地址是开发者 2026-11-14 钉死的正式地址（小红书个人主页 / 活板项目页 / 爱发电主页）。
# 不许改成「按域名放行」或「前端传白名单」—— 条目里的坑就写在这两条上。
#
# 地址只有这一份：`about_links()` 供界面渲染，`open_url()` 拿同一份做白名单。
# 前端不写死 http 串（单文件零外链那条静态断言要靠这个保持零），所以键名由界面定。

_ABOUT_LINKS = {
    "xiaohongshu": "https://www.xiaohongshu.com/user/profile/63c200200000000027028222",
    "github": "https://github.com/ChineseRyan/huoban",
    "ifdian": "https://ifdian.net/a/ChineseRyan",
}

_ABOUT_URLS = tuple(_ABOUT_LINKS.values())


def _open_external(url: str) -> None:
    """把 URL 交给系统默认浏览器；平台调用在 platform_layer。

    单独拧成一个函数只为可替换：测试不该真的弹出去，`tests/test_gui.py` 会换掉它。
    """
    platform_layer.open_url(url)


def _read_clipboard() -> str:
    """读剪贴板里的纯文本；平台调用在 platform_layer，失败语义不变。

    为什么由 Python 读而不是 JS：pywebview 没有接 `PermissionRequested`，
    `navigator.clipboard` 的权限与"安全上下文"都不确定（见「书名 / 作者输入框
    要能右键粘贴」一节的 spike 结论）。

    空剪贴板、里面只有图片或文件时返回 ""（**这不是失败**）；
    被别的程序占着、系统拒绝时抛 OSError，由调用方翻成人话。
    """
    return platform_layer.read_clipboard()




class JsApi:
    """渲染器桥的最小暴露面：只转发 UI 用到的方法，路径接口逐次授权。"""

    def __init__(self, api: Api) -> None:
        self._api = api

    def _allowed_file(self, path: Path) -> bool:
        return self._api._product_allowed(path)

    def _allowed_dir(self, path: Path) -> bool:
        return self._api._product_dir_allowed(path)

    def import_excerpt(self, path: str) -> dict:
        if not self._api._input_authorized(Path((path or "").strip().strip('"'))):
            return {"error": "这个文件没有经过原生选择或拖放授权"}
        return self._api.import_excerpt(path)

    def import_file(self, path: str) -> dict:
        if not self._api._input_authorized(Path((path or "").strip().strip('"'))):
            return {"job_id": "", "error": "这个文件没有经过原生选择或拖放授权"}
        return self._api.import_file(path)

    def pick_file(self) -> dict:
        result = self._api.pick_file()
        for path in result.get("paths", []):
            self._api._authorize_input(path)
        return result

    def open_file(self, path: str) -> dict:
        target = Path((path or "").strip())
        if not self._allowed_file(target):
            return {"error": "只能打开本次会话产生的文件"}
        return self._api.open_file(path)

    def reveal_in_explorer(self, path: str) -> dict:
        target = Path((path or "").strip())
        if not (self._allowed_file(target) or self._allowed_dir(target)):
            return {"error": "只能定位本次会话产生的目录或文件"}
        return self._api.reveal_in_explorer(path)

    def export_kf8(self, epub_path: str, out_path: str = "", *, file_version: int = 8) -> dict:
        src, dst = Path(epub_path), Path(out_path) if out_path else Path(epub_path).with_suffix(".azw3")
        if dst.suffix.lower() != ".azw3":
            return {"error": "AZW3 输出文件名必须以 .azw3 结尾"}
        if not self._allowed_file(src) or not self._allowed_dir(dst.parent):
            return {"error": "只能在本次会话的产物目录内转换 EPUB"}
        return self._api.export_kf8(epub_path, out_path, file_version=file_version)

    def job_poll(self, job_id: str) -> dict: return self._api.job_poll(job_id)
    def review(self, job_id: str) -> dict: return self._api.review(job_id)
    def review_more(self, job_id: str, key: str, offset: int = 0, count: int = REVIEW_PAGE) -> dict:
        return self._api.review_more(job_id, key, offset, count)
    def review_detail(self, job_id: str, key: str, index: int) -> dict:
        return self._api.review_detail(job_id, key, index)
    def apply_adjust(self, job_id: str, adjust: dict | None = None) -> dict:
        return self._api.apply_adjust(job_id, adjust)
    def force_import(self, job_id: str) -> dict: return self._api.force_import(job_id)
    def build_epub(self, job_id: str, meta: dict | None = None) -> dict:
        return self._api.build_epub(job_id, meta)
    def cancel(self, job_id: str) -> dict: return self._api.cancel(job_id)
    def discard(self, job_id: str) -> dict: return self._api.discard(job_id)
    def pick_cover(self, job_id: str) -> dict: return self._api.pick_cover(job_id)
    def preview_cover(self, job_id: str, opts: dict | None = None) -> dict:
        return self._api.preview_cover(job_id, opts)
    def pick_dir(self, current: str = "") -> dict: return self._api.pick_dir(current)
    def about_links(self) -> dict: return self._api.about_links()
    def paste_text(self) -> dict: return self._api.paste_text()
    def open_url(self, url: str) -> dict: return self._api.open_url(url)
    def app_info(self) -> dict: return self._api.app_info()
    def prefs_load(self) -> dict: return self._api.prefs_load()
    def prefs_save(self, patch: dict | None = None) -> dict: return self._api.prefs_save(patch)


def _dumps(data) -> str:
    """写报告用：ensure_ascii=False 让人能直接看，indent=2 便于 diff。"""
    import json

    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _modified_from(src: Path) -> str:
    """dcterms:modified 取**输入文件的修改时间**，不取当前时间。

    （docs/gui-design.md 的「数据契约与产物目录」一节里第 2 条硬约束）。

    这是"同样输入打两次得到同一份字节"的关键。取当前时间的话，同一个 TXT
    隔一秒打两次就是两个不同的包，任何"构建产物可复现"都无从谈起。

    与 cli.py 的 `_resolve_modified(None, src)` 同一口径，但这里不提供 "now"
    分支 —— GUI 不给"用当前时间"的开关（docs/gui-design.md 的「数据契约与产物目录」一节），界面上没有地方表达这个意图。
    """
    try:
        mtime = datetime.fromtimestamp(os.path.getmtime(src), tz=timezone.utc)
    except OSError:
        mtime = datetime.now(timezone.utc)
    return mtime.strftime("%Y-%m-%dT%H:%M:%SZ")


def _b64(data: bytes) -> str:
    """给 data_url 用。放模块级是因为 redact/预览两处都要，重复实现会漂。"""
    import base64

    return base64.b64encode(data).decode("ascii")


# 自选封面图的归一化上限（docs/gui-design.md 的「顺带补掉一个现存缺口」一节：对等 Calibre 的 maximum_cover_size）
COVER_MAX_W, COVER_MAX_H = 1650, 2200
# 归一化后统一存 JPEG：手机原图动辄 4000×3000，压到 1650×2200 的 PNG 反而更大
COVER_JPEG_QUALITY = 88


def _cover_preview(src, *, max_w: int = 700, max_h: int = 933) -> str:
    """把**已经落盘**的成品封面读成一张预览图（data_url）。

    完成页要给用户看一眼"这本书长什么样" —— 封面是这次交付里唯一一件看得见
    摸得着的东西，而它此刻就在产物目录里躺着。所以这里**只读**：不像
    _normalize_cover_image 那样顺手写一遍 JPEG 覆盖回去（那会把 PNG 换成
    JPEG，成品包的封面跟着变，同一个输入就不再逐字节可复现了）。

    读不出来就返回空串 —— 完成页会退化成"没有封面的那本书"的样子，
    而不是整页崩掉。封面读不出来这件事本身已经由 epub.py 报过告警。
    """
    if not src:
        return ""
    try:
        from PIL import Image, ImageOps
    except Exception:  # noqa: BLE001 - 没装 Pillow 时整块降级
        return ""
    path = Path(src)
    try:
        if not path.is_file():
            return ""
        import io

        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            # 带透明通道的 PNG 直接 convert("RGB") 会按黑底压平（与 docs/gui-design.md 的「硬性约束」一节同源）
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            prev = im.copy()      # copy 之后才能脱离 with 的上下文再写
            prev.thumbnail((max_w, max_h), Image.LANCZOS)
            buf = io.BytesIO()
            prev.save(buf, "JPEG", quality=84, optimize=True)
    except Exception:  # noqa: BLE001 - 一张封面读不出来不该影响完成页
        return ""
    return "data:image/jpeg;base64," + _b64(buf.getvalue())


def _normalize_cover_image(src: Path, target: Path, *, protect=()) -> str:
    """EXIF 方向归一 + 保比例缩放 + 重编码，返回 data_url 供界面预览。

    docs/gui-design.md 的「顺带补掉一个现存缺口」一节：`epub._load_cover` 完全没有缩放与 EXIF 处理，
    手机竖拍的图会原样进包
    （几十 MB），Orientation 不归一化时部分阅读器还会把封面横过来。这一层
    在**导入阶段**做一次，清洗/打包层仍然不引 Pillow，纯 CLI 行为不变。

    ★ PIL alpha 陷阱（与 docs/gui-design.md 的「硬性约束」一节同源）：带透明通道的 PNG 直接 convert("RGB")
      会按黑底压平，白底图变成黑底。这里先铺白底再贴上去。
    """
    try:
        from PIL import Image, ImageOps
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Pillow 不可用，读不了图片") from exc

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)      # 按 EXIF Orientation 摆正
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        # thumbnail 保比例，且它只在超限时缩 —— 比原图小的不会被放大
        im.thumbnail((COVER_MAX_W, COVER_MAX_H), Image.LANCZOS)
        import io
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=COVER_JPEG_QUALITY, optimize=True)
        atomic_write(target, buf.getvalue(), inputs=(src, *tuple(protect)))

    # 预览用缩略图：1650×2200 的 JPEG 直接 base64 进 data_url 有好几 MB，
    # WebView 塞得下但界面会明显卡一下。预览 480 宽足够。
    import io
    with Image.open(io.BytesIO(buf.getvalue())) as im:
        prev = im.copy()
        prev.thumbnail((480, 640), Image.LANCZOS)
        preview = io.BytesIO()
        prev.save(preview, "JPEG", quality=82, optimize=True)
    return "data:image/jpeg;base64," + _b64(preview.getvalue())

