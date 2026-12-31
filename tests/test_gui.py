"""GUI 层的单元测试：不依赖 webview 窗口，只测纯数据的那部分。

`gui/api.py` 里真正需要窗口的只有 pick_file / pick_cover / preview_cover，
其余（safe_name、_summary、_book_meta、复核页的五类分组/分页/点开看原文、
apply_adjust 的形状校验）都能在无窗口环境下直接跑 —— 这几处正是最容易悄悄
改坏的地方，所以必须有用例钉住。

跑法：`python tests/test_gui.py`（`pytest` 收集不到这些用例，只能直跑）。
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# **整份用例一律不许写进用户真实的 %LOCALAPPDATA%\huoban\**。
# 0.4.0 起中间态落到 `%LOCALAPPDATA%\huoban\work\<书标识>\`（gui/workdir.py），
# 而很多用例直接调 `Api()._run_import(...)`，会真的建出 work 目录 ——
# 实测踩过：跑一遍 test_gui 就在用户目录里留下 40 多个 work 子目录。
# 所以在**导入 gui.api 之前**把 work 根整根换到临时目录，全文件天然隔离；
# 个别用例仍可临时覆盖（它们会自己还原）。
_WORK_SANDBOX = Path(tempfile.mkdtemp(prefix="t2e-test-work-"))
os.environ["HUOBAN_WORK_ROOT"] = str(_WORK_SANDBOX)
# 偏好同理：0.4.0 起构建会按偏好取「只留成书」等五项，读真实 `prefs.json`
# 会让用例结果取决于本机用户点过什么（`single_file` 被关掉时，中间态会复制
# 进产物目录，「只有成品」那条就红了）。同样整根换到临时目录。
os.environ["HUOBAN_PREFS_PATH"] = str(_WORK_SANDBOX / "prefs" / "prefs.json")

from gui import api as gapi  # noqa: E402
from gui.api import (  # noqa: E402
    _ALERT_BRIEF,
    REVIEW_PAGE,
    Api,
    InputError,
    Job,
    Session,
    _book_glyphs,
    _book_meta,
    _detail,
    _detail_chap,
    _groups_of,
    _review_payload,
    _rows_chap,
    safe_name,
)
from huoban.clean import clean_text  # noqa: E402
from huoban.writes import WriteConflict  # noqa: E402

# 一份"什么都有"的假数据：整行广告 + 目录条目 + 碎行合并 + 行内广告。
SAMPLE = """目录

第一章　启程　……　1
第二章　归途　……　9
第三章　重逢　……　21

第一章　启程

正文一段。

天才一秒记住本站

正文二段没有句号
接上去的后半句

第二章　归途

正文三段。

第三章　重逢

正文四段。
"""


def _report(text: str = SAMPLE, *, adjust: dict | None = None) -> dict:
    return clean_text(text, source="假书.txt", adjust=adjust).report


# ---------- safe_name ----------


def case_safe_name_keeps_chinese_and_spaces():
    """产物目录是给人看的：中文、空格、括号一律保留，只换真正非法的字符。"""
    assert safe_name("书E") == "书E"
    assert safe_name("The Great Gatsby") == "The Great Gatsby"
    assert safe_name("第一卷（上）") == "第一卷（上）"


def case_safe_name_replaces_illegal_chars():
    """Windows 文件名里不能出现 / : * ? " < > |，书名从正文里猜，可能带这些。"""
    assert safe_name('书名:副标题/其一*问号?"尖括号"') == "书名_副标题_其一_问号__尖括号_"


def case_safe_name_handles_reserved_names():
    """CON/PRN/NUL 这类保留名当目录名会直接失败，加下划线绕开。"""
    assert safe_name("CON") == "CON_"
    assert safe_name("con") == "con_"
    assert safe_name("com1") == "com1_"
    assert safe_name("COM0") == "COM0"   # 只有 1-9 是保留名，COM0 不是


def case_safe_name_empty_falls_back():
    """书名可能是空的（正文里猜不到、文件名也没有），要有兜底。"""
    assert safe_name("") == "未命名"
    assert safe_name("   ") == "未命名"
    assert safe_name("...") == "未命名"
    assert safe_name("", fallback="书") == "书"


def case_safe_name_truncates_long_title():
    """超长书名会让路径超 Windows 限制，截到 80 字符。"""
    long = "书" * 200
    out = safe_name(long)
    assert len(out) == 80, len(out)


# ---------- _book_meta ----------


def case_book_meta_paragraphs_match_epub_side():
    """④ 与 ⑤ 两页的「段」必须是同一个口径。

    实测踩过：④ 显示 24 段、⑤ 显示 14 段，用户以为丢了内容。原因是
    model.stats 数段落对象（含空行占位段），epub 那边只数写进 XHTML 的
    <p>，空行折叠成 <div class="sep"> 不计。两处都必须用 model.stats。
    """
    result = clean_text(SAMPLE, source="假书.txt")
    meta = _book_meta(result.book)
    assert meta["chapters"] == len(result.book.chapters), meta
    # 与 model.stats 同源：自己再算一遍比对
    from huoban.model import stats as real_stats

    assert meta["paragraphs"] == real_stats(result.book)["paragraphs"], meta
    assert meta["title"], "书名不该为空（clean.py 会从正文或文件名猜）"
    assert meta["language"] == "zh-CN"


def case_book_meta_title_can_be_edited_by_user():
    """④ 页的书名是**预填值**，不是事实 —— 用户改了要能生效。"""
    result = clean_text(SAMPLE, source="假书.txt")
    before = result.book.title
    result.book.title = "我自己起的名字"
    meta = _book_meta(result.book)
    assert meta["title"] == "我自己起的名字"
    assert before != meta["title"]


# ---------- 复核页数据（五类分组 / 分页 / 点开看原文） ----------


def _session_for(text: str = SAMPLE, *, adjust: dict | None = None, name: str = "假书.txt"):
    """造一个只够复核页用的会话。

    `_source_lines` 要真去读原文（行号是原文行号，清洗后的文本里删掉的行已经
    不在），所以这里把同一份文本落成临时文件，保证两边行号对得上。
    """
    import tempfile

    td = tempfile.mkdtemp()
    src = Path(td) / name
    src.write_text(text, encoding="utf-8")
    return Session(source=src, result=clean_text(text, source=name, adjust=adjust), adjust=adjust)


def _group(payload: dict, key: str) -> dict:
    return next(g for g in payload["groups"] if g["key"] == key)


def _review_plugin_font_fixture(tmp: Path, chars: str):
    """用 fontTools 造一份小 TTF 并导入内部字体插件（测试隔离在 tmp）。"""
    from huoban.plugins import fonts as plugin_fonts
    path = tmp / "review-font.ttf"
    try:
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.ttGlyphPen import TTGlyphPen

        all_chars = sorted(set(chars) | {chr(c) for c in range(0x20, 0x7F)} | {"\u3000"})
        names = [f"u{ord(c):04x}" for c in all_chars]
        fb = FontBuilder(1000, isTTF=True)
        fb.setupGlyphOrder([".notdef"] + names)
        fb.setupCharacterMap({ord(c): name for c, name in zip(all_chars, names, strict=True)})
        glyphs = {}
        for name in [".notdef"] + names:
            pen = TTGlyphPen(None)
            pen.moveTo((50, 0)); pen.lineTo((50, 700))
            pen.lineTo((450, 700)); pen.lineTo((450, 0)); pen.closePath()
            glyphs[name] = pen.glyph()
        fb.setupGlyf(glyphs)
        fb.setupHorizontalMetrics({n: (500, 0) for n in [".notdef"] + names})
        fb.setupHorizontalHeader(ascent=800, descent=-200)
        fb.setupNameTable({"familyName": "GuiReview", "styleName": "Regular",
                           "uniqueFontIdentifier": "GuiReview-Regular",
                           "fullName": "GuiReview Regular", "psName": "GuiReview-Regular",
                           "version": "Version 1.0"})
        fb.setupOS2(sTypoAscender=800, sTypoDescender=-200,
                    usWinAscent=800, usWinDescent=200, fsType=0)
        fb.setupPost()
        fb.save(path)
        plugin_fonts.import_font("body", path, base_dir=tmp / "plugin")
    except Exception as exc:  # noqa: BLE001 - 没 fontTools 就用不了 5 组分支
        raise AssertionError(f"生成复核字体失败：{exc}") from exc


def case_review_groups_cover_five_kinds():
    """0.7.0：没选字体时复核只有 4 组；有可读 body 选择时才追加缺字组。"""
    payload = _review_payload(_session_for())
    keys = [g["key"] for g in payload["groups"]]
    assert keys == ["del", "merge", "chap", "tree"], keys
    for g in payload["groups"]:
        for name in ("name", "unit", "act", "hint", "num", "rows", "note", "more"):
            assert name in g, (name, g["key"])
        assert isinstance(g["num"], int) and g["num"] >= 0, g
        assert isinstance(g["rows"], list), g
    assert [g["key"] for g in payload["groups"] if g["act"]] == ["del", "merge"]
    assert payload["name"], "复核页顶部要显示书名"

    saved_env = os.environ.get("HUOBAN_FONT_PLUGIN_DIR")
    td = tempfile.TemporaryDirectory(prefix="t2e-review-font-")
    try:
        tmp = Path(td.name)
        _review_plugin_font_fixture(tmp, SAMPLE + "第一章 开始只有一段正文清清楚楚")
        os.environ["HUOBAN_FONT_PLUGIN_DIR"] = str(tmp / "plugin")
        payload5 = _review_payload(_session_for())
        keys5 = [g["key"] for g in payload5["groups"]]
        assert keys5 == ["del", "merge", "chap", "tree", "font"], keys5
        assert isinstance(_group(payload5, "font")["note"], str)
        # 受管副本损坏 → 退回 4 组且不挡复核
        for copy in (tmp / "plugin" / "files").iterdir():
            copy.write_bytes(b"broken" * 10)
        payload4 = _review_payload(_session_for())
        assert [g["key"] for g in payload4["groups"]] == ["del", "merge", "chap", "tree"]
    finally:
        if saved_env is None:
            os.environ.pop("HUOBAN_FONT_PLUGIN_DIR", None)
        else:
            os.environ["HUOBAN_FONT_PLUGIN_DIR"] = saved_env
        td.cleanup()


def case_review_rows_carry_line_and_tag():
    """删除行要有行号（能回本地核对）与类目（广告 / 目录）。"""
    rows = _group(_review_payload(_session_for()), "del")["rows"]
    assert rows, "这份假数据里应当有整行广告/目录被删"
    for row in rows:
        assert isinstance(row["ln"], int) and row["ln"] > 0, row
        assert row["tag"] in ("广告", "目录"), row
        assert isinstance(row["kept"], bool), row
    tags = {r["tag"] for r in rows}
    assert "toc" not in tags
    assert "广告" in tags and "目录" in tags, tags


def case_review_rows_are_brief():
    """列表行只送 60 字摘要 —— 两千条删除每条都带全文，JSON 会到几十 MB。

    全文按需取（`review_detail`），一次一条。
    """
    for g in _review_payload(_session_for())["groups"]:
        for row in g["rows"]:
            assert len(row["tx"]) <= 61, (g["key"], row["tx"])


def case_review_delete_detail_shows_context():
    """点开一条删除：左栏是原文（那一行带删除线），右栏是去掉它之后的样子。

    这就是决定25 的形态 —— 两栏对照本身说明一切，不需要一句"删掉 1 行，
    前后文不动"。
    """
    s = _session_for()
    rows = _group(_review_payload(s), "del")["rows"]
    detail = _detail(s, "del", 0)
    assert detail["lcap"] == "原文" and detail["rcap"] == "删除后", detail
    gone = [p for p in detail["left"] if p.get("cls") == "gone"]
    assert len(gone) == 1, detail
    assert gone[0]["ln"] == rows[0]["ln"], detail
    # 那一行的字必须是原文里真有的一行（不是摘要、不是形状描述）
    originals = [ln.strip() for ln in SAMPLE.splitlines()]
    assert gone[0]["t"] in originals, gone[0]["t"]
    assert len(detail["right"]) == len(detail["left"]) - 1, detail


def case_review_merge_rows_and_detail():
    """合并处：行号区间、拼接点、以及"左边几行、右边一段"的对照。"""
    s = _session_for()
    rows = _group(_review_payload(s), "merge")["rows"]
    assert rows, "这份假数据里应当有碎行合并"
    row = rows[0]
    assert row["ln2"] >= row["ln"], row
    assert row["cut"] == row["ln2"], row
    assert row["tag"].startswith("并 "), row
    detail = _detail(s, "merge", 0)
    assert detail["rcap"] == "合并后", detail
    assert len(detail["left"]) >= 2, detail
    assert all(isinstance(p.get("ln"), int) for p in detail["left"]), detail
    assert detail["right"] and detail["right"][0]["t"], detail


def case_review_merge_is_full_not_sample():
    """决定29：合并明细全量记录，不再只留 8 条样例。

    这条用例故意造 12 处合并 —— 超过旧的 SAMPLE_LIMIT（8），
    只要还截断就必然失败。
    """
    text = (
        "第一章　起\n\n"
        + "".join(f"第 {i} 句没写完\n接上后半句\n\n" for i in range(12))
        + "第二章　终\n\n最后一段。\n"
    )
    s = _session_for(text)
    assert len(s.result.merges) >= 12, len(s.result.merges)
    g = _group(_review_payload(s), "merge")
    assert g["num"] == len(s.result.merges), (g["num"], len(s.result.merges))


def case_review_marks_kept_from_adjust():
    """重跑之后勾选态要画回去：保护过的行带 kept，不是每次从零开始。"""
    base = _session_for()
    ln = _group(_review_payload(base), "del")["rows"][0]["ln"]
    again = _session_for(adjust={"protect_lines": [ln]})
    rows = _group(_review_payload(again), "del")["rows"]
    hit = [r for r in rows if r["ln"] == ln]
    assert hit and hit[0]["kept"] is True, (ln, hit)


def case_review_marks_break_from_adjust():
    """合并处的「别并」同理：勾过的那一处 brk 为真。"""
    base = _session_for()
    cut = _group(_review_payload(base), "merge")["rows"][0]["cut"]
    again = _session_for(adjust={"merge_breaks": [cut]})
    rows = _group(_review_payload(again), "merge")["rows"]
    hit = [r for r in rows if r["cut"] == cut]
    # 断开之后那一处已经不合并了，但它必须还在清单里 —— 否则「别并」是单向门，
    # 用户没法把勾取消掉。合成行带着 brk=True 与「已断开」的类目。
    assert hit and hit[0]["brk"] is True, (cut, hit)
    assert hit[0]["tag"] == "已断开", hit[0]


def case_review_paginates_and_more():
    """决定27：滚到底再要下一批，不是一次把三千条塞进 DOM。"""
    text = (
        "第一章　起\n\n"
        + "\n\n".join(
            f"正文第 {i} 段，带句号收尾。\n\n天才一秒记住本站 https://example.com/{i}"
            for i in range(1, 101)
        )
        + "\n\n第二章　终\n\n最后一段。\n"
    )
    api = Api()
    api._sessions["j1"] = _session_for(text)
    g = _group(api.review("j1"), "del")
    assert g["num"] == 100, g["num"]
    assert len(g["rows"]) == REVIEW_PAGE, len(g["rows"])
    assert g["more"] is True
    more = api.review_more("j1", "del", offset=REVIEW_PAGE)
    assert more["rows"], more
    assert more["rows"][0]["ln"] > g["rows"][-1]["ln"], more
    assert more["more"] is True
    assert api.review_more("j1", "del", offset=500)["more"] is False


def case_review_detail_out_of_range_is_error():
    """行号越界、类目不存在都要返回 error，不能让界面拿到半截数据。"""
    api = Api()
    api._sessions["j1"] = _session_for()
    assert api.review_detail("j1", "del", 99999)["error"]
    assert api.review_detail("j1", "nope", 0)["error"]
    assert api.review_more("j1", "nope")["rows"] == []


def case_review_empty_book_has_no_rows():
    """干净的书：四类都在（无字体选择），列表给空数组而不是缺字段。"""
    payload = _review_payload(_session_for("第一章　起\n\n只有一段正文，干干净净。\n"))
    assert _group(payload, "del")["rows"] == []
    assert _group(payload, "merge")["rows"] == []
    assert _group(payload, "del")["num"] == 0
    assert "font" not in [g["key"] for g in payload["groups"]]


def case_chapter_rows_groups_volumes_no_false_alerts():
    """多卷书：每卷章号从 1 重新开始，不能报一堆假「编号倒退/重复/空章」。

    回归用例（试用反馈，见附图1）：五卷、每卷三章、卷容器本身 0 段，
    旧 _chapter_rows 把全书章节当一条线比较，一次报出 12 条假警报（5 空章
    + 2 编号重复 + 5 编号倒退）。编号比较必须复用 model.chapter_groups()
    按卷分组，且 level=2 卷容器不报"空章"。
    """
    from gui.api import _chapter_rows
    from huoban.model import Book, Chapter, Paragraph

    chapters = []
    for v in range(1, 6):
        chapters.append(Chapter(title=f"第{v}卷", number=v, level=2, paragraphs=[]))
        for c in range(1, 4):
            chapters.append(Chapter(title=f"第{c}章", number=c, level=1,
                                    paragraphs=[Paragraph(text="正文。")]))
    rows = _chapter_rows(Book(title="多卷书", chapters=chapters))
    assert rows == [], f"多卷书不该有假警报：{[(r['tag'], r['tx']) for r in rows]}"

    # 同一组里真重复、真倒退仍要报出来 —— 修假警报不能把真问题一起吞掉。
    broken = [
        Chapter(title="第一章", number=1, level=1, paragraphs=[Paragraph(text="正文。")]),
        Chapter(title="第一章", number=1, level=1, paragraphs=[Paragraph(text="正文。")]),
        Chapter(title="第0章", number=0, level=1, paragraphs=[Paragraph(text="正文。")]),
    ]
    codes = {r["code"] for r in _chapter_rows(Book(title="错书", chapters=broken))}
    assert "number_dup" in codes and "number_decrease" in codes, codes


def case_chapter_rows_five_keys_and_idx_roundtrip():
    """章节树每一行带五键，idx 是章节下标，_detail_tree 能按 idx 回查到原章。

    回归用例（第五轮只读 review C3）：_chapter_rows 重写了 add() 与排序，
    得锁住行结构没变、idx 没被排序换掉、level=2 卷容器不报"空章"。
    """
    from types import SimpleNamespace

    from gui.api import _chapter_rows, _detail_tree
    from huoban.model import Book, Chapter, Paragraph

    book = Book(title="错书", chapters=[
        Chapter(title="", number=5, level=1, paragraphs=[Paragraph(text="正文。")]),
        Chapter(title="有标题", number=6, level=1, paragraphs=[]),
    ])
    rows = _chapter_rows(book)
    assert rows, rows
    by_code = {}
    for r in rows:
        assert set(r) == {"ln", "idx", "code", "tx", "tag"}, r
        assert 0 <= r["idx"] < len(book.chapters), r
        by_code[r["code"]] = r
    # 无标题在第 0 章、0 段在第 1 章，idx 指的是产生该条的那一个章。
    assert by_code["empty_title"]["idx"] == 0, by_code
    assert by_code["chapter_empty"]["idx"] == 1, by_code
    session = SimpleNamespace(result=SimpleNamespace(book=book))
    detail = _detail_tree(session, by_code["chapter_empty"])
    assert "有标题 · 0 段" in [x["t"] for x in detail["left"]], detail
    assert detail["ro"] is True, detail

    # level=2 卷容器 0 段不报空章；同一份书里 level=1 的真空章仍报。
    vol_book = Book(title="卷书", chapters=[
        Chapter(title="第一卷", number=1, level=2, paragraphs=[]),
        Chapter(title="第一章", number=1, level=1, paragraphs=[]),
    ])
    vol_rows = _chapter_rows(vol_book)
    assert any(r["code"] == "chapter_empty" and r["idx"] == 1 for r in vol_rows), vol_rows
    assert not any(r["code"] == "chapter_empty" and r["idx"] == 0 for r in vol_rows), vol_rows


def case_review_groups_are_cached_per_result():
    """分组清单挂在会话上缓存；重跑换了 result 就要重算。"""
    s = _session_for()
    first = _groups_of(s)
    assert _groups_of(s) is first, "同一个 result 不该重算"
    s.result = clean_text(SAMPLE, source="假书.txt", adjust={"protect_lines": [5]})
    assert _groups_of(s) is not first, "换了 result 必须重算"


# ---------- apply_adjust 的形状校验 ----------


def case_apply_adjust_rejects_bad_shape_without_job():
    """结构错必须当场返回 error，不能起一个注定失败的 job。

    `_parse_adjust` 的 ValueError 是"你的请求本身不对"，界面要立刻看到；
    行号数据错（越界等）才走"忽略并记账"。
    """
    api = Api()
    # 没有会话时先给"会话不在"的错，不会崩
    assert api.apply_adjust("nope", {})["error"]
    assert api.review("nope")["error"]


def case_api_has_underscore_window():
    """窗口引用必须是下划线私有 —— 否则 pywebview 会递归遍历整个 COM 树。

    实测踩过：公开的 self.window 会让它去钻
    Window → native → AccessibilityObject，日志刷几百行 recursion。
    """
    api = Api()
    assert hasattr(api, "_window"), "必须有 _window"
    assert not hasattr(api, "window"), "绝不能有公开的 window 属性"


def case_app_info_reports_azw3_availability():
    """`app_info` 要如实说这台机器能不能导 AZW3 —— 界面据此决定置灰与否。

    没装 Calibre 的机器上，让人勾了再失败，比一开始就说清楚差得多。
    这里只断言类型与它跟 `azw3.available()` 一致，不断言具体真假
    （装没装是机器的事，不是代码的事）。
    """
    from huoban.azw3 import available as azw3_available

    info = Api().app_info()
    assert isinstance(info.get("azw3"), bool), "azw3 必须是 bool"
    assert info["azw3"] == (azw3_available() is not None)
    assert isinstance(info.get("version"), str)
    assert isinstance(info.get("max_input_mb"), int)


def case_app_info_carries_the_azw3_tick_initial_state():
    """④ 页那个勾的**初值与可否取消**必须由后端给，界面不许自己按 format 猜。

    背景（2026-11-26 开发者定，甲方案 + 设计那四条）：偏好是「只出 AZW3」时，
    那个勾要**显示为已勾且不可取消**；偏好是「EPUB+AZW3」时它**默认勾上但可取消**；
    偏好是「EPUB」时默认不勾。

    为什么放在 `app_info` 里：这是启动时调一次、且本来就是「这台机器/这套设置
    是什么状态」的接口。界面拿到 `{checked, locked}` 直接置初值即可 ——
    否则它得在 ui.html 里把三档规则再写一遍，那就是规则两处实现。

    `locked` 的语义**只表示「已定但归偏好页管」**，与「这台机器没装 Calibre」
    是两回事：后者仍由 `azw3`（能力）那个键表达，界面按老办法置灰。
    """
    old = os.environ.get("HUOBAN_PREFS_PATH")
    with tempfile.TemporaryDirectory() as td:
        try:
            p = Path(td) / "prefs.json"
            p.write_text(json.dumps({"version": 1, "format": "azw3"}), encoding="utf-8")
            os.environ["HUOBAN_PREFS_PATH"] = str(p)
            info = Api().app_info()
            assert info.get("azw3_tick") == {"checked": True, "locked": True}, info

            p.write_text(json.dumps({"version": 1, "format": "epub+azw3"}), encoding="utf-8")
            info = Api().app_info()
            assert info.get("azw3_tick") == {"checked": True, "locked": False}, info

            p.write_text(json.dumps({"version": 1, "format": "epub"}), encoding="utf-8")
            info = Api().app_info()
            assert info.get("azw3_tick") == {"checked": False, "locked": False}, info
        finally:
            if old is None:
                os.environ.pop("HUOBAN_PREFS_PATH", None)
            else:
                os.environ["HUOBAN_PREFS_PATH"] = old


def case_azw3_tick_stays_locked_even_without_calibre():
    """「已定但归偏好页管」与「这台机器没这能力」两个事实**分开表达**。

    设计定的边界：两者同时出现时**以能力缺失为准**（界面照老办法置灰 + 说明原因）。
    但后端不能因此把 `locked` 抹成 False —— 那会让界面在装了 Calibre 的机器上
    也丢掉「不可取消」这条信息。两个键各说各的，取舍交给界面那一层。
    """
    import huoban.azw3 as azw3_mod

    real = azw3_mod.available
    old = os.environ.get("HUOBAN_PREFS_PATH")
    try:
        azw3_mod.available = lambda: None  # 假装这台机器没有 Calibre
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "prefs.json"
            p.write_text(json.dumps({"version": 1, "format": "azw3"}), encoding="utf-8")
            os.environ["HUOBAN_PREFS_PATH"] = str(p)
            info = Api().app_info()
            assert info["azw3"] is False, "能力缺失必须如实说 False"
            assert info["azw3_tick"] == {"checked": True, "locked": True}, info
    finally:
        azw3_mod.available = real
        if old is None:
            os.environ.pop("HUOBAN_PREFS_PATH", None)
        else:
            os.environ["HUOBAN_PREFS_PATH"] = old


def case_azw3_tick_never_carries_a_disabled_flag():
    """`azw3_tick` 里**不许**出现 `disabled` 这类字段（设计定的实现口径）。

    设计实测过：Chromium 原生 `disabled` 会把已勾的框渲染成灰底白勾
    （最深像素 `#1B1D1E` → `#CBC9C5`），看着像**没勾上**，意思正好说反。
    所以 ④ 页那个勾的「不可取消」只能靠 `locked` + 界面吃点击实现。

    这条是静态闸：返回体里一旦冒出一个 `disabled` 键，天知道界面会不会顺着用。
    能力缺失那一维走 `app_info()["azw3"]`，不往这个结构里塞。
    """
    old = os.environ.get("HUOBAN_PREFS_PATH")
    try:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "prefs.json"
            p.write_text(json.dumps({"version": 1, "format": "azw3"}), encoding="utf-8")
            os.environ["HUOBAN_PREFS_PATH"] = str(p)
            tick = Api().app_info()["azw3_tick"]
            assert set(tick) == {"checked", "locked"}, f"多出来的键：{sorted(tick)}"
    finally:
        if old is None:
            os.environ.pop("HUOBAN_PREFS_PATH", None)
        else:
            os.environ["HUOBAN_PREFS_PATH"] = old


def case_import_summary_is_not_a_clean_bill():
    """导入的书不能套清洗那张账单 —— 否则界面会显示"清洗跑了但什么都没删"。

    `_import_summary` 的 dropped/fixed/merged 全给空 dict，而不是一堆 0：
    一堆 0 是假信息（用户会以为 cleaners 干活了但一无所获），空 dict 配上
    kind="epub" 才让前端知道"这条入口压根没有这张账单"。
    """
    from gui.api import _import_summary
    from huoban.model import Book, Chapter, Paragraph

    book = Book(
        title="导入的书",
        author="某人",
        encoding="utf-8",
        source="x.epub",
        front_matter=[Paragraph(text="前言一段")],
        chapters=[Chapter(title="第一章", level=1, paragraphs=[Paragraph(text="正文")])],
        tail_matter=[],
    )
    report = {
        "epub_version": "2.0",
        "nav_entries": 5,
        "chapters": 1,
        "volumes": 0,
        "merged_groups": 0,
        "merged_pieces": 3,
        "front_matter_entries": 1,
        "toc_dropped": 0,
        "continuation_docs": 0,
        "empty_chapters": 0,
        "images_kept": 2,
        "images_decorative": ["decor.png"],
        "images_orphan": [],
        "cover": "cover.jpg",
        "fonts": 1,
        "warnings": [],
    }
    out = _import_summary(report, book, outdir=Path("X:/tmp/书_gui"))

    assert out["kind"] == "epub", "kind 必须标成 epub，前端靠它分支"
    assert out["dropped"] == {} and out["fixed"] == {} and out["merged"] == {}, (
        "导入这条路没有删除/改写/合并的账单，必须是空 dict 而不是一堆 0"
    )
    assert out["adjust"] == {}
    assert out["stats"]["chapters"] == 1
    # 导入没有 clean-report.md，报告是 report.json
    assert out["report_path"].endswith("report.json")
    assert out["import"]["images_kept"] == 2
    assert out["import"]["merged_pieces"] == 3, "分片总数要如实带出来（前端另有措辞）"


def case_import_summary_never_leaks_image_names():
    """导入账单只给计数，不给图片文件名 —— 那些名字来自原书，没必要送进界面。"""
    from gui.api import _import_summary
    from huoban.model import Book

    book = Book(title="t", author="", encoding="utf-8", source="x.epub",
                front_matter=[], chapters=[], tail_matter=[])
    report = {
        "epub_version": "3.0", "nav_entries": 0, "chapters": 0, "volumes": 0,
        "merged_groups": 0, "merged_pieces": 0, "front_matter_entries": 0,
        "toc_dropped": 0, "continuation_docs": 0, "empty_chapters": 0,
        "images_kept": 1,
        "images_kept_origin": ["SECRET-IMAGE-NAME.png"],
        "images_decorative": ["SECRET-DECOR.png"],
        "images_orphan": ["SECRET-ORPHAN.png"],
        "cover": "SECRET-COVER.jpg", "fonts": 0, "warnings": [],
    }
    out = _import_summary(report, book, outdir=Path("X:/tmp/t_gui"))
    blob = json.dumps(out, ensure_ascii=False)
    assert "SECRET" not in blob, f"图片文件名不该进界面载荷：{blob[:200]}"
    assert out["import"]["images_kept"] == 1
    # cover 也只给布尔，不给文件名
    assert out["import"]["cover"] is True


def case_import_summary_carries_source_size():
    """载荷要带源文件字节数 —— ② 页第一行要显示"EPUB 2.0 · 20 MB"。

    导入这条路的 size_bytes 不是清洗输入的行数统计，得单独填源文件大小；
    漏了就会显示 "0 B"（第一版就是这样）。
    """
    from gui.api import _import_summary
    from huoban.model import Book

    book = Book(title="t", author="", encoding="utf-8", source="x.epub",
                front_matter=[], chapters=[], tail_matter=[])
    out = _import_summary({"epub_version": "2.0"}, book, outdir=Path("X:/tmp/t_gui"))
    assert out["size_bytes"] == 0, "占位必须是 0，由调用方填真实值"
    assert out["lines"] == {"total": 0, "nonblank": 0}
    assert out["encoding"]["confidence"] == 0.0, "导入没有编码置信度这回事"


def case_pick_file_offers_epub_too():
    """「选文件」的对话框必须同时认 TXT 与 EPUB（review #4 的 S6）。

    后端早就支持拖 .epub（docs/gui-design.md 的「EPUB 导入」一节），但对话框的 file_types 只写了 txt ——
    用户点"也可以点这里选文件"时看到的是被筛过的列表，.epub 是灰的。
    用一个假窗口接住调用参数就能验，不用真开窗。
    """
    from gui.api import Api

    seen = {}

    class _FakeWindow:
        def create_file_dialog(self, **kwargs):
            seen.update(kwargs)
            return []          # 用户点了取消

    api = Api()
    api._window = _FakeWindow()
    out = api.pick_file()
    assert out["paths"] == [], "取消时应该返回空列表"
    types = " ".join(seen.get("file_types") or ())
    assert ".epub" in types, f"对话框的类型过滤漏了 .epub：{types}"
    assert ".txt" in types, f"对话框的类型过滤漏了 .txt：{types}"


def _tmp_root(tag: str) -> Path:
    """每次调用一个新目录（本项目禁删，所以绝不重用固定路径）。

    踩过：探针复用 `tmp/m1` 之后，上一轮留下的 `同名_gui` 被当成"本轮缺陷"，
    M1 三个名字变成 (2)/(3)/(4)、M3 直接假红。用例也一样要避开。
    """
    import tempfile

    return Path(tempfile.mkdtemp(prefix=f"t2e-{tag}-"))


@contextlib.contextmanager
def _prefs_for(**values):
    """临时改偏好（单条用例用），退出时原样还原。

    `single_file` 默认是开的：「只留成书」勾上时成品直接落源文件目录、不建
    `<书名>_gui`。要测 `_gui` 那条老路的用例必须显式关掉它，不能靠
    「本机/上一条用例没设过」这种运气。
    """
    from gui import prefs as prefs_mod

    path = Path(os.environ["HUOBAN_PREFS_PATH"])
    backup = path.read_bytes() if path.is_file() else None
    try:
        prefs_mod.save(values, path)
        yield
    finally:
        if backup is None:
            try:
                path.unlink()
            except OSError:
                pass
        else:
            path.write_bytes(backup)


def case_import_outdir_reuses_only_same_source():
    """TXT 入口的目录归属：同源重导复用，异源撞名另起（review #5 的 1）。

    两种情形在磁盘上长得一模一样（同名目录、都有 book.json），只能靠
    book.json 里记的 source 区分：
      - 同一个输入再来一次（改了源文件再拖一遍）→ 该复用，不该增生 `(2)`；
      - 两本不同的书解析出同一个书名 → 必须另起，否则上一本的
        book.json / report.json 被默默覆写（实测复现过）。
    """
    from gui.api import _import_outdir

    root = _tmp_root("owner")
    a = root / "vol1.txt"
    b = root / "vol2.txt"
    a.write_text("《同本书》\n", encoding="utf-8")
    b.write_text("《同本书》\n", encoding="utf-8")

    first = _import_outdir(a, "同本书")
    assert first.name == "同本书_gui", first.name
    first.mkdir()
    # 造一份"属于 a"的 book.json（save_book 写的就是这个字段）
    (first / "book.json").write_text(
        json.dumps({"source": str(a)}, ensure_ascii=False), encoding="utf-8",
    )

    again = _import_outdir(a, "同本书")
    assert again == first, f"同一输入重导该复用 {first.name}，却给了 {again.name}"

    other = _import_outdir(b, "同本书")
    assert other != first, "不同输入撞名还复用，会覆写上一本的产物"
    assert other.name == "同本书 (2)_gui", other.name


def case_import_outdir_third_source_skips_occupied():
    """第三次换一个源来撞名，要跳过已被占的 `(2)`，而不是永远落在 `(2)` 上。"""
    from gui.api import _import_outdir

    root = _tmp_root("owner3")
    srcs = []
    for i in range(3):
        p = root / f"v{i}.txt"
        p.write_text("《同本书》\n", encoding="utf-8")
        srcs.append(p)

    dirs = []
    for p in srcs:
        d = _import_outdir(p, "同本书")
        assert not d.exists() or d.name == dirs[-1].name if dirs else True
        d.mkdir()
        (d / "book.json").write_text(
            json.dumps({"source": str(p)}, ensure_ascii=False), encoding="utf-8",
        )
        dirs.append(d)
    names = [d.name for d in dirs]
    assert names == ["同本书_gui", "同本书 (2)_gui", "同本书 (3)_gui"], names

    # 回头再导第一个源：应当回到它自己的 `同本书_gui`
    back = _import_outdir(srcs[0], "同本书")
    assert back.name == "同本书_gui", back.name


def case_import_outdir_finds_own_numbered_dir():
    """自己的目录被挤到 `(2)`，再导一次要回到 `(2)`，不能一路增生。

    这是"序号里也要查归属"的唯一触发路径：
      B 先导 → `同本书_gui` 归 B；A 再导 → `同本书 (2)_gui` 归 A；
      A 又导一次 → 基名归 B（不是我的），必须顺着序号找到归 A 的那个。
    不查序号候选的归属就会给出 `(3)`，每导一次多一个空目录。
    """
    from gui.api import _import_outdir

    root = _tmp_root("ownernum")
    a = root / "a.txt"
    b = root / "b.txt"
    for p in (a, b):
        p.write_text("《同本书》\n", encoding="utf-8")

    def take(src: Path) -> Path:
        d = _import_outdir(src, "同本书")
        d.mkdir()
        (d / "book.json").write_text(
            json.dumps({"source": str(src)}, ensure_ascii=False), encoding="utf-8",
        )
        return d

    db = take(b)
    da = take(a)
    assert db.name == "同本书_gui", db.name
    assert da.name == "同本书 (2)_gui", da.name

    again = _import_outdir(a, "同本书")
    assert again.name == "同本书 (2)_gui", f"该回到自己的 (2)，却给了 {again.name}"


def case_import_outdir_treats_broken_book_json_as_taken():
    """book.json 坏了 / 没有 source 时，当成"别人的目录"，宁可另起也不覆写。"""
    from gui.api import _import_outdir

    root = _tmp_root("ownerbad")
    src = root / "vol1.txt"
    src.write_text("《同本书》\n", encoding="utf-8")

    occupied = root / "同本书_gui"
    occupied.mkdir()
    (occupied / "book.json").write_text("{ 这不是 JSON", encoding="utf-8")

    got = _import_outdir(src, "同本书")
    assert got.name == "同本书 (2)_gui", got.name

    # 没有 book.json 的目录同理
    root2 = _tmp_root("ownernone")
    src2 = root2 / "vol1.txt"
    src2.write_text("《同本书》\n", encoding="utf-8")
    (root2 / "同本书_gui").mkdir()
    got2 = _import_outdir(src2, "同本书")
    assert got2.name == "同本书 (2)_gui", got2.name


def case_single_file_on_puts_product_beside_the_source():
    """「只留成书」勾上 → 成品直接落源文件目录，**不建** `<书名>_gui`（2026-11-30 开发者定）。

    背景原话：「不要这个文件夹」——原文件在某个文件夹里，拖进来转完，出来一个
    与源文件同名的文件夹；原文件删了那个文件夹还在，新书在里面。
    """
    root = _tmp_root("sf-on")
    src = root / "书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    with _prefs_for(single_file=True, outdir=""):
        api = Api()
        session = Session(source=src, adjust=None)
        api._run_import(Job("sf-on-imp"), session)
        build = Job("sf-on-build")
        api._run_build(build, session, {"title": "书", "format": "epub", "fonts": False})

    names = sorted(p.name for p in root.iterdir())
    assert not (root / "书_gui").exists(), f"勾了只留成书还建了 _gui 目录：{names}"
    assert "书.epub" in names, f"成品没落在源文件目录：{names}"
    assert names == ["书.epub", "书.txt"], f"源目录里多了别的东西：{names}"

    # 成品直接落源目录后更容易撞上已有的书：第二趟必须先问，不自动改名。
    api._sessions["sf-on-again"] = session
    probe = api.build_epub("sf-on-again", {"title": "书", "format": "epub", "fonts": False})
    assert probe.get("needs_confirm") is True, probe
    assert (probe.get("conflict") or {}).get("kind") == "product", probe
    assert not (root / "书 (2).epub").exists(), "撞车时自动改名了"


def case_single_file_off_keeps_the_gui_dir():
    """「只留成书」没勾 → 照旧建 `<书名>_gui`，成品与中间文件都在里面。"""
    root = _tmp_root("sf-off")
    src = root / "书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    with _prefs_for(single_file=False, outdir=""):
        api = Api()
        session = Session(source=src, adjust=None)
        api._run_import(Job("sf-off-imp"), session)
        build = Job("sf-off-build")
        api._run_build(build, session, {"title": "书", "format": "epub", "fonts": False})

    gui_dir = root / "书_gui"
    assert gui_dir.is_dir(), "没勾只留成书却不建 _gui 目录了"
    files = sorted(p.name for p in gui_dir.iterdir())
    assert (gui_dir / "书.epub").is_file(), files
    # 没勾时中间文件也复制一份进产物目录（用户就是要看得到它们）
    assert "book.json" in files and "report.json" in files, files
    assert not (root / "书.epub").exists(), "没勾时成品不该直接落在源文件目录"


def case_single_file_on_with_delete_source_keeps_the_product_beside_source():
    """「删去原稿」只把原文件送进回收站，不改成品落在哪。"""
    root = _tmp_root("sf-del")
    src = root / "书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    with _prefs_for(single_file=True, outdir=""):
        api = Api()
        session = Session(source=src, adjust=None)
        api._run_import(Job("sf-del-imp"), session)
        build = Job("sf-del-build")
        api._run_build(
            build, session,
            {"title": "书", "format": "epub", "fonts": False, "delete_source": True},
        )

    assert not src.exists(), "勾了删原稿，原稿却没进回收站"
    assert (root / "书.epub").is_file(), "删原稿把成品一起带走了"
    assert not (root / "书_gui").exists(), "只留成书时又建了 _gui"


def case_single_file_epub_import_cancel_never_recycles_the_source_folder():
    """只留成书 + EPUB 导入晚期取消：outdir 就是源目录，绝不许整目录回收。"""
    from gui import workdir as wd

    root = _tmp_root("sf-epub-cancel")
    src = root / "有封底.epub"
    _book_epub_with_back(src)

    with _prefs_for(single_file=True, outdir=""):
        session = Session(source=src, adjust=None)
        job = Job("sf-epub-cancel")
        real_claim = wd.write_claim

        def claim_then_cancel(*args, **kw):
            out = real_claim(*args, **kw)
            job.cancel_requested = True
            return out

        wd.write_claim = claim_then_cancel
        try:
            try:
                Api()._run_import_epub(job, session)
            except BaseException:  # noqa: BLE001 - 取消就是这条路径
                pass
        finally:
            wd.write_claim = real_claim

    assert src.exists(), "取消 EPUB 导入把输入书也回收了"
    assert root.exists(), "取消 EPUB 导入把源文件夹整个回收了"
    assert not (root / "有封底的书_gui").exists(), "只留成书时还建了 _gui"


def case_cancel_build_cleans_work_intermediates():
    """S-04：打包中取消 → 产物回滚，work 区本次的封面/封底也收掉。

    book.json / report.json 不撤 —— 它们是「重跑复用 / 报告复查」的权威副本，
    撤了下次打开这本书就等于退回从头来。
    """
    import huoban.azw3 as azw3_mod

    root = _tmp_root("s04")
    src = root / "书.txt"
    src.write_text(SAMPLE, encoding="utf-8")
    api = Api()
    session = Session(source=src, adjust=None)
    api._run_import(Job("s04-imp"), session)
    work = Path(session.work)
    # 上一次打包留下的封面/封底（每次打包都会重画，取消后不该留）
    (work / "cover.png").write_bytes(b"OLD COVER")
    (work / "back.png").write_bytes(b"OLD BACK")

    class Got:
        def __init__(self, path: Path):
            self.path = path
            self.size_bytes = 5
            self.seconds = 0.0

    def fake_convert(epub_path, out_path, **kw):
        Path(out_path).write_bytes(b"AZW3")
        job.cancel_requested = True
        return Got(Path(out_path))

    real = azw3_mod.convert
    azw3_mod.convert = fake_convert
    job = Job("s04-build")
    try:
        try:
            api._run_build(
                job, session,
                {"title": "书", "format": "epub+azw3", "fonts": False,
                 "delete_source": True},
            )
        except BaseException:  # noqa: BLE001
            pass
    finally:
        azw3_mod.convert = real

    assert src.exists(), "取消后原稿被删了"
    assert not (work / "cover.png").exists(), "取消后 work 区还留着封面"
    assert not (work / "back.png").exists(), "取消后 work 区还留着封底"
    assert (work / "book.json").is_file(), "取消把重跑复用的 book.json 也撤了"


def case_build_failure_says_packaging_not_cleaning():
    """打包阶段出错要报「打包失败」，不能报「清洗失败」（review #5 的 2）。

    打包时 `book.json` 被占用抛的是 `PermissionError`（OSError），
    光按异常类型分会落进"清洗失败" —— 用户看到会去换文件试，
    而真正要处理的是占用/权限。
    """
    from gui.api import Api, InputError

    api = Api()
    titles = {}
    for stage, exc in (
        ("build", PermissionError("被占用")),
        ("build", OSError("地址写错")),
        ("import", RuntimeError("清洗内核炸了")),
        ("import", InputError("文件不合格")),
        ("import", ValueError("章节树不自洽")),
    ):
        job = api._new_job(stage)
        try:
            api._spawn(job, lambda e=exc: (_ for _ in ()).throw(e))
        except BaseException:  # noqa: BLE001 - _spawn 内部兜住，这里防御
            pass
        job.thread.join(timeout=10)
        titles[(stage, type(exc).__name__)] = job.error_title

    assert titles[("build", "PermissionError")] == "打包失败", titles
    assert titles[("build", "OSError")] == "打包失败", titles
    assert titles[("import", "RuntimeError")] == "清洗失败", titles
    assert titles[("import", "InputError")] == "这个文件不能处理", titles
    assert titles[("import", "ValueError")] == "打包失败", titles


def case_build_keeps_epub_when_book_json_is_locked():
    """book.json 写不进去时，成品 EPUB 必须还在、且警告要说明（review #5 的 2）。

    实测踩过：`book.json` 设只读 → 整条 build 报失败、payload 为 None，
    而 9KB 的 `甲书.epub` 已经安静躺在目录里，用户完全不知道。
    """
    import subprocess
    import sys

    script = r"""
import os, stat, sys, time, tempfile
from pathlib import Path
sys.path.insert(0, r"@ROOT@")
from gui.api import Api
from gui import workdir

root = Path(tempfile.mkdtemp(prefix="t2e-lock-"))
# work 区指到临时目录：0.4.0 起 book.json 在那里，不在产物目录里
os.environ["HUOBAN_WORK_ROOT"] = str(root / "work")
src = root / "甲书.txt"
src.write_text("《甲书》\n作者：某人\n\n第一章　开\n\n正文第一段。\n\n"
               "第二章　终\n\n正文第二段。\n", encoding="utf-8")
api = Api()
r = api.import_file(str(src))
jid = r["job_id"]
for _ in range(2000):
    p = api.job_poll(jid)
    if p["done"]:
        break
    time.sleep(0.02)
assert not p["error"], p["error"]
outdir = Path(p["payload"]["outdir"])
bp = workdir.work_dir(src) / "book.json"
assert bp.is_file(), sorted(str(x) for x in workdir.work_dir(src).iterdir()) if workdir.work_dir(src).is_dir() else "work 目录不存在"
bp.chmod(stat.S_IREAD)
try:
    b = api.build_epub(jid, {"fonts": False})
    bid = b["job_id"]
    for _ in range(4000):
        q = api.job_poll(bid)
        if q["done"]:
            break
        time.sleep(0.02)
    made = sorted(x.name for x in outdir.glob("*.epub"))
    print("TITLE:", repr(q["error_title"]))
    print("EPUB:", made, [x.stat().st_size for x in outdir.glob("*.epub")])
    print("WARN:", [w[:20] for w in (q["payload"] or {}).get("warnings", [])])
    print("OK:", bool(q["payload"]) and bool(made) and any("book.json" in w for w in q["payload"]["warnings"]))
finally:
    bp.chmod(stat.S_IWRITE)
""".replace("@ROOT@", str(Path(__file__).resolve().parents[1]))

    proc = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=300,
        cwd=str(Path(__file__).resolve().parents[1]),
    )
    out = proc.stdout
    assert "OK: True" in out, f"成品丢了或没警告：\n{out}\n{proc.stderr[-400:]}"


def case_unique_dir_never_reuses_existing():
    """目录名撞了必须换一个，不能复用（review #4 的 M1）。

    复用会覆写别人的 book.json / report.json；更麻烦的是旧 images/ 还在，
    打包时 `write_epub(image_dir=…)` 会把上一本书的插图一起塞进新 EPUB。
    """
    from gui.api import _unique_dir

    root = _tmp_root("uniq")
    (root / "书_gui").mkdir()
    got = _unique_dir(root, "书", "_gui")
    assert got.name != "书_gui", "撞了还返回同一个名字，会覆写"
    assert not got.exists(), "返回的目录还没建，调用方负责"
    got.mkdir()
    third = _unique_dir(root, "书", "_gui")
    assert len({got.name, third.name, "书_gui"}) == 3


def case_unique_dir_numbering_is_sequential():
    """序号要连续、可读，且每个返回值的父目录都对。"""
    from gui.api import _unique_dir

    root = _tmp_root("seq")
    names = []
    for _ in range(3):
        d = _unique_dir(root, "同名", "_gui")
        names.append(d.name)
        d.mkdir()
    assert names == ["同名_gui", "同名 (2)_gui", "同名 (3)_gui"], names
    assert all(_unique_dir(root, "别的", "_gui").parent == root for _ in range(1))


def _tiny_epub(path: Path, *, no_docs: bool = False) -> None:
    """造一本最小 EPUB。no_docs=True 时 manifest 里没有任何 xhtml。"""
    import zipfile

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        if no_docs:
            zf.writestr(
                "OEBPS/content.opf",
                '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
                'version="2.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                "<dc:title>空书</dc:title></metadata>"
                '<manifest><item id="i1" href="a.png" media-type="image/png"/></manifest>'
                "<spine/></package>",
            )
            zf.writestr("OEBPS/a.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            return
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>小书</dc:title></metadata>"
            '<manifest><item id="c1" href="c1.xhtml" '
            'media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/c1.xhtml",
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head>'
            "<body><h1>第一章</h1><p>正文一段。</p></body></html>",
        )


def _book_epub_with_back(path: Path) -> bytes:
    """造一本"有封底、没内嵌字体"的最小 EPUB，返回封底图的字节。

    封底页照自家产物写：body 里就是 <!-- back-cover --> 标记 + Images/back.png。
    给"导进来再打出去，封底还在不在"那条端到端用（TODO 0.2.2 第 5 条）。
    """
    import zipfile

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>有封底的书</dc:title><dc:creator>某人</dc:creator></metadata>"
            '<manifest>'
            '<item id="c1" href="Text/c1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="back" href="Text/back.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="back-image" href="Images/back.png" media-type="image/png"/>'
            "</manifest>"
            '<spine><itemref idref="c1"/><itemref idref="back"/></spine>'
            '<guide><reference type="back" title="封底" href="Text/back.xhtml"/></guide>'
            "</package>",
        )
        zf.writestr(
            "OEBPS/Text/c1.xhtml",
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head>'
            "<body><h1>第一章</h1><p>正文一段。</p><p>正文二段。</p></body></html>",
        )
        zf.writestr(
            "OEBPS/Text/back.xhtml",
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>封底</title></head>'
            '<body><!-- back-cover --><div class="back">'
            '<img src="../Images/back.png" alt=""/></div></body></html>',
        )
        zf.writestr("OEBPS/Images/back.png", png)
    return png


def case_epub_roundtrip_keeps_the_original_back_cover():
    """导进来再打出去，原书封底页/图/样式都还在（TODO 0.2.2 第 5 条验收）。

    旧行为：封底页整页跳过（防"封底续进末章、每导一次多两段"的老设计，别动），
    但那张图也跟着没了 —— 于是回环一次，产物就永久少一页封底。封底是宣传渠道。
    """
    import zipfile

    from huoban.epubread import read_epub_with_report

    root = _tmp_root("back-e2e")
    src = root / "有封底.epub"
    png = _book_epub_with_back(src)

    api = Api()
    import_job = Job(job_id="t-be-import")
    session = Session(source=src, adjust=None)
    api._sessions["t-be-import"] = session
    api._run_import_epub(import_job, session)
    assert import_job.error == "", import_job.error
    meta = import_job.payload["meta"]
    assert meta["has_source_back"] is True, meta
    assert meta["source_fonts"] == 0, "夹具没有内嵌字体，默认值要跟着它走"

    # 封底页本身仍然整页跳过：正文里不许出现封底那段
    book = session.result.book
    before = [p.text for ch in book.chapters for p in ch.paragraphs]
    assert before == ["正文一段。", "正文二段。"], before

    # 按 ④ 页默认值打包：没选封面（cover_mode 空），字体不嵌 —— 封底仍要贴回去
    build_job = Job(job_id="t-be-build")
    api._sessions["t-be-build"] = session
    api._run_build(build_job, session, {
        "title": meta["title"], "author": meta.get("author", ""),
        "language": "zh-CN", "fonts": False, "cover_mode": "",
    })
    assert build_job.error == "", build_job.error
    epub = Path(build_job.payload["epub"])
    with zipfile.ZipFile(epub) as zf:
        names = zf.namelist()
        assert "OEBPS/Text/back.xhtml" in names, names
        backs = [n for n in names if n.startswith("OEBPS/Images/back.")]
        assert len(backs) == 1, names
        assert zf.read(backs[0]) == png, "封底图字节与原书对不上"
        page = zf.read("OEBPS/Text/back.xhtml").decode("utf-8")
        css = zf.read("OEBPS/Styles/main.css").decode("utf-8")
    assert "back-body" in page and "<img" in page, page[:200]
    assert ".back {" in css, "封底样式没进 main.css"

    # 回环一轮：正文一字不增不减，封底页仍被认成自家生成页（不会续进末章）。
    # 要给 image_dir —— back_file 只在落图片目录时才有值（与 cover_file 同款语义）。
    again = read_epub_with_report(epub, image_dir=root / "回环" / "images")
    assert again.report["generated_pages"] == 1, again.report["generated_pages"]
    after = [p.text for ch in again.book.chapters for p in ch.paragraphs]
    assert after == before, f"回环一轮正文变了：{after}"
    assert again.report["back_file"], "第二轮没认出封底"


def case_epub_broken_package_is_input_error():
    """包内损坏必须收成 EpubReadError（review #4 的 M2）。

    早先只有"打开 zip"那一步被包住，章节解压时抛的 BadZipFile / zlib.error /
    RuntimeError 会一路冒到界面层，落成"清洗失败" + 英文原文（含包内路径）。
    """
    from huoban.epubread import EpubReadError, read_epub_with_report

    path = _tmp_root("m2") / "bad.epub"
    _tiny_epub(path)
    raw = bytearray(path.read_bytes())
    idx = raw.find(b"PK\x03\x04")
    while idx >= 0:
        name_len = int.from_bytes(raw[idx + 26:idx + 28], "little")
        extra_len = int.from_bytes(raw[idx + 28:idx + 30], "little")
        comp_len = int.from_bytes(raw[idx + 18:idx + 22], "little")
        if bytes(raw[idx + 30:idx + 30 + name_len]).endswith(b"c1.xhtml"):
            start = idx + 30 + name_len + extra_len
            for k in range(start, min(start + comp_len, len(raw))):
                raw[k] ^= 0xFF
            break
        idx = raw.find(b"PK\x03\x04", idx + 4)
    path.write_bytes(bytes(raw))

    try:
        read_epub_with_report(path)
    except EpubReadError as exc:
        msg = str(exc)
        assert "bad.epub" in msg, "报错要说清是哪个文件"
        assert "BadZipFile" in msg or "zlib" in msg or "损坏" in msg, msg
    except BaseException as exc:  # noqa: BLE001
        raise AssertionError(f"应该收成 EpubReadError，实际是 {type(exc).__name__}: {exc}") from exc
    else:
        raise AssertionError("坏包居然读成功了")


def case_broken_package_message_explains_itself():
    """损坏包的报错里不能出现「（error）」这种没信息量的类名（review #5 的 3）。

    `zlib.error` 的类名就是 `error`，早先格式化直接写
    `exc.__class__.__name__`，用户看到的是
    「包里有损坏或不支持的内容（error）」—— 一个叫 error 的东西是什么？
    """
    import zlib

    from huoban.epubread import _digest_exc

    # 这三个都在 `read_epub_with_report` 的捕获元组里，必须都能讲人话
    for exc, must in (
        (zlib.error("bad"), "压缩流"),
        (__import__("zipfile").BadZipFile("x"), "ZIP"),
        (RuntimeError("enc"), "加密"),
    ):
        got = _digest_exc(exc)
        assert "：" in got, f"{type(exc).__name__} 没给人话：{got}"
        assert must in got, f"{type(exc).__name__} 的说明里该有「{must}」，实际 {got}"

    # 认不出来的异常只给类名，不能凭空编一句话
    assert _digest_exc(ValueError("x")) == "ValueError"

    # 端到端：真造一个坏包，报错文案里必须带人话
    path = _tmp_root("digest") / "bad.epub"
    _tiny_epub(path)
    raw = bytearray(path.read_bytes())
    idx = raw.find(b"PK\x03\x04")
    while idx >= 0:
        name_len = int.from_bytes(raw[idx + 26:idx + 28], "little")
        extra_len = int.from_bytes(raw[idx + 28:idx + 30], "little")
        comp_len = int.from_bytes(raw[idx + 18:idx + 22], "little")
        if bytes(raw[idx + 30:idx + 30 + name_len]).endswith(b"c1.xhtml"):
            start = idx + 30 + name_len + extra_len
            for k in range(start, min(start + comp_len, len(raw))):
                raw[k] ^= 0xFF
            break
        idx = raw.find(b"PK\x03\x04", idx + 4)
    path.write_bytes(bytes(raw))

    from huoban.epubread import EpubReadError, read_epub_with_report

    try:
        read_epub_with_report(path)
    except EpubReadError as exc:
        msg = str(exc)
        assert "（error）" not in msg, f"还是那句没信息量的：{msg}"
        assert "压缩流" in msg or "ZIP" in msg, msg
    else:
        raise AssertionError("坏包居然读过去了")


def case_epub_failure_leaves_no_stage_dir():
    """解析失败不能在用户输入目录旁边留下空的 images 目录（review #4 的 M3）。

    早先 `mkdir` 在 spine 校验之前，于是"没有任何正文文档"这种失败也会留下
    `<文件名>_gui\\images` 空目录 —— 界面上是"报错了但多了个空文件夹"。
    """
    from huoban.epubread import EpubReadError, read_epub_with_report

    root = _tmp_root("m3")
    path = root / "empty.epub"
    _tiny_epub(path, no_docs=True)
    side = root / "empty_gui"
    try:
        read_epub_with_report(path, image_dir=side / "images")
    except EpubReadError:
        pass
    else:
        raise AssertionError("没有正文文档的包居然读成功了")
    assert not side.exists(), f"失败却留下了目录：{side}"


# ---------- 空输入：不能再长得像成功 ----------


def case_zero_byte_file_is_rejected_at_entry():
    """0 字节文件必须在入口就拒掉（docs/gui-design.md 的「验收」一节第 5 条实测出的唯一文案缺口）。

    早先它一路走完清洗，拿回 0 章 0 字 + 两条技术警告，界面显示成一次**成功** ——
    用户拖错文件时看到的就是这个。规则写成"等于 0 字节"而不是"小于 1KB"：
    前者是事实，后者会挡住真的只有几十字的占位文件。
    """
    root = _tmp_root("zero")
    for name in ("空.txt", "空.epub"):
        path = root / name
        path.write_bytes(b"")
        job = Job(job_id="t")
        session = Session(source=path, adjust=None)
        try:
            Api()._run_import(job, session)
        except InputError as exc:
            assert "0 字节" in str(exc), f"{name} 的文案不对：{exc}"
        else:
            raise AssertionError(f"{name} 是 0 字节，居然走完了全程")
    # 0 字节的 EPUB 也归"这个文件不能处理"，不该落到 BadZipFile 那句英文里
    assert Api()._friendly_error(InputError("这个文件是空的（0 字节），里面没有正文")) == (
        "这个文件是空的（0 字节），里面没有正文"
    )


def case_format_gate_comes_before_the_size_gate():
    """格式闸在大小闸前面（TODO 0.2.2 第 2 条）。

    上一版的顺序是先看大小再看后缀，于是同一个 mp4：大于 50 MB 报「太大」、
    小于 50 MB 报「格式不支持」。用户换个小一点的再拖一次，得到的是另一句
    话，还以为是自己文件的问题。格式是「这个格式收不收」，先答它。
    """
    import gui.api as api_mod

    root = _tmp_root("gate")
    job = Job(job_id="t")
    old = api_mod.MAX_INPUT_BYTES
    api_mod.MAX_INPUT_BYTES = 100  # 不真造 50 MB 文件：把上限压小，顺序问题一样暴露
    try:
        # 同时"超上限"又"格式不收" → 必须报格式，不许提大小
        p = root / "片子.mp4"
        p.write_bytes(b"\x00" * 200)
        try:
            Api()._run_import(job, Session(source=p, adjust=None))
        except InputError as exc:
            msg = str(exc)
            assert "只接受 TXT 或 EPUB" in msg, msg
            assert ".mp4" in msg, msg
            assert "上限" not in msg, f"格式不收的文件不该先报大小：{msg}"
        else:
            raise AssertionError("mp4 居然过闸了")

        # 收的格式又超上限 → 仍然报大小（顺序换过头会把这句话吞掉）
        p = root / "大书.txt"
        p.write_bytes("第一章 开始\n".encode() * 30)
        try:
            Api()._run_import(job, Session(source=p, adjust=None))
        except InputError as exc:
            assert "上限" in str(exc), str(exc)
        else:
            raise AssertionError("超上限的 txt 居然过闸了")
    finally:
        api_mod.MAX_INPUT_BYTES = old


def case_office_files_get_their_own_wording():
    """拖来 Word/RTF/WPS/ODT 说「虽为书稿，活板无能为力」（TODO 0.2.2 第 1 条）。

    它们是书稿，不是拖错了文件；笼统的「只接受 TXT 或 EPUB」会让人以为自己
    点错了东西。普通的"不是书"（mp4/图片）仍然用老文案。
    """
    root = _tmp_root("docx")
    for name in ("书稿.docx", "书稿.doc", "书稿.docm", "书稿.dotm", "书稿.dotx",
                 "书稿.rtf", "书稿.wps", "书稿.odt", "书稿.pages"):
        p = root / name
        p.write_bytes(b"PK\x03\x04not-really")
        try:
            Api()._run_import(Job(job_id="t"), Session(source=p, adjust=None))
        except InputError as exc:
            msg = str(exc)
            assert "虽为书稿，活板无能为力" in msg, f"{name} 的文案不对：{msg}"
            assert p.suffix in msg, f"{name} 的文案没点出后缀：{msg}"
        else:
            raise AssertionError(f"{name} 居然过闸了")

    p = root / "照片.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n")
    try:
        Api()._run_import(Job(job_id="t"), Session(source=p, adjust=None))
    except InputError as exc:
        assert str(exc).startswith("只接受 TXT 或 EPUB 文件"), str(exc)
    else:
        raise AssertionError("png 居然过闸了")


def case_summary_content_state_flags_a_textless_book():
    """清洗完一个字不剩 → content_state=empty，不能让前端自己猜。"""
    from gui.api import _summary

    blank = clean_text("   \n\n\t  \n", source="空白.txt").report
    out = _summary(blank, outdir=Path("X:/tmp/空白_gui"))
    assert out["stats"]["chars"] == 0, out["stats"]
    assert out["content_state"] == "empty", out["content_state"]

    ok = _summary(_report(), outdir=Path("X:/tmp/书_gui"))
    assert ok["content_state"] == "text", ok["content_state"]


def case_import_summary_separates_images_only_from_empty():
    """0 字 + 有图是图集/漫画，0 字 + 没图才是空壳 —— 两句话，不能混。

    把漫画说成"你拖错了文件"是假话；把空壳说成"正常结果"是 docs/gui-design.md 的「验收」一节第 5 条那个缺口。
    """
    from gui.api import _import_summary
    from huoban.model import Book, Chapter, Paragraph

    book = Book(
        title="图集",
        author="",
        encoding="utf-8",
        source="comic.epub",
        front_matter=[],
        # 图片段不计字数（model.stats 明确跳过 kind=="image"），所以这本书 0 字
        chapters=[
            Chapter(title="第一话", level=1, paragraphs=[Paragraph(text="p1.png", kind="image")]),
        ],
        tail_matter=[],
    )
    base = {
        "epub_version": "3.0", "nav_entries": 1, "chapters": 1, "volumes": 0,
        "merged_groups": 0, "merged_pieces": 1, "front_matter_entries": 0,
        "toc_dropped": 0, "continuation_docs": 0, "empty_chapters": 0,
        "images_decorative": [], "images_orphan": [], "cover": "", "fonts": 0,
        "warnings": [],
    }
    with_images = _import_summary(
        {**base, "images_kept": 12}, book, outdir=Path("X:/tmp/图集_gui"),
    )
    assert with_images["stats"]["chars"] == 0, with_images["stats"]
    assert with_images["content_state"] == "images_only", with_images["content_state"]

    without = _import_summary(
        {**base, "images_kept": 0}, book, outdir=Path("X:/tmp/图集_gui"),
    )
    assert without["content_state"] == "empty", without["content_state"]


def case_content_state_rules_are_exhaustive():
    """三态互斥且覆盖全：有字就是 text，没字看有没有图，都没有才是 empty。"""
    from gui.api import _content_state

    assert _content_state(1, 0) == "text"
    assert _content_state(1, 9) == "text", "有正文时图再多也不算异常"
    assert _content_state(0, 1) == "images_only"
    assert _content_state(0, 0) == "empty"


# ---------- 2026-10-28 试用反馈：封面书名 / 原书封面 / 输出目录 ----------


def _fake_session(
    tmp: Path, *, source_cover: str | None = None, source_back: str | None = None,
) -> Session:
    """造一个"清洗已经跑完"的会话，用来直接调 worker 里的函数。"""
    result = clean_text(SAMPLE, source="假书.txt")
    outdir = tmp / "假书_gui"
    outdir.mkdir(parents=True, exist_ok=True)
    # 中间态目录（0.4.0）：产物目录只留成品，book.json / report.json / 封面
    # 都落 work 区。这里直接指到临时目录里，不碰真实的 %LOCALAPPDATA%。
    work = tmp / "work_假书"
    work.mkdir(parents=True, exist_ok=True)
    session = Session(source=tmp / "假书.txt", result=result, outdir=outdir, work=work)
    if source_cover is not None:
        session.extra["source_cover"] = source_cover
    if source_back is not None:
        session.extra["source_back_cover"] = source_back
    return session


def _build_with_fake_azw3(session: Session, meta: dict, *, error: str = ""):
    """跑一次 `_run_build`，AZW3 那步用假转换（不真跑 KF8，也便于造失败）。

    返回 (job, 转换调用记录)。记录里每项是 (输入 EPUB, 请求写出的 AZW3)：
    撞车确认那条用例靠它证明「这一趟确实走了临时名」，而不是悄悄直写。
    """
    import huoban.azw3 as azw3_mod

    calls: list[tuple[Path, Path]] = []
    real_convert = azw3_mod.convert

    class _Got:
        def __init__(self, path: Path):
            self.path = path
            self.size_bytes = 1234
            self.seconds = 0.1

    def fake_convert(epub_path, out_path, **_kw):
        calls.append((Path(epub_path), Path(out_path)))
        if error:
            raise azw3_mod.Azw3Error(error)
        out = Path(out_path)
        out.write_bytes("假 azw3".encode())
        return _Got(out)

    azw3_mod.convert = fake_convert
    try:
        job = Job(job_id="fake-azw3")
        Api()._run_build(job, session, meta)
    finally:
        azw3_mod.convert = real_convert
    return job, calls


def case_book_meta_has_source_cover_default():
    """④ 页要判断「用原书封面」这个按钮显不显示，缺省必须是 False 而不是缺席。

    TXT 那条路没有原书封面；键缺席时前端 `meta.has_source_cover` 是 undefined，
    按钮会走 `!undefined` → 显示，用户点下去才发现没东西可用。
    """
    result = clean_text(SAMPLE, source="假书.txt")
    meta = _book_meta(result.book)
    assert "has_source_cover" in meta, sorted(meta)
    assert meta["has_source_cover"] is False, meta["has_source_cover"]
    # 原书封底同一条规矩：键必须在、缺省 False（TODO 0.2.2 第 5 条）
    assert meta["has_source_back"] is False, meta["has_source_back"]


def case_cover_for_build_uses_edited_title():
    """试用反馈第 1 条：封面书名要用 ④ 页改过的那个。

    原来 `_cover_for_build` 取 `session.result.book.title`，用户在 ④ 页把
    「正文首行猜出来的书名+推荐语」改成真书名后，封面还是印着旧的。
    这里用同一本书、只改 meta 里的 title，两张封面必须不一样。
    """
    from gui import cover as cover_mod

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过本条（分母照算）")
        return
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()

        first = api._cover_for_build(session, {"cover_mode": "auto", "title": "第一个名字"})
        assert first is not None and first.is_file(), first
        a = first.read_bytes()
        second = api._cover_for_build(session, {"cover_mode": "auto", "title": "第二个名字"})
        assert second is not None
        b = second.read_bytes()
        assert a != b, "书名不同，封面字节却一样 —— 说明用的还是 session 里的旧书名"


def case_preview_cover_uses_edited_title_and_author():
    """预览这一半的封面：④ 页改什么就画什么（试用反馈第 1 条）。

    三处断点都在这条路上：界面没给 m-author 挂监听、请求只带 title、
    后端只读 book.author。这里从最里层钉住 —— 传进去的 title/author
    必须原样交给画封面的那一层，没传才回落到清洗猜的值。
    """
    from gui import cover as cover_mod

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过本条（分母照算）")
        return
    got: list[tuple[str, str]] = []
    real = cover_mod.make_look

    def fake_make_look(look, title, author="", **kw):
        got.append((title, author))
        return b"\x89PNG\r\n\x1a\n" + b"0" * 8

    cover_mod.make_look = fake_make_look
    try:
        api = Api()
        session = _session_for()
        api._sessions["j1"] = session
        # 清洗猜出来的值先摆好，才看得出「没传」时回落的是谁
        session.result.book.title = "猜出来的书名"
        session.result.book.author = "猜出来的作者"

        res = api.preview_cover("j1", {"title": "改过的书名", "author": "改过的作者"})
        assert not res.get("error"), res
        assert got[-1] == ("改过的书名", "改过的作者"), got[-1]

        # 只改书名：作者回落
        res = api.preview_cover("j1", {"title": "改过的书名"})
        assert not res.get("error"), res
        assert got[-1] == ("改过的书名", "猜出来的作者"), got[-1]

        # 两样都不传：都回落
        res = api.preview_cover("j1", {})
        assert not res.get("error"), res
        assert got[-1] == ("猜出来的书名", "猜出来的作者"), got[-1]
    finally:
        cover_mod.make_look = real


def case_ui_meta_page_sends_author_to_cover_preview():
    """作者框和书名框的 input 会触发一次带真实值的封面预览。

    真浏览器里 renderMeta → 改作者/书名并派发 input → 等 400ms 防抖 →
    读真实 `preview_cover` 入参；漏监听或漏字段都会红。
    """
    got = _rendered_dom(
        """
        (function () {
          window.__renderMeta({});
          window.__getCoverState().mode = "auto";
          window.__calls = [];
          var author = document.querySelector("#m-author");
          author.value = "新作者";
          author.dispatchEvent(new Event("input", {bubbles: true}));
          var title = document.querySelector("#m-title");
          title.value = "新书名";
          title.dispatchEvent(new Event("input", {bubbles: true}));
        })();
        """,
        """
        return new Promise(function (resolve) {
          var started = performance.now();
          var sample = function () {
            var call = window.__calls.filter(function (c) { return c.method === "preview_cover"; }).pop();
            if (call || performance.now() - started > 3000) {
              var opts = call ? call.args[1] : {};
              resolve({
                callFound: !!call,
                title: opts.title,
                author: opts.author
              });
              return;
            }
            setTimeout(sample, 25);
          };
          sample();
        });
        """,
    )
    assert got["callFound"] is True, got
    assert got["title"] == "新书名", got
    assert got["author"] == "新作者", got


def case_preview_cover_keeps_the_look_on_screen():
    """改书名/作者时封面必须停在当前那张上（试用反馈第 1 条）。

    用户换了几个封面再改书名，画面跳回队列第一张。根因是界面重画时只带了
    title/author，后端走到 `first_look(title)` —— 队列按书名排序，换个书名
    起点也就换了。这条钉住后端契约的三种情形：
      1. 带 look、不带 step → 原样画它，不许换款；
      2. 带 step 且带 current → 从 current 往后走一格（不是重新回起点）；
      3. 什么都不带 → 确定性起点（第一次进 ④ 页那条路）。
    """
    from gui import cover as cover_mod

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过本条（分母照算）")
        return
    queue = cover_mod.all_looks("甲书")
    assert len(queue) >= 3, f"队列太短，测不出三种情形：{len(queue)}"
    picked = queue[2]
    picked_key = cover_mod.look_key(picked)
    got: list[str] = []
    real = cover_mod.make_look

    def fake_make_look(look, title, author="", **kw):
        got.append(cover_mod.look_key(look))
        return b"\x89PNG\r\n\x1a\n" + b"0" * 8

    cover_mod.make_look = fake_make_look
    try:
        api = Api()
        session = _session_for()
        api._sessions["j1"] = session
        session.result.book.title = "甲书"
        session.result.book.author = "某人"

        # 1. 改书名触发的重画：带上屏幕上那张，画出来必须还是它
        res = api.preview_cover("j1", {"title": "改过的书名", "look": picked})
        assert not res.get("error"), res
        assert got[-1] == picked_key, f"改书名后换了款：{got[-1]} != {picked_key}"
        assert res.get("look_key") == picked_key, res.get("look_key")

        # 2. 「换一个」：从当前那张往后走，不是回队列第一项
        seen = [cover_mod.look_key(x) for x in queue[:3]]
        res = api.preview_cover("j1", {"title": "甲书", "step": True,
                                       "current": picked_key, "seen": seen})
        assert not res.get("error"), res
        want = cover_mod.look_key(cover_mod.next_look("甲书", picked_key, seen))
        assert got[-1] == want, f"换一个没从当前那张往后走：{got[-1]} != {want}"
        assert got[-1] != cover_mod.look_key(queue[0]), "换一个跳回队列第一张了"

        # 3. 什么都不带：回确定性起点（第一次进 ④ 页）
        res = api.preview_cover("j1", {"title": "甲书"})
        assert not res.get("error"), res
        assert got[-1] == cover_mod.look_key(cover_mod.first_look("甲书")), got[-1]
    finally:
        cover_mod.make_look = real


def case_build_uses_the_look_on_screen():
    """④ 页当前那张封面必须原样打进成品，而不是回落到队列第一项。

    `_cover_for_build` 原来只认 `cover_mode`，meta 里根本没有 `cover_look`
    这个键 —— 预览换了五张，打出来的永远是第一张。
    """
    from gui import cover as cover_mod

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过本条（分母照算）")
        return
    import tempfile

    queue = cover_mod.all_looks("乙书")
    picked = queue[1]

    with tempfile.TemporaryDirectory() as td:
        session = _fake_session(Path(td))
        session.result.book.title = "乙书"
        api = Api()
        path = api._cover_for_build(session, {
            "title": "乙书", "author": "某", "cover_mode": "auto", "cover_look": picked,
        })
        assert path is not None and Path(path).is_file(), "当前那张封面没落盘"
        want = cover_mod.make_look(picked, "乙书", "某")
        assert Path(path).read_bytes() == want, "成品封面不是屏幕上那张"

        # 没带 cover_look（老调用方 / 第一次进页）→ 回落确定性起点，不能炸
        path2 = api._cover_for_build(session, {"title": "乙书", "cover_mode": "auto"})
        assert path2 is not None and Path(path2).is_file(), "没带 cover_look 就打不出封面了"
        assert Path(path2).read_bytes() == cover_mod.make_look(
            cover_mod.first_look("乙书"), "乙书", ""), "回落的不是确定性起点"


def case_back_cover_goes_into_the_package():
    """封底跟封面同一款：auto 才有，图片自己挑的两种没有（我们不知道纸纹底色）。

    封底是包里的一页，必须走 build_epub 的 back_cover 参数；不给就是 None，
    这一维不影响老产物（不产封底的包与传 None 完全一致）。
    """
    from gui import cover as cover_mod

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过本条（分母照算）")
        return
    import tempfile
    import zipfile

    queue = cover_mod.all_looks("丙书")
    picked = queue[2]

    with tempfile.TemporaryDirectory() as td:
        session = _fake_session(Path(td))
        session.result.book.title = "丙书"
        api = Api()

        # 1) auto + 当前那张 → 落盘 back.png，字节与 make_back_cover 一致
        path = api._back_for_build(session, {
            "title": "丙书", "author": "某", "cover_mode": "auto", "cover_look": picked,
        })
        assert path is not None and Path(path).is_file(), "封底没落盘"
        assert Path(path).read_bytes() == cover_mod.make_back_cover(picked), \
            "封底不是封面那款（版式/配色对不上）"

        # 2) 没带 cover_look → 回落确定性起点，不能炸
        path2 = api._back_for_build(session, {"title": "丙书", "cover_mode": "auto"})
        assert path2 is not None and Path(path2).is_file(), "没带 cover_look 就打不出封底了"
        assert Path(path2).read_bytes() == cover_mod.make_back_cover(
            cover_mod.first_look("丙书")), "回落的不是封面的确定性起点"

        # 3) 自选图 / 原书封面 / 没选封面 → 一律没有封底
        for meta in ({"cover_mode": "image"}, {"cover_mode": "source"},
                     {"cover_mode": ""}, {}):
            assert api._back_for_build(session, meta) is None, meta

        # 4) 端到端：打包产物里真的有封底页，且排在正文之后
        job = Job(job_id="t-back")
        api._sessions["t-back"] = session
        api._run_build(job, session, {
            "title": "丙书", "author": "某", "language": "zh-CN", "fonts": False,
            "cover_mode": "auto", "cover_look": picked,
        })
        assert job.error == "", job.error
        epub_path = Path(job.payload["epub"])
        names = zipfile.ZipFile(epub_path).namelist()
        assert "OEBPS/Text/back.xhtml" in names, names
        assert names[-1] == "OEBPS/Text/back.xhtml", "封底页该排在最后一章之后"
        assert any(n.startswith("OEBPS/Images/back.") for n in names), names


def case_back_cover_falls_back_to_the_imported_one():
    """非自动配色时把原书封底贴回去（TODO 0.2.2 第 5 条）。

    原书封底是宣传渠道，导入一次丢一次，等于每回环一轮少一样东西。
    自选图 / 原书封面这两种"用自己的图"的选择不该硬画一张米白底封底，
    但原书既然自带封底，就把那张图**原样**贴回去 —— 字节必须一模一样。
    """
    from gui import cover as cover_mod

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过本条（分母照算）")
        return
    import tempfile
    import zipfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        png = cover_mod.make_back_cover(cover_mod.first_look("丁书"))
        src_back = tmp / "原书封底.png"
        src_back.write_bytes(png)
        session = _fake_session(tmp, source_back=str(src_back))
        session.result.book.title = "丁书"
        api = Api()

        # 1) 不画封底的四种选择 → 都回落原书封底那张
        for meta in ({"cover_mode": "image"}, {"cover_mode": "source"},
                     {"cover_mode": ""}, {}):
            got = api._back_for_build(session, meta)
            assert got is not None and Path(got) == src_back, (meta, got)

        # 2) auto 仍然现画：原图只做"画不出来时的垫背"，不冒充同款封底
        drawn = api._back_for_build(session, {"title": "丁书", "cover_mode": "auto"})
        assert drawn is not None and Path(drawn).name == "back.png", drawn
        assert Path(drawn).read_bytes() == cover_mod.make_back_cover(
            cover_mod.first_look("丁书")), "auto 拿原书封底充数了"

        # 3) 端到端：用原书封面模式打包，封底页与图都在，且图字节未变
        job = Job(job_id="t-src-back")
        api._sessions["t-src-back"] = session
        api._run_build(job, session, {
            "title": "丁书", "author": "某", "language": "zh-CN", "fonts": False,
            "cover_mode": "source",
        })
        assert job.error == "", job.error
        with zipfile.ZipFile(Path(job.payload["epub"])) as zf:
            names = zf.namelist()
            assert "OEBPS/Text/back.xhtml" in names, names
            backs = [n for n in names if n.startswith("OEBPS/Images/back.")]
            assert len(backs) == 1, names
            assert zf.read(backs[0]) == png, "封底图被打包层改过，字节对不上"


def case_ui_cover_caption_has_no_queue_position():
    """封面右下角那句「3 / 45」按试用反馈删了（试用反馈第 2 条）。

    只删文案不够：那个 span 与它的 CSS 都要走，否则界面上留个空格子；
    后端 index/total 两个键留着（老调用方还在读），但不许再有人拿它拼分母。
    """
    got = _rendered_dom(
        'window.__coverCap("版式名", 3, 45);',
        """
        var cap = document.querySelector("#cover-cap");
        return {
          name: document.querySelector("#cover-cap-name").textContent,
          hidden: cap.hidden,
          seq: !!document.querySelector("#cover-cap-seq"),
          seqStyle: !!document.querySelector(".cover-cap .seq"),
          text: cap.textContent,
          extraArgsCannotAddOutput: !cap.textContent.includes("3 / 45")
        };
        """,
    )
    assert got["name"] == "版式名", got
    assert got["hidden"] is False, got
    assert got["seq"] is False, got
    assert got["seqStyle"] is False, got
    assert "3 / 45" not in got["text"], got
    assert got["extraArgsCannotAddOutput"] is True, got


def case_ui_cover_redraw_keeps_the_current_look():
    """界面重画封面时必须把屏幕上那张一起发过去（试用反馈第 1 条）。

    真实 renderMeta + requestCoverPreview(false/true),记录真实 `preview_cover` 入参，
    验证当前 `state.coverState.look` 一起发出；false 不是换一个，true 是换一个。
    """
    got = _rendered_dom(
        """
        (function () {
          window.__renderMeta({});
          var coverState = window.__getCoverState();
          coverState.mode = "auto";
          coverState.look = {template: "paper", theme: "ink"};
          coverState.lookKey = "look-current";
          coverState.seen = ["look-before"];
          document.querySelector("#m-title").value = "书名";
          document.querySelector("#m-author").value = "作者";
          window.__calls = [];
          return window.__requestCoverPreview(false);
        })();
        """,
        """
        var falseCalls = window.__calls.slice();
        window.__calls = [];
        // 第一次请求的桩回 {}，会把 lookKey/seen 清空；第二次前摆回屏幕上的那张。
        var coverState = window.__getCoverState();
        coverState.look = {template: "paper", theme: "ink"};
        coverState.lookKey = "look-current";
        coverState.seen = ["look-before"];
        window.__requestCoverPreview(true);
        return new Promise(resolve => setTimeout(resolve, 100)).then(function () {
          var falseCall = falseCalls.find(function(call){ return call.method === "preview_cover"; });
          var trueCall = window.__calls.find(function(call){ return call.method === "preview_cover"; });
          var falseOpts = falseCall ? falseCall.args[1] : {};
          var trueOpts = trueCall ? trueCall.args[1] : {};
          return {
            falseCallFound: !!falseCall,
            trueCallFound: !!trueCall,
            falseTitle: falseOpts.title,
            falseAuthor: falseOpts.author,
            falseLook: falseOpts.look || null,
            falseStepOmitted: !Object.prototype.hasOwnProperty.call(falseOpts, "step"),
            trueTitle: trueOpts.title,
            trueAuthor: trueOpts.author,
            trueLook: trueOpts.look || null,
            trueStep: trueOpts.step,
            trueCurrent: trueOpts.current,
            trueSeen: trueOpts.seen || []
          };
        });
        """,
    )
    current_look = {"template": "paper", "theme": "ink"}
    assert got["falseCallFound"] is True, got
    assert got["trueCallFound"] is True, got
    assert got["falseTitle"] == "书名", got
    assert got["falseAuthor"] == "作者", got
    assert got["falseLook"] == current_look, got
    assert got["falseStepOmitted"] is True, got
    assert got["trueTitle"] == "书名", got
    assert got["trueAuthor"] == "作者", got
    assert got["trueLook"] == current_look, got
    assert got["trueStep"] is True, got
    assert got["trueCurrent"] == "look-current", got
    assert got["trueSeen"] == ["look-before"], got


def case_author_box_defines_the_author_everywhere():
    """④ 页作者框是唯一真相：清空 = 不写作者（不回落清洗猜的），
    没带 author 键才回落。预览、成品封面、EPUB 三处必须同口径（review a）。
    """
    from gui import cover as cover_mod
    from gui.api import _meta_author

    # 纯函数部分：带键（含空串）用框里的，没带键才回落猜的。
    book = _session_for().result.book
    book.author = "清洗猜的作者"
    assert _meta_author({"author": "填过的作者"}, book) == "填过的作者"
    assert _meta_author({"author": ""}, book) == "", "清空作者框不该回落猜的作者"
    assert _meta_author({"author": "  "}, book) == ""
    assert _meta_author({}, book) == "清洗猜的作者", "没带键才回落导入时猜的值"
    assert _meta_author({}, type("B", (), {})()) == "", "没有 author 属性也不能炸"

    if not cover_mod.available():
        print("     skip Pillow 不在，跳过封面那一半（分母照算）")
        return
    got: list[tuple[str, str]] = []
    real = cover_mod.make_look

    def fake_make_look(look, title, author="", **kw):
        got.append((title, author))
        return b"\x89PNG\r\n\x1a\n" + b"0" * 8

    cover_mod.make_look = fake_make_look
    try:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            session = _fake_session(tmp)
            session.result.book.author = "清洗猜的作者"
            api = Api()
            api._sessions["j1"] = session

            # ① 预览：清空框 → 不画作者
            res = api.preview_cover("j1", {"title": "书名", "author": ""})
            assert not res.get("error"), res
            assert got[-1] == ("书名", ""), got[-1]

            # ② 成品封面：同一份 meta 清空 → 也不画作者
            got.clear()
            api._cover_for_build(session, {"cover_mode": "auto", "title": "书名", "author": ""})
            assert got[-1] == ("书名", ""), got[-1]

            # ③ 打包：_book.author 也不该被写回成猜的值（write_epub 会读它）
            job = Job(job_id="t-author")
            api._run_build(job, session, {"title": "书名", "author": "", "fonts": False})
            assert job.error == "", job.error
            assert session.result.book.author == "", session.result.book.author

            # 反面对照：没带 author 键 → 三处都回落猜的作者
            session.result.book.author = "清洗猜的作者"
            got.clear()
            api.preview_cover("j1", {"title": "书名"})
            assert got[-1] == ("书名", "清洗猜的作者"), got[-1]
            got.clear()
            api._cover_for_build(session, {"cover_mode": "auto", "title": "书名"})
            assert got[-1] == ("书名", "清洗猜的作者"), got[-1]
            job2 = Job(job_id="t-author2")
            api._run_build(job2, session, {"title": "书名", "fonts": False})
            assert job2.error == "", job2.error
            assert session.result.book.author == "清洗猜的作者", session.result.book.author
    finally:
        cover_mod.make_look = real


def case_cover_source_without_file_returns_none():
    """「用原书封面」但会话里没有封面文件时必须返回 None，不能抛。

    封面失败不该阻断打包：调用方（`_run_build`）把 None 当"无封面"继续走。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        session = _fake_session(Path(td))
        api = Api()
        assert api._cover_for_build(session, {"cover_mode": "source"}) is None
        # 路径写了但文件不存在，同样只能返回 None
        session.extra["source_cover"] = str(Path(td) / "nope.jpg")
        assert api._cover_for_build(session, {"cover_mode": "source"}) is None


def case_cover_modes_none_and_image_default_to_none():
    """没选封面 / 选了自选图但还没挑图，都返回 None（= 阅读器文字封面）。"""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        session = _fake_session(Path(td))
        api = Api()
        assert api._cover_for_build(session, {}) is None
        assert api._cover_for_build(session, {"cover_mode": ""}) is None
        assert api._cover_for_build(session, {"cover_mode": "image"}) is None


def case_build_writes_epub_to_custom_outdir():
    """试用反馈第 7 条：输出目录可自定义。

    成品 EPUB 落到 meta["outdir"]，而中间产物（book.json / 报告）仍在会话目录 ——
    这两件事分开：中间产物是"这次清洗的证据"，成品是"用户要的东西"。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()
        job = Job(job_id="t1")
        custom = tmp / "别处" / "更深一层"
        api._run_build(job, session, {
            "title": "自定义目录", "author": "某人", "language": "zh-CN",
            "fonts": False, "outdir": str(custom),
        })
        assert job.error == "", job.error
        payload = job.payload
        # 比 resolve() 后的路径：临时目录可能落在 8.3 短名下，
        # 后端回传的是 expanduser+mkdir 之后的那份，字面量不同但指向同一处。
        assert Path(payload["outdir"]).resolve() == custom.resolve(), payload["outdir"]
        assert (custom / "自定义目录.epub").is_file(), sorted(p.name for p in custom.iterdir())
        # 中间产物在会话的 work 区里（0.4.0：产物目录只剩成品）
        assert (session.work / "book.json").is_file()
        # 产物目录里除了成品不许有别的东西
        leftovers = sorted(p.name for p in Path(payload["outdir"]).iterdir()
                           if p.name != "自定义目录.epub")
        assert not leftovers, f"产物目录里混进了中间态：{leftovers}"


def case_build_outdir_falls_back_when_unusable():
    """输出目录填了个不能用的值（这里是空串）→ 退回会话目录，不能因此打包失败。"""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()
        job = Job(job_id="t2")
        api._run_build(job, session, {"title": "退回默认", "fonts": False, "outdir": ""})
        assert job.error == "", job.error
        assert job.payload["outdir"] == str(session.outdir), job.payload["outdir"]


def case_azw3_failure_reason_goes_into_the_done_alert_area():
    """⑤ 页不再单列「另存」行，但 AZW3 失败的原因不许跟着一起消失。

    2026-11-29 开发者定：那一整行删掉。它原先兼做失败提示，现在原因要并进
    告警区（`#d-alerts` 的数据源 `payload.alerts`），并且仍要说清「EPUB 没事」。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        session = _fake_session(Path(td))
        job, _calls = _build_with_fake_azw3(
            session,
            {"title": "转不出来", "format": "epub+azw3", "fonts": False},
            error="假失败：转不出来",
        )
        assert job.error == "", job.error
        payload = job.payload
        assert payload["azw3"]["error"] == "假失败：转不出来", payload["azw3"]
        assert (session.outdir / "转不出来.epub").is_file(), "EPUB 应当照常落盘"
        texts = [str(a.get("text") or "") for a in payload.get("alerts") or []]
        assert any("假失败：转不出来" in t for t in texts), \
            f"AZW3 失败原因被吞了：{texts}"
        assert any("EPUB 不受影响" in t for t in texts), \
            f"告警没说清 EPUB 没事：{texts}"


def case_overwrite_confirmation_keeps_part_names_out_of_the_done_page():
    """撞旧产物 + 确认覆盖 + 两个都要：⑤ 页拿到的字符串与盘上成品都不许带 `.part-`。

    临时名（`.<书名>.part-xxxxxxxx.<后缀>`）是防「写到一半失败把旧书弄丢」用的，
    用户不该看见 —— 旧实现把 AZW3 的临时名直接送到 ⑤ 页的「另存」（2026-11-29
    那一行整行删掉）。同时钉住 EPUB 这一侧：`payload.epub` 喂给「打开这本书」，
    必须是改名后的正式件，不能是临时件。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        session = _fake_session(Path(td))
        outdir = session.outdir
        meta = {"title": "撞车", "format": "epub+azw3", "fonts": False}

        # 第一趟：把「旧产物」造出来（就是上一趟生成的那两个文件）
        first, _calls = _build_with_fake_azw3(session, meta)
        assert first.error == "", first.error

        # 第二趟：不确认 → 只问一句，一个字节都不写
        probe = Job(job_id="probe")
        Api()._run_build(probe, session, meta)
        assert probe.payload.get("needs_confirm") is True, probe.payload
        assert probe.payload["conflict"]["kind"] == "product", probe.payload["conflict"]

        # 第三趟：确认覆盖 → 先写临时名，成功后旧件进回收站、临时件改名
        job, calls = _build_with_fake_azw3(
            session, {**meta, "confirm_overwrite": True},
        )
        assert job.error == "", job.error
        assert len(calls) == 1, calls
        assert ".part-" in calls[0][1].name, \
            f"这一趟没走临时名，用例没测到要测的东西：{calls}"

        payload = job.payload
        final_epub = outdir / "撞车.epub"
        # EPUB 侧：改名后的正式件（「打开这本书」用的就是它）
        assert Path(payload["epub"]) == final_epub, payload["epub"]
        assert payload["name"] == "撞车.epub", payload["name"]
        assert payload["stem"] == "撞车", payload["stem"]
        assert payload["product"] == str(final_epub), payload["product"]
        assert final_epub.is_file(), "改名后的正式 EPUB 不在"
        assert (outdir / "撞车.azw3").is_file(), "改名后的正式 AZW3 不在"

        # ⑤ 页会显示出来的字符串：一个 `.part-` 都不许有
        shown = [payload.get(k) for k in ("name", "stem", "epub", "product",
                                          "outdir", "report_path")]
        shown += list(payload.get("warnings") or [])
        shown += list(payload.get("problems") or [])
        shown += [a.get("text") or "" for a in payload.get("alerts") or []]
        bad = [str(s) for s in shown if ".part-" in str(s)]
        assert not bad, f"⑤ 页会显示临时名：{bad}"
        assert not any("AZW3 没能生成" in str(a.get("text") or "")
                       for a in payload.get("alerts") or []), \
            f"AZW3 明明成功了却报了失败：{payload.get('alerts')}"

        # 盘上也不许留临时件（改名成功才会有正式件，两件事一起确认）
        leftovers = sorted(p.name for p in outdir.iterdir() if ".part-" in p.name)
        assert not leftovers, f"产物目录里留着临时件：{leftovers}"


def case_book_glyphs_are_the_books_own_characters():
    """付梓动画的字模必须取自这本书（试用反馈第 6 条）。

    界面里写死过一串《兰亭集序》开头（"永和九年岁在癸丑……"）当兜底，而
    后端从来没给过字模 —— 于是每本书印出来的都是同一批字，用户一眼看出不对。
    取法也改过一次：先按频次取高频字，结果每本书都是"的一了他"，用户要求
    改成"从书里抽一段真实文字"。这里钉住：抽的是正文里连续的一段、只认
    body 段、同一本书每次一样、没有正文时返回空串（前端退回兜底）。
    """
    from huoban.model import Book, Chapter, Paragraph

    book = Book(title="三国演义")
    ch = Chapter(title="第一回")
    ch.paragraphs = [
        Paragraph(text="话说天下大势，分久必合，合久必分。"),
        Paragraph(text="分久必合，合久必分。"),
    ]
    book.chapters = [ch]

    got = _book_glyphs(book, n=5)
    # 抽的是一段真话，不是高频字：必须是正文里连续的一段
    assert got == "话说天下大", got
    assert "永" not in got, f"兜底那串的字混进来了：{got}"
    # 同一本书每次抽到的必须一样，否则每次付梓都换一套字
    assert _book_glyphs(book, n=5) == got, "两次抽到的字模不一致"
    # 一个字都没有（纯外文/空书）→ 空串，交给前端兜底
    assert _book_glyphs(Book()) == ""
    assert _book_glyphs(Book(chapters=[Chapter(title="x", paragraphs=[Paragraph(text="hello world")])])) == ""
    # 只认 body：标题与诗词不进字模
    verse_only = Book(chapters=[Chapter(title="x", paragraphs=[
        Paragraph(text="床前明月光", kind="verse"),
        Paragraph(text="疑是地上霜", kind="heading"),
    ])])
    assert _book_glyphs(verse_only) == "", "标题/诗词被抽进字模了"
    # 段落都短（对话体）：从 40% 处把汉字接着攒，但**同样的字只收一次** ——
    # 十段"好"只印得出一枚「好」。字模表里不许有重字（试用反馈第 3 条：
    # 付梓那一屏印重复的字，看着像卡住了）。
    short = Book(chapters=[Chapter(title="x", paragraphs=[
        Paragraph(text="好") for _ in range(10)
    ])])
    assert _book_glyphs(short, n=3) == "好", _book_glyphs(short, n=3)
    # 攒不够 n 个就返回已有的那几枚，不拿重复字凑数
    mixed = Book(chapters=[Chapter(title="x", paragraphs=[
        Paragraph(text="甲乙丙丁戊"),
    ])])
    assert _book_glyphs(mixed, n=48) == "甲乙丙丁戊", _book_glyphs(mixed, n=48)
    # 长段落里有重字时，出来的是保序去重后的结果（不是截前 n 个）
    repeat = Book(chapters=[Chapter(title="x", paragraphs=[
        Paragraph(text="天地玄黄天地玄黄宇宙洪荒"),
    ])])
    assert _book_glyphs(repeat, n=8) == "天地玄黄宇宙洪荒", _book_glyphs(repeat)


def case_ui_ink_glyphs_come_from_the_payload():
    """付梓那一屏读的是后端给的 payload.glyphs，且不许再印写死的古文。

    试用反馈：0 章书取不到真字时前端回落《兰亭集序》，每本书印出来都是
    "永和九年岁在癸丑"，一眼假。现在取不到就一枚字模都不印。

    旧写法读 `ui.html`，断的是 `currentPayload.glyphs`、`BG_GLYPHS`、
    `function bgNextGlyph()` 这些源码片段：把取值换成写死古文、只要那几行
    还在，它照样绿。现在改成真浏览器跑 `--only inkglyphs`，断言付梓屏上
    **每一枚字模都能在后端下发的 payload.glyphs 里找到**，且没印兰亭集序。
    """
    _assert_scenario_ok("inkglyphs", "每枚字模都来自 payload.glyphs")
    _assert_scenario_ok("inkglyphs", "没有印写死的《兰亭集序》")
    # 前置：付梓真的走到完成页、屏上确实采到了字模 —— 否则上面两条是空判。
    _assert_scenario_ok("inkglyphs", "付梓真的跑完（到完成页）")
    _assert_scenario_ok("inkglyphs", "付梓屏采到字模")


def case_book_glyphs_fall_back_to_front_matter_when_no_chapters():
    """0 章书正文全在 front_matter，付梓页也要能印这本书自己的真字。

    实测《书K》旧版认不出装饰边框标题 → 0 章 → glyphs 空 → 前端
    印兰亭集序。现在后端补 front_matter 回落，纯外文仍返回空串。
    """
    from huoban.model import Book, Chapter, Paragraph

    no_chapter = Book(title="短篇")
    no_chapter.front_matter = [
        Paragraph(text="他推开门走进屋里。"),
        Paragraph(text="窗外下着大雪，风把窗棂吹得直响。"),
        Paragraph(text="她端来一碗热茶，放在桌上没有说话。"),
    ]
    got = _book_glyphs(no_chapter, n=8)
    assert got and "永" not in got, got
    assert got == "窗外下着大雪风把", got
    # 有章节时仍然只认 chapters，不把前言混进来
    with_ch = Book(title="有章")
    with_ch.front_matter = [Paragraph(text="本书由某某整理，切勿印我。")]
    ch = Chapter(title="第一章")
    ch.paragraphs = [Paragraph(text="话说天下大势，分久必合，合久必分。")]
    with_ch.chapters = [ch]
    assert "某某" not in _book_glyphs(with_ch, n=8)
    # 纯外文：一个汉字都没有，仍然空串
    foreign = Book()
    foreign.front_matter = [Paragraph(text="hello world, no chinese at all.")]
    assert _book_glyphs(foreign) == ""


def case_review_payload_gives_every_row_key_for_select_all():
    """复核页的「全选」必须能真的全选（试用反馈第 5 条）。

    以前界面的全选只遍历已经加载的那 40 行，用户得一直往下滚、把每页都
    拉出来才可能全选上 —— 他自己就是这么描述的。所以 payload 必须把每一类
    的**全量**行号一次给全（keys），与分页无关；只有能勾的两类给。
    """
    from types import SimpleNamespace

    from huoban.model import Book

    report = {
        "dropped_lines": [
            {"line": i, "text": "广告 %d" % i, "kind": "ad"} for i in range(1, 61)
        ],
    }
    result = SimpleNamespace(report=report, book=Book(title="测试书"), merges=[], text="")
    session = SimpleNamespace(result=result, adjust=None, extra={}, source=Path("x.txt"))

    payload = _review_payload(session)
    del_g = next(g for g in payload["groups"] if g["key"] == "del")
    # 只送 40 行给列表，但 keys 必须是 60 个 —— 这正是「真全选」的全部依据
    assert len(del_g["rows"]) == REVIEW_PAGE, len(del_g["rows"])
    assert del_g["more"] is True
    assert del_g["keys"] == list(range(1, 61)), del_g["keys"][:5]
    # 只能看的三类不给 keys：给一个勾不动的行号集合只会让人以为能勾
    for g in payload["groups"]:
        if not g["act"]:
            assert g["keys"] == [], (g["key"], g["keys"][:3])
    # 前端必须用这份全量 keys，而不是退回按已加载的行拼：
    # 真浏览器里只给 40 行，点「全选」后 picked 必须是 60 个（含没加载的）。
    rows = [
        {"ln": i, "tx": "广告 %d" % i, "tag": "", "kept": False}
        for i in range(1, 41)
    ]
    got = _rendered_dom(
        "window.__renderReview(" + json.dumps({
            "name": "w222",
            "groups": [{
                "key": "del", "name": "删除", "unit": "行", "act": True,
                "hint": "", "num": 60, "rows": rows,
                "keys": list(range(1, 61)), "note": "",
            }],
        }, ensure_ascii=False) + ");",
        """
        var button = Array.prototype.slice.call(document.querySelectorAll("#b-bar .sk-act"))
          .filter(function (b) { return b.textContent === "全选"; })[0];
        if (!button) { return {buttonFound: false}; }
        button.click();
        var picked = window.__getRv().picked;
        var keys = Object.keys(picked);
        return {
          buttonFound: true,
          pickedCount: keys.length,
          checkedRows: document.querySelectorAll("#b-list input[type=checkbox]:checked").length,
          hasUnloadedKey: !!picked["del:41"] && !!picked["del:60"],
          noOutOfRange: !picked["del:61"] && !picked["del:0"]
        };
        """,
    )
    assert got["buttonFound"] is True, got
    assert got["pickedCount"] == 60, got
    assert got["checkedRows"] == 40, got
    assert got["hasUnloadedKey"] is True, got
    assert got["noOutOfRange"] is True, got


def case_review_zero_group_lights_up_without_a_click():
    """数字是 0 的那一类，小灯直接点亮，不用点一遍（2026-11-22 开发者定）。

    依据：数字 0 就代表这一类没有东西要复核，让人先点一下才亮是多余动作。
    连带两件事必须一起改，否则界面自相矛盾：
      ① 灯的判据要认 num === 0（不然灯亮着、按钮还不转绿）；
      ② `rvAllSeen()` 也要把 num === 0 算成已看（不然五类全 0 的干净书，
         按钮永远不转绿 —— 而那本书根本没有东西可看）。
    只改「什么时候亮」，灯的尺寸、颜色、过渡一个字不动。
    """
    render = "window.__renderReview(" + json.dumps({
        "name": "干净书",
        "groups": [
            {"key": "del", "name": "删除", "unit": "行", "act": True,
             "hint": "", "num": 0, "rows": [], "keys": [], "note": ""},
            {"key": "merge", "name": "合并", "unit": "处", "act": True,
             "hint": "", "num": 0, "rows": [], "keys": [], "note": ""},
        ],
    }, ensure_ascii=False) + ");"
    evaluate = """
        var dots = Array.prototype.slice.call(document.querySelectorAll("#b-dir .sk-seen"));
        var lit = dots.filter(function (d) { return d.classList.contains("on"); });
        var style = lit.length ? getComputedStyle(lit[0]) : null;
        var go = document.querySelector("#btn-accept");
        return {
          dotCount: dots.length,
          litCount: lit.length,
          goWithoutClick: !!go && go.classList.contains("ready"),
          background: style ? style.backgroundColor : "missing",
          opacity: style ? style.opacity : "missing",
          width: style ? style.width : "missing",
          height: style ? style.height : "missing"
        };
        """
    got = _rendered_dom(render, evaluate, color_scheme="light")
    assert got["dotCount"] == 2, got
    assert got["litCount"] == 2, got
    assert got["goWithoutClick"] is True, got
    assert got["opacity"] == "1", got
    assert got["width"] == "5px" and got["height"] == "5px", got
    # 设计定稿的颜色：与 --seen 的实际计算值一致，不写死色号。
    assert got["background"] == "rgb(74, 106, 62)", got
    # 深色主题同一套几何、各自的颜色（--seen 在深色下是 #8CA478）。
    dark = _rendered_dom(render, evaluate, color_scheme="dark")
    assert dark["dotCount"] == 2 and dark["litCount"] == 2, dark
    assert dark["goWithoutClick"] is True, dark
    assert dark["opacity"] == "1", dark
    assert dark["width"] == "5px" and dark["height"] == "5px", dark
    assert dark["background"] == "rgb(140, 164, 120)", dark


# ---------- 界面（gui/ui.html）的静态不变量 ----------
#
# 这一组不启动窗口，只读 ui.html 的文本。上一轮 review 抓出三个「界面明明有、
# 但从没人调用」的高危断线（复核页整屏不可达、完成页 currentPayload 从不更新、
# 轮询不认门牌），全都能靠这几条断言当场拦住 —— 而它们在 test_gui.py 里
# 一条都没有，因为以前只测后端。


def _ui_source() -> str:
    return (ROOT / "gui" / "ui.html").read_text(encoding="utf-8")


def _resolve_node() -> str:
    """找一个真能运行的 node：PATH 优先，再查 host-env.md 登记路径；没有就跳过用例。"""
    import shutil
    import subprocess

    candidates = []
    found = shutil.which("node")
    if found:
        candidates.append(found)
    try:
        if str(ROOT / "tools") not in sys.path:
            sys.path.insert(0, str(ROOT / "tools"))
        import check_env

        info = check_env.resolve_tool("node", check_env.load_tool_table())
        if info.get("status") == "found" and info.get("path"):
            candidates.append(info["path"])
    except Exception:  # noqa: BLE001 - 没有 host-env.md 时只靠 PATH
        pass
    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            proc = subprocess.run(
                [candidate, "--version"], capture_output=True, text=True, timeout=15,
            )
        except Exception:  # noqa: BLE001 - shim / 坏路径都算不可用
            continue
        if proc.returncode == 0:
            return candidate
    raise _SkippedCase("找不到可用的 node（PATH 与 host-env.md 都没有能跑通的 node）")


def _run_resize_check(url: str, sizes: str = "720x520"):
    """Run the real resize checker for one size and return its completed process."""
    import subprocess

    return subprocess.run(
        [_resolve_node(), str(ROOT / "tools" / "ui_resize_check.js"), url, "--sizes=" + sizes],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180, env={**os.environ, "CHROME": _browser_path()},
    )


def _rendered_dom(
    render_call: str, evaluate: str, source: Path | None = None, hover: str | None = None,
    viewport: tuple[int, int] | None = None, unhover: bool = False, needs_fonts: bool = True,
    color_scheme: str | None = None,
) -> dict:
    """Run render_call in real Chrome against rendered DOM, return evaluate() data.

    0.7.0 起界面走系统字体栈，不再检查包内 Noto 字体；`needs_fonts` 仅为旧调用兼容保留。

    `color_scheme="light"|"dark"`：用 CDP 的 `Emulation.setEmulatedMedia` 固定
    `prefers-color-scheme`。断言具体色值的用例必须指定 —— 否则结果取决于本机
    系统主题（2026-12-14 实测：系统切到深色后 5 条浅色断言全红）。
    """
    import subprocess

    page_source = source or (ROOT / "gui" / "ui.html")
    script = r"""
const fs = require('fs');
const path = require('path');
const net = require('net');
const { spawn } = require('child_process');
const { pathToFileURL } = require('url');
const sourcePath = process.argv[1];
const renderCall = process.argv[2];
const check = process.argv[3];
const chrome = process.argv[4];
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
let html = fs.readFileSync(sourcePath, 'utf8');
html = html.replace('<head>', '<head><base href="file:///G:/wish_project/txt2epub/gui/">');
html = html.replace('function stopPolling() {', `
  window.__setView=setView;
  window.__render=render;
  window.__renderReview=renderReview;
  window.__renderMeta=renderMeta;
  window.__renderDone=renderDone;
  window.__showError=showError;
  window.__coverCap=coverCap;
  window.__requestCoverPreview=requestCoverPreview;
  window.__getCoverState=function(){ return state.coverState; };
  window.__getRv=function(){ return state.rv; };
  window.__getDropVars=function(){ return {bloomSeated: state.bloomSeated, dropClearTimer: state.dropClearTimer}; };
  window.__setAzw3Tick=function (value) { state.azw3Tick = value; };
  window.__openOverwrite=openOverwrite;
  window.__closeOverwrite=closeOverwrite;
  window.__setCurrentJob=function (value) { state.currentJob = value; };
  window.__setActiveJobId=function (value) { state.activeJobId = value; };
  window.__startBuild=startBuild;
  window.__poll=poll;
  window.__startImport=startImport;
  window.__getBgVars=function () { return {bgFeed: state.bgFeed, bgFeedSeq: state.bgFeedSeq}; };
  window.__setPrefOutdir=function (value) { state.prefState.outdir = value; drawPrefOutdir(); };
  window.__setPrefChk=setPrefChk;
  function stopPolling() {`);
const tmp = path.join(process.env.TEMP || process.env.TMP || '.', 'w222-dom-page-' + process.pid + '.html');
fs.writeFileSync(tmp, html);
(async () => {
  const freePort = () => new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const port = server.address().port;
      server.close(() => resolve(port));
    });
  });
  let child = null;
  let profile = null;
  let list = null;
  for (let attempt = 0; attempt < 3 && !list; attempt++) {
    const port = await freePort();
    profile = fs.mkdtempSync(path.join(process.env.TEMP || process.env.TMP || '.', 'w222-chrome-'));
    child = spawn(chrome, ['--headless=new', '--disable-gpu', '--no-sandbox', '--remote-debugging-port=' + port, '--user-data-dir=' + profile, 'about:blank'], {stdio:'ignore'});
    for (let i=0; i<150; i++) {
      try { list=await (await fetch('http://127.0.0.1:' + port + '/json/list')).json(); if (list.length) break; } catch (_) {}
      await sleep(100);
    }
    if (!list) { child.kill(); child = null; }
  }
  const errors = [];
  try {
    if (!list) throw new Error('chrome 没起来');
    const ws = new WebSocket(list.find(item => item.type==='page').webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
    let id=0; const pending=new Map();
    ws.onmessage=event=>{
      const message=JSON.parse(event.data);
      if (message.id && pending.has(message.id)) { pending.get(message.id)(message); pending.delete(message.id); }
      else if (message.method==='Runtime.exceptionThrown') errors.push(message.params.exceptionDetails);
      else if (message.method==='Runtime.consoleAPICalled' && message.params.type==='error') errors.push(message.params.args);
    };
    const send=(method,params)=>new Promise(resolve=>{const callId=++id;pending.set(callId,resolve);ws.send(JSON.stringify({id:callId,method,params:params||{}}));});
    const js=async expression=>{
      const result=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
      if (result.result && result.result.exceptionDetails) throw new Error(JSON.stringify(result.result.exceptionDetails));
      return result.result && result.result.result ? result.result.result.value : undefined;
    };
    await send('Page.enable'); await send('Runtime.enable');
    const schemeArg=process.argv[9];
    if (schemeArg) {
      // 固定 prefers-color-scheme：断言具体色值的用例不能跟着本机系统主题走。
      await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:schemeArg}]});
    }
    const viewportArg=process.argv[6];
    if (viewportArg) {
      const parts=viewportArg.split('x').map(Number);
      await send('Emulation.setDeviceMetricsOverride',{width:parts[0],height:parts[1],deviceScaleFactor:1,mobile:false});
    }
    await send('Page.addScriptToEvaluateOnNewDocument',{source:`
      window.__calls=[];
      window.__registeredListeners=[];
      (function () {
        var origAdd = EventTarget.prototype.addEventListener;
        EventTarget.prototype.addEventListener = function (type, fn, options) {
          if (this && this.id) { window.__registeredListeners.push({id: this.id, type: type}); }
          return origAdd.call(this, type, fn, options);
        };
      })();
      window.pywebview={api:{
        app_info:async()=>window.__appInfo||{}, prefs_load:async()=>({prefs:{}}), prefs_save:async p=>{window.__calls.push({method:'prefs_save',args:[p]});if(window.__prefsSaveReject){throw new Error('disk full');}return{ok:true};},
        preview_cover:async(job,opts)=>{window.__calls.push({method:'preview_cover',args:[job,opts]});return{};},
        pick_dir:async(...a)=>{window.__calls.push({method:'pick_dir',args:a});return{path:''};}, pick_file:async()=>{window.__calls.push({method:'pick_file'});return{path:''};},
        paste_text:async()=>({text:window.__pasteText||""}),
        import_excerpt:async ()=> {
          const result = window.__excerptResult || {drop: [], merge: []};
          const delay = window.__excerptDelay || 0;
          if (delay) { await new Promise(resolve => setTimeout(resolve, delay)); }
          return result;
        },
        review_detail:async()=>({left:[],right:[]}), review_more:async()=>({rows:[],more:false}),
        about_links:async()=>({links:{}}),
        job_poll:async(...a)=>{window.__calls.push({method:'job_poll',args:a});return window.__jobPollResult||{done:true,payload:{}};},
        force_import:async(...a)=>{window.__calls.push({method:'force_import',args:a});return{job_id:'x'};},
        build_epub:async(...a)=>{window.__calls.push({method:'build_epub',args:a});return{job_id:'x'};},
        import_file:async()=>({job_id:'x'})
      }};
    `});
    await send('Page.navigate',{url:pathToFileURL(tmp).href});
    for (let i=0;i<100;i++) {
      if (await js('document.readyState') === 'complete') break;
      await sleep(50);
    }
    await js('document.fonts.ready');
    const fontOk = true;  // 0.7.0 起界面走系统字体栈，不再要求包内 Noto @font-face
    await js(renderCall);
    for (let i=0;i<60;i++) {
      const running=await js('document.getAnimations ? document.getAnimations().filter(function(a){return a.playState==="running" && (!a.effect || a.effect.getTiming().iterations !== Infinity);}).length : 0');
      if (!running) break;
      await sleep(25);
    }
    const hoverSelector=process.argv[5];
    if (hoverSelector) {
      const target=await js('(function(){var e=document.querySelector(' + JSON.stringify(hoverSelector) + ');if(!e)return null;var r=e.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()');
      if (target) {
        await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:target.x,y:target.y});
        if (process.argv[7] === '1') {
          // 等悬停过渡真的开始（有运行中的动画）再移开，复现"中途离开"。
          for (let i=0;i<30;i++) {
            const running=await js('document.getAnimations ? document.getAnimations().filter(function(a){return a.playState==="running";}).length : 0');
            if (running) break;
            await sleep(10);
          }
          await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:1,y:1});
        }
        for (let i=0;i<60;i++) {
          const running=await js('document.getAnimations ? document.getAnimations().filter(function(a){return a.playState==="running";}).length : 0');
          if (!running) break;
          await sleep(25);
        }
      }
    }
    const value=await js('(function(){' + check + '})()');
    if (errors.length) { console.error(JSON.stringify(errors)); process.exitCode=1; return; }
    process.stdout.write(JSON.stringify(value || {}));
    ws.close();
  } finally {
    if (child) { child.kill(); }
    if (profile) { try { fs.rmSync(profile, {recursive: true, force: true}); } catch (_) {} }
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
    script = script.replace("await send('Page.navigate',{url:pathToFileURL(sourcePath === '__rendered__' ? tmp : sourcePath === tmp ? tmp : tmp).href});\n    // Navigate the prepared in-memory-rendered source written to tmp.\n    ", "")
    proc = subprocess.run(
        [_resolve_node(), "-e", script, str(page_source), render_call, evaluate, _browser_path(), hover or "",
         "x".join(str(part) for part in viewport) if viewport else "", "1" if unhover else "",
         "1" if needs_fonts else "0", color_scheme or ""],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    if "SKIP_FONT:" in proc.stdout:
        # 前置条件不满足：缺字体，无法精确量测。不算通过、不算失败。
        raise _SkippedCase("缺字体，无法精确量测")
    assert proc.returncode == 0, (proc.stdout + "\n" + proc.stderr)[-4000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


# 界面行为用例用的真浏览器：先看 CHROME，再找本机装的那两个。
_BROWSERS = (
    r"D:\software\CentBrowser\Application\chrome.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
_SCENARIO_CACHE: dict[str, dict[str, bool]] = {}
_SCENARIO_DETAILS: dict[str, dict[str, str]] = {}


def _browser_path() -> str:
    raw = os.environ.get("CHROME", "")
    for candidate in (raw, *_BROWSERS):
        if candidate and Path(candidate).is_file():
            return candidate
    raise AssertionError(
        "界面行为用例需要真浏览器：设 CHROME，或装 CentBrowser / Chrome。"
        "（读源码字符串的旧写法骗不过用户，这一批必须真点）",
    )


def _ui_scenario_checks(name: str) -> dict[str, bool]:
    """在真浏览器里跑 `tools/e2e_ui.py` 的一个场景，返回 {检查项: 是否通过}。

    `tools/e2e_ui.py` 是项目现有的浏览器验收工具（真 js_api + headless
    Chrome + 真点击）。这里只读它的报表：断言的是用户能感知的行为
    （点了以后状态变没变、文字显示成什么样），不再从 ui.html 里 grep 变量名。
    每个场景跑一次就缓存 —— 同一进程里多条用例共用同一次浏览器运行。
    """
    if name in _SCENARIO_CACHE:
        return _SCENARIO_CACHE[name]
    import subprocess
    import tempfile

    sample = Path(tempfile.mkdtemp(prefix="t2e-ui-sample-")) / "样本.txt"
    sample.write_text(
        "第一章 开始\n\n他在山里走了三天，终于看见灯火。\n\n第二章 结束\n\n风停了。\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable, "-B", str(ROOT / "tools" / "e2e_ui.py"),
            "--only", name, "--sample", str(sample), "--chrome", _browser_path(),
        ]
        # 反证用：`HUOBAN_E2E_MUTATE=1` 让场景在**内存里**把界面改坏再跑
        # （工具自己的 --mutate；盘上 ui.html 一个字节不动），用来验证这条用例
        # 真能抓住那个坏法。
        + (["--mutate"] if os.environ.get("HUOBAN_E2E_MUTATE") else []),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
    )
    checks: dict[str, bool] = {}
    details: dict[str, str] = {}
    current: str | None = None
    for line in (proc.stdout or "").splitlines():
        match = re.match(r"^\s{2}(ok  |FAIL)\s+(.*)$", line)
        if match:
            current = match.group(2).strip()
            checks[current] = match.group(1).startswith("ok")
            details[current] = ""
            continue
        # 检查项下面那行（8 个空格缩进）是详情：判断「到底量到了什么」要用它。
        if current is not None and line.startswith("        ") and line.strip():
            details[current] = line.strip()
    # 缺字体时 `tools/e2e_ui.py` 报 SKIP 而不是 ok/FAIL：那是环境前置条件不满足，
    # 计入 skipped，不算通过也不算失败（判据 0.5px / 1px 没放宽）。
    if re.search(r"^\s*SKIP\s+", proc.stdout or "", re.MULTILINE):
        raise _SkippedCase(f"浏览器场景 {name} 跳过：缺字体，无法精确量测")
    if not checks:
        raise AssertionError(
            f"浏览器场景 {name} 没有产出任何检查项（退出码 {proc.returncode}）：\n"
            + (proc.stdout or "")[-1200:]
            + (proc.stderr or "")[-600:],
        )
    _SCENARIO_CACHE[name] = checks
    _SCENARIO_DETAILS[name] = details
    return checks


def _scenario_detail(name: str, wanted: str) -> str:
    """取某个检查项（按文案片段找）下面那行详情。"""
    _ui_scenario_checks(name)  # 确保场景已经跑过、详情已缓存
    for label, text in _SCENARIO_DETAILS.get(name, {}).items():
        if wanted in label:
            return text
    return ""


def _assert_scenario_ok(name: str, wanted: str) -> None:
    """断言浏览器场景里某一项（按文案片段找）通过。"""
    checks = _ui_scenario_checks(name)
    hits = [label for label in checks if wanted in label]
    assert hits, f"浏览器场景 {name} 里找不到「{wanted}」：{sorted(checks)}"
    failed = [label for label in hits if not checks[label]]
    assert not failed, f"浏览器实测没过：{failed}"


class _SkippedCase(Exception):
    """环境/硬件**前置条件**不满足，本用例跳过：计入 skipped，不算 passed、不算 failed。

    只用于「前置条件不满足」；**判据失败绝不 skip**（仍 `AssertionError` 红）。
    """


# 0.7.0 起界面字体走系统回退栈（不再内嵌 Noto @font-face），
# 墨迹量测在系统字体下重定量测判据仍按原阈值（0.5px/1px）执行。

def case_ui_drop_listener_blocks_the_default_action():
    """`drop` 监听器里必须有 `ev.preventDefault()` —— 默认行为要在 JS 侧兜住。

    为什么这条是硬要求（2026-11-22 定因，证据在 pywebview 源码里）：
    Python 侧那条路要 `num_listeners > 0` 才起效
    （`webview/platforms/edgechromium.py` 的 `on_script_notify`：
    `if _dnd_state['num_listeners'] == 0: return`），而它从
    `webview/util.py` 起线程注入运行时就已开始接收鼠标 —— 从那一刻到
    `gui/app.py` 的 `_register_drop` 做完两次 `evaluate_js` 之间，有一段
    「默认行为无人拦」的窗口期。这期间拖进第一本书，WebView2 的
    `AllowExternalDrop`（默认 True，pywebview 从不设置）会接管，表现为
    偶发弹出系统的「打开文件」窗口。

    JS 侧补一句 `preventDefault` 就与 Python 侧是否就绪无关了。
    **它不会妨碍取绝对路径**：`webview/dom/element.py` 生成的 handler 是
    `function(e){ e.preventDefault(); window.pywebview._jsApiCallback(...) }` ——
    `preventDefault` 在前、取路径的 `postMessageWithAdditionalObjects` 在后，
    同一个函数内，且 `preventDefault` 只取消默认动作、不阻止事件送达别的监听器。

    所以别再把它删掉：删了这句，偶发弹窗会回来，而用例是唯一拦得住的地方。
    """
    src = _ui_source()
    # 找到 drop 监听器那一段（从 addEventListener("drop" 到它的结束 }）, false);）
    start = src.find('document.addEventListener("drop"')
    assert start > 0, "ui.html 里找不到 drop 监听器"
    tail = src[start:]
    end = tail.find("}, false);")
    assert end > 0, "drop 监听器没有以 }, false); 收尾，形态变了要同步改用例"
    block = tail[: end + 1]
    assert "preventDefault" in block, (
        "drop 监听器里没有 preventDefault —— 窗口期内默认行为无人拦，"
        "拖第一本书会偶发弹出系统「打开文件」窗口。"
        "注意它只拦默认动作，不影响 Python 侧取绝对路径。"
    )
    # 光有字符串不够：必须真的调在 ev 上
    assert re.search(r"\b(ev|e|event)\.preventDefault\(\)", block), (
        "drop 监听器里出现了 preventDefault 但没有调用在事件对象上：" + block[:200]
    )


class _FakeDropWebview:
    """假的 `webview` 模块：只提供 `_register_drop` 要用的那几个东西。

    `silent_fail=True` 模拟 pywebview 6.2.1 的静默失败：
    `Element.on()` 不抛异常，但 `_dnd_state['num_listeners']` 不涨。
    """

    class dom:  # noqa: N801 - 要按模块属性名访问 webview.dom
        _dnd_state: dict = {"num_listeners": 0}

        class DOMEventHandler:  # noqa: N801 - 名字必须与 pywebview 一致
            def __init__(self, fn, prevent_default=False):
                self.fn = fn
                self.prevent_default = prevent_default

    def __init__(self, *, silent_fail: bool, start_count: int = 0):
        self.silent_fail = silent_fail
        self.dom = _FakeDropWebview.dom
        self.dom._dnd_state = {"num_listeners": start_count}
        self.on_calls = 0
        # 注册时传进来的回调，用例拿它直接模拟一次 drop 事件。
        self.handlers: list = []

    def element(self):
        outer = self

        class Element:
            def on(self, event, handler):
                outer.on_calls += 1
                if outer.silent_fail:
                    return  # 静默失败：不抛异常、计数不涨
                outer.dom._dnd_state["num_listeners"] += 1
                outer.handlers.append(handler)
                return

        return Element()


class _FakeDropApi:
    """只提供 `on_drop` 用得到的授权入口。"""

    def __init__(self):
        self.authorized: list[str] = []

    def _authorize_input(self, path):
        self.authorized.append(str(path))


class _FakeDropWindow:
    def __init__(self, element):
        self.dom = type("Dom", (), {"get_element": lambda _self, _name: element})()
        self.scripts: list[str] = []

    def evaluate_js(self, script):
        self.scripts.append(script)


class _DropEnv:
    """装一个假 webview、一个临时日志目录；退出时全部还原。"""

    def __init__(self, fake):
        self.fake = fake
        self.root = Path(tempfile.mkdtemp(prefix="t2e-drop-"))

    def __enter__(self):
        import gui.app as app_mod
        import gui.launcher as launcher_mod

        self._saved_webview = sys.modules.get("webview", _MISSING_SENTINEL)
        self._saved_sleep = app_mod.time.sleep
        self._saved_log_dir = launcher_mod._log_dir
        sys.modules["webview"] = self.fake
        app_mod.time.sleep = lambda _s: None
        launcher_mod._log_dir = lambda: self.root
        return self.root

    def __exit__(self, *exc_info):
        import gui.app as app_mod
        import gui.launcher as launcher_mod

        if self._saved_webview is _MISSING_SENTINEL:
            sys.modules.pop("webview", None)
        else:
            sys.modules["webview"] = self._saved_webview
        app_mod.time.sleep = self._saved_sleep
        launcher_mod._log_dir = self._saved_log_dir


_MISSING_SENTINEL = object()


def case_register_drop_retries_when_listener_count_stays_zero():
    """0.4.4：`on()` 不抛异常但计数仍为 0 = 注册没生效，必须继续重试。

    这是 0.4.3 拖放失效的根因形态：pywebview 的 `Element.on()` 被
    `@_exists` 吞掉 `JavascriptException`，调用方看不到异常；计数保持 0 时
    平台层直接丢弃拖入的文件。旧实现只看「没抛异常」就 return，把失败当成功。
    """
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=True)
    window = _FakeDropWindow(fake.element())
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, _FakeDropApi())
        log_path = root / "huoban-error.log"
        log_text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""

    assert fake.on_calls == 4, f"计数一直为 0 却没重试满四轮：on() 调了 {fake.on_calls} 次"
    assert log_text, "重试全失败却没写 huoban-error.log（无声退出）"
    assert "计数仍为 0" in log_text or "注册未生效" in log_text, log_text
    assert "4" in log_text, f"日志没写尝试次数：{log_text}"


def case_register_drop_succeeds_when_count_becomes_one():
    """0.4.4：计数涨到 1 才算成功，而且只注册一次。"""
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False)
    window = _FakeDropWindow(fake.element())
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, _FakeDropApi())
        log_path = root / "huoban-error.log"

    assert fake.on_calls == 1, f"正常路径不该重复注册：on() 调了 {fake.on_calls} 次"
    assert fake.dom._dnd_state["num_listeners"] == 1, fake.dom._dnd_state
    assert not log_path.is_file(), "正常路径写了失败日志"


def case_register_drop_never_double_registers_an_existing_listener():
    """0.4.4：已经挂上（计数为 1）时不许再注册一次，否则一次拖放触发两次。"""
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False, start_count=1)
    window = _FakeDropWindow(fake.element())
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, _FakeDropApi())
        log_path = root / "huoban-error.log"

    assert fake.on_calls == 0, f"已经注册过了还重复注册：on() 调了 {fake.on_calls} 次"
    assert fake.dom._dnd_state["num_listeners"] == 1, fake.dom._dnd_state
    assert not log_path.is_file(), "已经注册成功却写了失败日志"


def case_drop_event_with_files_but_no_path_writes_diagnostic():
    """0.4.4：事件里带了文件、却取不到 pywebviewFullPath 时必须留痕。

    这是注册判据修好之后仍可能断的那一段：计数已经是 1，但 pywebview 没把
    绝对路径注进来，界面照样等不到 `__onDropPath`。日志要写文件名与内部计数，
    **不写完整路径**（会被贴出来排查，路径带用户名）。
    """
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False)
    window = _FakeDropWindow(fake.element())
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, _FakeDropApi())
        assert fake.handlers, "注册成功但没拿到 drop 回调，用例失去判断力"
        fake.dom._dnd_state["paths"] = ["C:/私密目录/真实路径.epub"]
        fake.handlers[0].fn({
            "dataTransfer": {"files": [{"name": "甲书.epub"}, {"name": "乙书.txt"}]},
        })
        log_path = root / "huoban-error.log"
        text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""

    assert text, "事件带文件却取不到路径，没有写日志"
    assert "pywebviewFullPath" in text, text
    assert "甲书.epub" in text and "乙书.txt" in text, text
    assert "num_listeners" in text and "1" in text, text
    assert "paths 条数" in text, text
    assert "私密目录" not in text, f"日志写了用户完整路径：{text}"


def case_drop_event_without_files_does_not_log():
    """0.4.4：拖进来的不是文件（网页文字）时不许写日志 —— 那不是故障。"""
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False)
    window = _FakeDropWindow(fake.element())
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, _FakeDropApi())
        fake.handlers[0].fn({"dataTransfer": {"files": []}})
        fake.handlers[0].fn({})
        log_path = root / "huoban-error.log"

    assert not log_path.is_file(), f"拖非文件也写了日志：{log_path}"


def case_drop_event_with_path_does_not_log():
    """0.4.4：正常拿到路径时走原有逻辑，不写诊断日志。

    这条同时钉住 0.4.4 自查出的第二处真 bug：`on_drop` 以前在闭包里直接引用
    `main()` 的局部变量 `api`，真拖放时抛 `NameError: name 'api' is not defined`，
    授权没做、`__onDropPath` 也发不出去 —— 表现就是「松手后什么也没发生」。
    """
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False)
    window = _FakeDropWindow(fake.element())
    api = _FakeDropApi()
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, api)
        fake.handlers[0].fn({
            "dataTransfer": {"files": [{"name": "甲书.epub", "pywebviewFullPath": "C:/书/甲书.epub"}]},
        })
        log_path = root / "huoban-error.log"
        scripts = list(window.scripts)

    assert api.authorized == ["C:/书/甲书.epub"], f"拖入路径没被授权：{api.authorized}"
    assert not log_path.is_file(), f"正常路径写了诊断日志：{log_path}"
    assert scripts and "__onDropPath" in scripts[0], scripts
    assert "C:/书/甲书.epub" in scripts[0], scripts


class _RecordingDropWindow(_FakeDropWindow):
    """把 `evaluate_js` 收到的派发脚本当桩读，记下 `__onDropPath` 会拿到什么。

    产品代码不在 Python 侧调 JS，只把一句话交给 WebView2 去跑，所以只能从
    这句话里解析出「真跑起来会传给 `__onDropPath` 的参数」。解析不了直接
    断言失败 —— 派发脚本的形态一变，这条用例就失去判断力，不能静默放过。
    """

    def __init__(self, element):
        super().__init__(element)
        self.drop_calls: list[str] = []

    def evaluate_js(self, script):
        super().evaluate_js(script)
        m = re.search(r"window\.__onDropPath && window\.__onDropPath\((.*)\)\s*$", script)
        assert m, f"派发脚本形态变了，用例要跟着改：{script!r}"
        self.drop_calls.append(json.loads(m.group(1)))


def _call_drop(handler, event):
    """真的调一次 drop 回调；它把异常抛出去就判失败（事件线程会静默吞掉）。"""
    try:
        handler.fn(event)
    except Exception as exc:  # noqa: BLE001 - 抛出去就等于这次拖放彻底无声
        raise AssertionError(
            "拖放回调把异常抛出去了（pywebview 的事件线程会静默吞掉）："
            f"{type(exc).__name__}: {exc}",
        ) from exc


def case_drop_callback_dispatches_the_path_to_the_page():
    """0.4.5 用例 A（行为级）：真调一次注册进去的回调，`__onDropPath` 必须被调用。

    钉的是「回调依赖的参数必须显式传入」：0.4.4 之前 `on_drop` 在闭包里引用
    `main()` 的局部变量 `api`，真拖放时抛 `NameError`（被事件线程静默吞掉），
    授权没做、`__onDropPath` 也发不出去 —— 界面只表现成「松手后什么也没发生」。
    和已有的 `case_drop_event_with_path_does_not_log` 不重复：那条只比「不写
    日志」，这条钉「派发真的发生、参数就是拖进来的那个路径」。

    **反证实跑过一次**：把 `api` 从 `_register_drop` 的签名里去掉、调用点只传
    `window`，这条会红在「回调把异常抛出去了：NameError」（红证据留在 0.4.5
    的修复报告里）。改回后转绿 —— 这就是它拦得住 0.4.4 那个 bug 的证据。
    """
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False)
    window = _RecordingDropWindow(fake.element())
    api = _FakeDropApi()
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, api)
        assert fake.handlers, "注册成功但没拿到 drop 回调，用例失去判断力"
        _call_drop(fake.handlers[0], {
            "dataTransfer": {"files": [
                {"name": "甲书.epub", "pywebviewFullPath": "C:/书/甲书.epub"},
            ]},
        })
        log_path = root / "huoban-error.log"

    assert api.authorized == ["C:/书/甲书.epub"], f"拖入路径没被授权：{api.authorized}"
    assert window.drop_calls == ["C:/书/甲书.epub"], (
        f"__onDropPath 没被调用或参数不对：{window.drop_calls}"
    )
    assert not log_path.is_file(), f"正常拖放写了错误日志：{log_path}"


def case_drop_callback_failure_is_logged_and_swallowed():
    """0.4.5 用例 B：回调抛异常必须留痕、不许抛出去，日志不许带完整路径。

    背景：0.4.3 那次 `NameError` 被 pywebview 的事件线程静默吞掉，日志里一个
    字节都没有，排查只能靠录屏和猜。所以回调外层必须自己 try/except。

    这里的异常发生在**已取到路径之后**（授权那一步），日志要写明「已取到路径
    但没能交给界面」；异常消息里故意带完整路径，验证日志里只剩文件名。
    """
    import gui.app as app_mod

    class _BoomApi(_FakeDropApi):
        def _authorize_input(self, path):
            super()._authorize_input(path)
            raise RuntimeError(f"授权失败：{path}")

    fake = _FakeDropWebview(silent_fail=False)
    window = _FakeDropWindow(fake.element())
    api = _BoomApi()
    with _DropEnv(fake) as root:
        app_mod._register_drop(window, api)
        assert fake.handlers, "注册成功但没拿到 drop 回调，用例失去判断力"
        _call_drop(fake.handlers[0], {
            "dataTransfer": {"files": [
                {"name": "甲书.epub", "pywebviewFullPath": "C:/私密目录/甲书.epub"},
            ]},
        })
        log_path = root / "huoban-error.log"
        text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""

    assert text, "回调抛了异常却没写 huoban-error.log（又回到静默吞掉）"
    assert "拖放回调出错" in text, text
    assert "RuntimeError" in text, f"日志没写异常类型：{text}"
    assert "授权失败" in text, f"日志没写异常消息：{text}"
    assert "已取到路径但没能交给界面" in text, f"状态写错（异常在取到路径之后）：{text}"
    assert "还没取到路径" not in text, f"两种状态写反了：{text}"
    assert "甲书.epub" in text, text
    assert "私密目录" not in text, f"日志写了用户完整路径：{text}"
    assert not window.scripts, f"异常之后还派发了 __onDropPath：{window.scripts}"


def case_drop_callback_failure_before_paths_says_so():
    """0.4.5：断在「取路径」那一步时，日志必须写「还没取到路径」。

    这是「别写反」的另一半：异常发生在拿到路径之前，日志若写成「已取到路径
    但没能交给界面」，排查方向会整个错掉（会去查授权与派发，实际断在取路径）。
    """
    import gui.app as app_mod

    fake = _FakeDropWebview(silent_fail=False)
    window = _FakeDropWindow(fake.element())
    api = _FakeDropApi()
    original = app_mod._dropped_paths

    def _boom(_event):
        raise OSError("取路径时炸了")

    try:
        with _DropEnv(fake) as root:
            app_mod._register_drop(window, api)
            assert fake.handlers, "注册成功但没拿到 drop 回调，用例失去判断力"
            app_mod._dropped_paths = _boom
            _call_drop(fake.handlers[0], {"dataTransfer": {"files": [{"name": "甲书.epub"}]}})
            log_path = root / "huoban-error.log"
            text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    finally:
        app_mod._dropped_paths = original

    assert text, "取路径抛异常却没写日志"
    assert "拖放回调出错" in text, text
    assert "OSError" in text, f"日志没写异常类型：{text}"
    assert "还没取到路径" in text, f"状态写错（异常在取路径之前）：{text}"
    assert "已取到路径" not in text, f"两种状态写反了：{text}"
    assert not window.scripts, f"没取到路径却派发了 __onDropPath：{window.scripts}"
    assert not api.authorized, f"没取到路径却做了授权：{api.authorized}"


def case_ui_resize_check_refuses_to_run_without_a_url():
    """`tools/ui_resize_check.js` 不带页面地址时必须报错退出，不许打印「全过」。

    2026-11-23 开发者定。原行为是假绿：`urls` 是空数组 → 那个 `for` 一次都不跑
    → `total` 停在 0、`bad` 停在 0 → 打印「✓ 0 个尺寸全过」、退出码 0。
    什么都没测却报通过，是最坏的一种假绿 —— 它会让「今天回归过了」这句话变成谎言。

    这条用例**真跑 node**（不是读源码）：不带 URL 时脚本在启动浏览器之前就退出，
    所以不需要 CHROME、也不需要浏览器，跑得很快。机器上没有 node 时跳过而不是判失败
    （这支脚本只在开发机跑，不是产品运行时的依赖）。
    """
    import subprocess

    node = _resolve_node()

    script = Path(__file__).resolve().parents[1] / "tools" / "ui_resize_check.js"
    assert script.exists(), f"找不到脚本：{script}"
    proc = subprocess.run(
        [node, str(script)],
        capture_output=True, text=True, timeout=60,
        cwd=str(Path(__file__).resolve().parents[1]),
    )
    both = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode != 0, (
        "不带页面地址却退出码 0 —— 这支脚本什么都没测就会打印「全过」，"
        "属于假通过。必须在读到地址之前就报错退出。\n输出：" + both[:400]
    )
    assert "全过" not in both, (
        "不带页面地址时输出里出现了「全过」这种通过字样：\n" + both[:400]
    )
    assert "没有页面地址" in both, "报错信息要说清是缺页面地址，实际：" + both[:400]


def case_ui_resize_check_fails_a_size_where_nothing_was_measured():
    """某一档量到 0 个地标 = 这一档什么都没测到，必须判失败。

    2026-11-23 开发者定。原行为：页面打不开/地址写错/连不上时，所有选择器都匹配
    不到，`problems` 自然是空的 → 每一档都被判 `ok` → 打印「✓ 8 个尺寸全过」。
    只报「发现问题」不报「什么都没测到」，等于假绿。

    现在直接跑真的 `tools/ui_resize_check.js`：
      · 打不开的地址 → 0 个地标，必须 FAIL、退出码 1；
      · 真实 ui.html → 至少 2 个地标，必须 ok、退出码 0。
    只改内部名字或等价写法不会影响这两次实跑。
    """
    bad_url = (ROOT / "gui" / "不存在的页面.html").as_uri()
    bad = _run_resize_check(bad_url)
    assert bad.returncode == 1, (bad.returncode, bad.stdout[-1200:], bad.stderr[-600:])
    assert "FAIL" in bad.stdout, bad.stdout[-1200:]
    assert "0 个地标" in bad.stdout or "什么都没测到" in bad.stdout, bad.stdout[-1200:]

    good = _run_resize_check((ROOT / "gui" / "ui.html").as_uri())
    assert good.returncode == 0, (good.returncode, good.stdout[-1200:], good.stderr[-600:])
    assert "2 个地标" in good.stdout, good.stdout[-1200:]
    assert "✓ 1 个尺寸全过" in good.stdout, good.stdout[-1200:]


def case_product_dir_holds_only_the_product():
    """单文件输出：产物目录里只许有成品，中间态全在 work 区。

    todo/0.4.0.md 口径 5（乙方案）：`book.json`、`report.json`、`cover.png` /
    `back.png`、`images\\` 这些过程文件即使要留，也不许让用户看到。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()
        job = Job(job_id="single")
        api._run_build(job, session, {"title": "单文件", "fonts": False})
        assert job.error == "", job.error
        outdir = session.outdir
        names = sorted(p.name for p in outdir.iterdir())
        assert names == ["单文件.epub"], f"产物目录里不止成品：{names}"
        # 中间态必须还在（只是搬家，不是丢掉）
        assert (session.work / "book.json").is_file(), sorted(p.name for p in session.work.iterdir())


def case_build_clears_legacy_intermediates_from_the_product_dir():
    """升级前留在产物目录里的中间态，重跑时要清掉（否则"只有成品"只对新书成立）。

    实测踩到：0.4.0 之前的版本把 book.json / report.json / cover.png / back.png
    写在 `<书名>_gui` 里；升级后复用同一个目录时，那些旧文件还在，
    用户看到的产物目录仍然"不干净"。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        outdir = session.outdir
        # 造出"旧版本留下的中间态"
        for name in ("book.json", "report.json", "cover.png", "back.png"):
            (outdir / name).write_text("旧版本留下的", encoding="utf-8")
        (outdir / "images").mkdir(exist_ok=True)
        api = Api()
        job = Job(job_id="legacy")
        api._run_build(job, session, {"title": "旧残留", "fonts": False})
        assert job.error == "", job.error
        names = sorted(p.name for p in outdir.iterdir())
        assert names == ["旧残留.epub"], f"旧中间态没清干净：{names}"


def case_every_intermediate_name_is_declared():
    """构建完产物目录里除成品外的每个名字，都必须在 INTERMEDIATE_NAMES 里。

    这是「旧残留清理名单」的**自检**（管家 2026-11-26 定的机制）：名单只放
    `gui/api.py` 的一处常量，将来谁新增一个中间态文件而忘了登记，这条会红 ——
    不靠记性，也不设"谁维护"的悬空责任。

    做法：故意在产物目录里预置一批中间态（模拟将来多出的一种名字），打包一次，
    然后扫产物目录 —— 留下的任何非成品名字，只要不在名单内就报错。
    """
    import tempfile

    from gui.api import INTERMEDIATE_NAMES

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        outdir = session.outdir
        # 把名单里的每一个名字都摆进产物目录（含 images 目录）。
        for name in INTERMEDIATE_NAMES:
            p = outdir / name
            if name.endswith("/") or name == "images":
                p.mkdir(parents=True, exist_ok=True)
            else:
                p.write_text("旧中间态", encoding="utf-8")
        # 再摆一个"名单里没有的" —— 它必须**留着**（那是用户自己的文件，
        # 我们绝不递归删），所以只检查"我们认得的中间态被清掉了"，而不是
        # "目录里只剩成品"。
        stranger = outdir / "用户自己的笔记.txt"
        stranger.write_text("别动我", encoding="utf-8")

        api = Api()
        job = Job(job_id="decl")
        api._run_build(job, session, {"title": "自检", "fonts": False})
        assert job.error == "", job.error
        names = sorted(p.name for p in outdir.iterdir())
        # 成品 + 用户文件（sorted 按码位：用 U+7528 < 自 U+81EA）
        assert names == ["用户自己的笔记.txt", "自检.epub"], names
        # 用户文件没被动过
        assert stranger.read_text(encoding="utf-8") == "别动我"
        # 名单本身必须覆盖到这几个已知名字（防有人删行）
        for must in ("book.json", "report.json", "cover.png", "back.png", "images"):
            assert must in INTERMEDIATE_NAMES, f"名单漏了 {must}：{INTERMEDIATE_NAMES}"


def case_work_dir_survives_a_title_change_for_repackaging():
    """改书名重新打包要用同一份中间态（第 5 条约束 2）。

    书标识只由源文件路径算，所以改书名不会换 work 目录 —— 重跑走的是同一份
    `book.json` / `report.json`，而不是从头再洗一遍。
    """
    import tempfile

    from gui import workdir as wd

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        old = os.environ.get("HUOBAN_WORK_ROOT")
        try:
            os.environ["HUOBAN_WORK_ROOT"] = str(tmp / "work")
            src = tmp / "假书.txt"
            src.write_text("第一章 开\n\n正文。\n", encoding="utf-8")
            k1 = wd.book_key(src)
            # 同一个源文件、不同书名 → 同一个标识
            assert wd.book_key(src) == k1
            assert wd.work_dir(src) == wd.work_dir(src)
        finally:
            if old is None:
                os.environ.pop("HUOBAN_WORK_ROOT", None)
            else:
                os.environ["HUOBAN_WORK_ROOT"] = old


def case_report_survives_in_work_dir_for_later_review():
    """报告可复查（第 5 条约束 3）：report.json 搬到 work 区后仍能读。"""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()
        job = Job(job_id="report")
        api._run_build(job, session, {"title": "报告", "fonts": False})
        assert job.error == "", job.error
        # 真实导入会写 report.json（_run_import 负责）；这里模拟"清洗已完成"，
        # 所以自己补一份，验证的是"报告落在 work 区、能读回来"。
        (session.work / "report.json").write_text(
            json.dumps({"encoding": {"chosen": "utf-8"}, "chapters": {}}), encoding="utf-8")
        rp = session.work / "report.json"
        assert rp.is_file(), sorted(p.name for p in session.work.iterdir())
        data = json.loads(rp.read_text(encoding="utf-8"))
        assert isinstance(data, dict) and data, "报告读出来是空的"


def _recycle_record_contains(path: Path) -> bool:
    """在产物所在盘的 `$Recycle.Bin` 的 `$I` 记录里查原路径。"""
    root = Path(path.drive + "\\") / "$Recycle.Bin"
    if not root.is_dir():
        return False
    needle = os.path.realpath(path).casefold()
    for sid_dir in root.iterdir():
        if not sid_dir.is_dir():
            continue
        for record in sid_dir.glob("$I*"):
            try:
                text = record.read_bytes().decode("utf-16-le", errors="ignore").casefold()
            except OSError:
                continue
            if needle in text:
                return True
    return False


def case_discard_recycles_the_product_dir():
    """结果页的「取消」真的把产物目录送进回收站，不只返回 ok。"""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()
        job = Job(job_id="disc")
        api._run_build(job, session, {"title": "丢弃", "fonts": False})
        assert job.error == "", job.error
        api._jobs[job.job_id] = job
        api._sessions[job.job_id] = session
        r = api.discard(job.job_id)
        assert r.get("ok") is True, r
        assert not session.outdir.exists(), f"产物目录还在盘上：{session.outdir}"
        assert _recycle_record_contains(session.outdir), (
            f"回收站里查不到原路径记录：{session.outdir}"
        )


def case_repack_after_title_change_reuses_the_same_work_dir():
    """改书名重新打包要用**同一份**中间态，而且不新建 work 目录（第 5 条约束 2）。

    这是 case_work_dir_survives_a_title_change_for_repackaging 的集成版：
    那条只验了 workdir 的纯函数（标识只由路径算），没验「两次 build 之后
    work 目录里还是同一份 book.json」。真正的风险在后端：`_run_build` 若把
    中间态写到跟书名走的地方，改一次书名就会多一份、旧的再也用不上。
    """
    import tempfile

    from gui import workdir as wd

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        old = os.environ.get("HUOBAN_WORK_ROOT")
        try:
            root = tmp / "work"
            os.environ["HUOBAN_WORK_ROOT"] = str(root)
            src = tmp / "假书.txt"
            src.write_text("第一章 开\n\n正文。\n", encoding="utf-8")
            session = _fake_session(tmp)
            session.source = src
            session.work = wd.ensure(src)
            api = Api()

            job1 = Job(job_id="a")
            api._run_build(job1, session, {"title": "第一个书名", "fonts": False})
            assert job1.error == "", job1.error
            book1 = session.work / "book.json"
            assert book1.is_file(), sorted(p.name for p in session.work.iterdir())
            first_title = json.loads(book1.read_text(encoding="utf-8")).get("title")

            # 改书名再打一次
            job2 = Job(job_id="b")
            api._run_build(job2, session, {"title": "第二个书名", "fonts": False})
            assert job2.error == "", job2.error

            # work 目录没变、book.json 还是同一份（只是内容被更新）
            assert session.work == wd.work_dir(src), (session.work, wd.work_dir(src))
            again = json.loads(book1.read_text(encoding="utf-8")).get("title")
            assert again == "第二个书名", f"book.json 没跟着新书名更新：{again!r}"
            assert first_title != again, "两次书名应当不同，用例没造出差异"
            # work 区里只有这一个书的目录（没因改书名增生）
            dirs = [d.name for d in root.iterdir() if d.is_dir()]
            assert dirs == [wd.book_key(src)], f"改书名增生了 work 目录：{dirs}"
        finally:
            if old is None:
                os.environ.pop("HUOBAN_WORK_ROOT", None)
            else:
                os.environ["HUOBAN_WORK_ROOT"] = old


def case_report_path_points_at_the_work_dir_not_the_product_dir():
    """Payload 里的 report_path 必须指向 report.json 的**真实位置**（work 区）。

    单文件输出之后产物目录里没有 report.json 了，`report_path` 若还拼
    `outdir/report.json`，界面拿到的就是一个不存在的路径 —— 排查时点开是空的。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _fake_session(tmp)
        api = Api()
        job = Job(job_id="rp")
        api._run_build(job, session, {"title": "报告位置", "fonts": False})
        assert job.error == "", job.error
        rp = Path(job.payload["report_path"])
        assert rp.parent == session.work, f"report_path 没指向 work 区：{rp}"
        assert rp.name == "report.json", rp


def case_ui_every_button_has_a_listener():
    """每颗按钮都得有人监听。

    ③ 复核页栽在这里：`renderReview` 有定义、`setView("review")` 也只写在它
    内部，但 `#btn-review` 从来没挂过监听 —— 按钮亮着、点了没反应，整屏不可达。
    写完一个视图很容易漏掉「接电」，这条就是拿电笔挨个点一遍。
    """
    got = _rendered_dom(
        "",
        """
        var ids = Array.prototype.slice.call(document.querySelectorAll('[id^="btn-"]'))
          .map(function (e) { return e.id; })
          .filter(function (id, i, all) { return all.indexOf(id) === i; })
          .sort();
        var registered = window.__registeredListeners || [];
        var dead = ids.filter(function (id) {
          return !registered.some(function (r) { return r.id === id; });
        });
        return { ids: ids, count: ids.length, dead: dead };
        """,
        needs_fonts=False,
    )
    assert got["count"] >= 15, got
    assert got["dead"] == [], got


def case_ui_every_view_is_reachable():
    """`setView` 的每个目标都必须在 CSS 里登记过，反过来也要有人去。

    漏一个方向的后果不一样：CSS 里没登记 → 切过去一片空白；
    从来没人调用 → 那一屏是死的（复核页就是「没人调用」那一侧）。
    """
    src = _ui_source()
    declared = set(re.findall(r'body\[data-view="([a-z]+)"\]', src))
    reached = set(re.findall(r'setView\("([a-z]+)"\)', src))
    assert not (reached - declared), "切到了没登记的视图：" + repr(sorted(reached - declared))
    for view in ("result", "review", "meta", "done"):
        assert view in reached, "没有任何地方切到 " + view


def case_ui_done_page_keeps_its_payload():
    """完成页开头必须把 payload 记下来。

    这一行是那页所有按钮的命根子：「打开这本书」要 payload.epub、
    「打开所在目录」要 payload.epub || payload.outdir。漏了它，两个按钮
    一个静默 return、一个开错目录，后端辛苦算的 epub/stem/cover 全白给。
    """
    src = _ui_source()
    start = src.index("function renderDone(payload)")
    head = src[start : start + 900]
    assert "currentPayload = payload" in head, "renderDone 忘了记 payload"


def case_ui_done_page_has_no_azw3_row():
    """⑤ 页整行不要「另存」（2026-11-29 开发者定）：节点、填值、样式一起删。

    那一行原先成功时显示文件名与大小 —— 撞旧产物确认覆盖时露出的正是
    `.part-xxxxxxxx` 临时名；失败时它兼做提示。删掉后失败原因改由后端并进
    `payload.alerts`（见 `case_azw3_failure_reason_goes_into_the_done_alert_area`），
    界面只画告警区，不再读 `payload.azw3`。
    """
    got = _rendered_dom(
        """window.__renderDone({
          stem: "样本", title: "样本", author: "", chapters: 1,
          alerts: [{level: "loss", text: "AZW3 failed"}],
          azw3: "SHOULD_NOT_APPEAR", epub: "SHOULD_NOT_APPEAR.epub"
        });""",
        """
        var view = document.querySelector("#view-done");
        var alerts = document.querySelector("#d-alerts");
        return {
          noAzw3Row: !document.querySelector("#d-azw3-row"),
          noAzw3Node: !document.querySelector("#d-azw3"),
          noKindleCopy: !view.textContent.includes("Kindle 用"),
          noInjectedAzw3Output: !view.innerHTML.includes("SHOULD_NOT_APPEAR"),
          noDoneKvHidden: !document.querySelector(".done-kv[hidden]"),
          alertsExists: !!alerts,
          alertsVisible: !!alerts && !alerts.hidden,
          alertText: alerts ? alerts.textContent : "",
          kvCount: document.querySelectorAll("#view-done .done-kv").length
        };
        """,
    )
    for key in (
        "noAzw3Row", "noAzw3Node", "noKindleCopy", "noInjectedAzw3Output",
        "noDoneKvHidden", "alertsExists", "alertsVisible",
    ):
        assert got[key] is True, (key, got)
    assert "AZW3 failed" in got["alertText"], got
    assert got["kvCount"] == 2, got
    # Type-2 unobservable property: no uncalled helper; retained, not replaceable
    # by observing rendered output.
    assert "function bytes_human" not in _ui_source(), "没有调用方的大小换算函数还留着"


def case_ui_polling_respects_the_job_badge():
    """两处轮询都得认门牌，否则「取消」等于没取消。

    `stopPolling` 只清得掉 setTimeout，清不掉已经在飞的 promise —— 用户点了
    取消，三百毫秒后那个 promise 照样落地：done=false 就把轮询自己接回来，
    done=true 就把人弹回结果页。
    """
    src = _ui_source()
    n = src.count("jobId !== state.activeJobId")
    assert n >= 4, "轮询的门牌校验少了（then/catch 各一道，两处轮询共四道）：" + str(n)


def case_ui_has_no_external_links():
    """零外链。唯一允许出现的是 SVG 命名空间（内联 data URI 的必需属性）。

    这个界面是 html= 一次性注入的单文件，一旦引了外部资源，断网就白屏。
    """
    src = _ui_source()
    # 引号在这条正则里两头都要排掉，直接在源码里写会打架，拼出来。
    stop = chr(34) + chr(39) + "\\s<>"
    urls = re.findall("https?://[^" + stop + "]+", src)
    for url in urls:
        assert url == "http://www.w3.org/2000/svg", "出现了外链：" + url


def case_ui_is_one_lf_file():
    """单文件、只有一个 script 块、行尾全 LF。

    `html=_read_ui()` 只在 app.py 里注入一次；CRLF 混进来会让 `node --check`
    与所有按行 grep 的工具出怪事（本项目一直只认 LF）。
    """
    raw = (ROOT / "gui" / "ui.html").read_bytes()
    assert b"\r" not in raw, "ui.html 里混进了 CRLF"
    # 引擎源码同样必须纯 LF：Windows 的 write_text() 默认会把 \n 翻成 \r\n，
    # 上一轮 CRLF 事故只查了 ui.html，huoban/epub.py 与 huoban/fonts.py
    # 整份被写成 CRLF 没被发现（测试肥鱼的 e2e_lf.py 抓到，2026-11-28）。
    for rel in ("huoban/epub.py", "huoban/fonts.py", "huoban/kf8.py"):
        data = (ROOT / rel).read_bytes()
        assert b"\r" not in data, f"{rel} 混进了 CRLF"
    src = raw.decode("utf-8")
    assert src.count("<script") == 1, "script 块不止一个"
    assert "<link " not in src, "不该有 <link>（会引外部样式）"
    assert '<img src="http' not in src, "不该有远程图片"


# ---------- 首屏拖放：一团墨跟手（第 3 组） ----------
#
# 动效本身是 CSS，测试看不见画面；能钉住的是「三态的字都在」「分类只看 MIME」
# 「离开一定会清态」这三件会真正咬人的事 —— 少一个字，用户拖进来就只看到
# 一团墨和一句旧话；分类里混进扩展名判断，.txt 就会被误判成"不是书"；
# 清态漏一条路径，拖到框外墨团会一直挂在屏幕上。


def case_ui_drop_has_welcome_state():
    """悬停只有一个迎宾态：一团跟手的墨 + 「请松手」。

    2026-11-17 开发者定：拖拽悬停阶段读不到文件名（实测只有 types:["Files"]
    与 item.type，getAsFile()/webkitGetAsEntry() 都是 null），书/非书判不出来，
    所以不再分三档；拖文件进来只有这一句。
    """
    got = _rendered_dom(
        """
        (function () {
          document.body.setAttribute("data-view", "drop");
          var area = document.querySelector("#drop-area");
          area.removeAttribute("data-drop");
          var dt = new DataTransfer();
          dt.items.add(new File(["x"], "x.txt", {type: "text/plain"}));
          ["dragenter", "dragover"].forEach(function (name) {
            area.dispatchEvent(new DragEvent(name, {
              bubbles: true, cancelable: true, dataTransfer: dt, clientX: 100, clientY: 100
            }));
          });
        })();
        """,
        """
        return new Promise(function (resolve) {
          var started = performance.now();
          var sample = function () {
            var idle = document.querySelector(".drop-title .t-idle");
            var drag = document.querySelector(".drop-title .t-drag");
            var idleOpacity = idle ? getComputedStyle(idle).opacity : "missing";
            var dragOpacity = drag ? getComputedStyle(drag).opacity : "missing";
            if ((idleOpacity === "0" && dragOpacity === "1") || performance.now() - started > 2000) {
              var view = document.querySelector("#view-drop");
              resolve({
                dataDrop: document.querySelector("#drop-area").getAttribute("data-drop"),
                idleText: idle ? idle.textContent : "",
                dragText: drag ? drag.textContent : "",
                idleOpacity: idleOpacity,
                dragOpacity: dragOpacity,
                noOldBookCopy: !view.textContent.includes("书稿已得"),
                noOldOtherCopy: !view.textContent.includes("非书也"),
                noOldClasses: !document.querySelector(".t-book") && !document.querySelector(".t-other")
              });
              return;
            }
            setTimeout(sample, 25);
          };
          sample();
        });
        """,
    )
    assert got["dataDrop"] == "drag", got
    assert got["idleText"] == "把书拖到这里", got
    assert got["dragText"] == "请松手", got
    assert got["idleOpacity"] == "0", got
    assert got["dragOpacity"] == "1", got
    assert got["noOldBookCopy"] is True, got
    assert got["noOldOtherCopy"] is True, got
    assert got["noOldClasses"] is True, got


def case_ui_drop_does_not_classify_during_drag():
    """悬停期不许再按 MIME 判书/非书（0.2.3 新口径，2026-11-17）。

    实测：dragenter/dragover 里 getAsFile()/webkitGetAsEntry() 全是 null，
    .lnk 连 MIME 都没有 —— 判了也是猜。判词退场，交给松手后的流程。
    """
    got = _rendered_dom(
        """
        (function () {
          var area = document.querySelector("#drop-area");
          document.body.setAttribute("data-view", "drop");
          area.removeAttribute("data-drop");
          document.body.setAttribute("data-drop-active", "0");
          var reads = {mimeItemType: 0, getAsFile: 0, webkitGetAsEntry: 0};
          window.__dragReads = reads;
          var dt = new DataTransfer();
          var item = dt.items.add(new File(["x"], "x.docx", {type: "application/word"}));
          if (item) {
            var originalType = item.type;
            Object.defineProperty(item, "type", {
              configurable: true,
              get: function () { reads.mimeItemType++; return originalType; }
            });
            var originalGetAsFile = item.getAsFile.bind(item);
            item.getAsFile = function () { reads.getAsFile++; return originalGetAsFile(); };
            if (item.webkitGetAsEntry) {
              var originalEntry = item.webkitGetAsEntry.bind(item);
              item.webkitGetAsEntry = function () { reads.webkitGetAsEntry++; return originalEntry(); };
            }
          }
          function dispatch(name) {
            area.dispatchEvent(new DragEvent(name, {
              bubbles: true, cancelable: true, dataTransfer: dt, clientX: 100, clientY: 100
            }));
          }
          dispatch("dragenter");
          dispatch("dragover");
        })();
        """,
        """
        var area = document.querySelector("#drop-area");
        var view = document.querySelector("#view-drop");
        var forbiddenAttributes = ["data-kind", "data-verdict", "data-book", "data-other", "data-mime", "data-file-kind", "data-drop-kind", "data-drop-result"];
        return {
          dataDrop: area.getAttribute("data-drop"),
          dropActive: document.body.getAttribute("data-drop-active"),
          noExtraKindAttributes: forbiddenAttributes.every(function(name){ return !area.hasAttribute(name); }),
          noBookOtherVerdictCopy: !view.textContent.includes("书稿已得") && !view.textContent.includes("非书也"),
          noBookOtherClasses: !document.querySelector(".t-book") && !document.querySelector(".t-other"),
          reads: window.__dragReads
        };
        """,
    )
    assert got["dataDrop"] == "drag", got
    assert got["dropActive"] == "1", got
    assert got["noExtraKindAttributes"] is True, got
    assert got["noBookOtherVerdictCopy"] is True, got
    assert got["noBookOtherClasses"] is True, got
    reads = got["reads"]
    assert reads == {"mimeItemType": 0, "getAsFile": 0, "webkitGetAsEntry": 0}, got


def case_ui_drop_state_holds_until_verdict():
    """0.2.3 第 2 条：松手瞬间不许先跳回初始态，状态要撑到结论到达。

    根因：drop 监听无条件清态，而切屏要等 Python 回调 __onDropPath，
    中间隔着一次 JS→Python→JS 往返，界面会露一下「把书拖到这里」。

    三条要求（2026-11-14 口径，2026-11-17 迎宾态沿用）：
      1. drop 时若当前已是迎宾态（data-drop="drag"），**保持**到 __onDropPath；
      2. 兜底：600–800ms 内没等到 __onDropPath（拖的是网页文字/图片，Python
         取不到路径）就自己清态并复位墨团；
      3. __onDropPath 到达先取消定时器，别让它在下一屏里再动一次状态。
    另外「完全没表态」（state 为空）时仍应立即清掉，不留残影。
    """
    got = _rendered_dom(
        """
        (function () {
          document.body.setAttribute("data-view", "drop");
          var area = document.querySelector("#drop-area");
          area.removeAttribute("data-drop");
          document.body.setAttribute("data-drop-active", "0");
          window.__dt = new DataTransfer();
          window.__dt.items.add(new File(["x"], "x.txt", {type: "text/plain"}));
          window.__fire = function (name, relatedTarget) {
            document.querySelector("#drop-area").dispatchEvent(new DragEvent(name, {
              bubbles: true, cancelable: true, dataTransfer: window.__dt,
              clientX: 120, clientY: 80, relatedTarget: relatedTarget || null
            }));
          };
          window.__timeouts = [];
          var origSetTimeout = window.setTimeout;
          window.setTimeout = function (fn, ms) {
            window.__timeouts.push(ms);
            return origSetTimeout.call(this, fn, ms);
          };
        })();
        """,
        """
        return new Promise(function (resolve) {
          var area = document.querySelector("#drop-area");
          var body = document.body;
          var out = {};
          body.setAttribute("data-view", "result");
          window.__fire("dragenter");
          out.otherViewNoDrop = !area.hasAttribute("data-drop");
          body.setAttribute("data-view", "drop");

          var rect = area.getBoundingClientRect();
          window.__fire("dragenter");
          out.welcome = area.getAttribute("data-drop");
          out.active = body.getAttribute("data-drop-active");
          out.bloomSeatedAfterFirst = window.__getDropVars().bloomSeated;
          out.xIsPx = /^[\\d.]+px$/.test(area.style.getPropertyValue("--x"));
          out.yIsPx = /^[\\d.]+px$/.test(area.style.getPropertyValue("--y"));
          out.xFollows = Math.abs(parseFloat(area.style.getPropertyValue("--x")) - (120 - rect.left)) <= 1;
          out.yFollows = Math.abs(parseFloat(area.style.getPropertyValue("--y")) - (80 - rect.top)) <= 1;

          window.__fire("drop");
          out.holdsImmediately = area.getAttribute("data-drop");
          out.timerAfterDrop = window.__getDropVars().dropClearTimer !== null;
          window.__onDropPath("C:/x.txt");
          out.afterPath = area.getAttribute("data-drop");
          out.timerAfterPath = window.__getDropVars().dropClearTimer;
          out.bloomReset = window.__getDropVars().bloomSeated;
          window.__setView("drop");
          body.setAttribute("data-view", "drop");

          setTimeout(function () {
            // 导入的回包是异步的，可能又把视图切走；这一段测的是首屏拖放。
            window.__setView("drop");
            body.setAttribute("data-view", "drop");
            out.afterPathWait = area.getAttribute("data-drop");

            area.removeAttribute("data-drop");
            window.__fire("drop");
            out.unstatedDrop = area.getAttribute("data-drop");

            window.__fire("dragenter");
            window.__fire("dragleave", document.body);
            out.relatedTargetKeeps = area.getAttribute("data-drop");
            window.__fire("dragleave", null);
            out.dragleaveClears = area.getAttribute("data-drop");

            window.__timeouts = [];
            window.__fire("dragenter");
            window.__fire("drop");
            var start = performance.now();
            var iv = setInterval(function () {
              if (!area.getAttribute("data-drop")) {
                clearInterval(iv);
                out.fallbackClearAt = Math.round(performance.now() - start);
                out.fallbackDelays = window.__timeouts.slice();
                resolve(out);
              }
            }, 25);
            setTimeout(function () {
              if (out.fallbackClearAt === undefined) {
                clearInterval(iv);
                out.fallbackClearAt = null;
                resolve(out);
              }
            }, 1100);
          }, 900);
        });
        """,
    )
    assert got["otherViewNoDrop"] is True, got
    assert got["welcome"] == "drag", got
    assert got["active"] == "1", got
    assert got["bloomSeatedAfterFirst"] is True, got
    assert got["xIsPx"] is True and got["yIsPx"] is True, got
    assert got["xFollows"] is True and got["yFollows"] is True, got
    assert got["holdsImmediately"] == "drag", got
    assert got["timerAfterDrop"] is True, got
    assert got["afterPath"] is None, got
    assert got["timerAfterPath"] is None, got
    assert got["bloomReset"] is False, got
    assert got["afterPathWait"] is None, got
    assert got["unstatedDrop"] is None, got
    assert got["relatedTargetKeeps"] == "drag", got
    assert got["dragleaveClears"] is None, got
    assert got["fallbackClearAt"] is not None, got
    assert got["fallbackClearAt"] >= 600, got
    assert any(600 <= delay <= 800 for delay in got["fallbackDelays"]), got


def case_ui_drag_colors_come_from_cover_palette():
    """五支拖拽色必须来自封面色板 + 墨，深浅两档齐全（2026-11-17 定）。

    不是「随便找五个好看的颜色」：四支印色取自 `gui/cover.py` 的六套配色，
    用户之后挑封面会见到同一套；墨是兜底色。深浅各一档，跟着主题走。
    """
    src = _ui_source()
    m = re.search(r"state\.DRAG_COLORS = \[(.+?)\n  \];", src, re.DOTALL)
    assert m, "找不到五色表 DRAG_COLORS（或被改成了别处）"
    block = m.group(1).lower()

    # 浅色档：四支印色 + 墨
    lights = ("#a83a2e", "#2c6c5f", "#35577d", "#8e4b26", "#1b1d1e")
    # 深色档：提亮后的同一套
    darks = ("#d65e4d", "#6fa79a", "#8fb0d6", "#c98a5b", "#e8e4da")
    for hexv in lights + darks:
        assert hexv in block, "五色表少了这一档：" + hexv

    # 四支印色必须真在封面色板里（同源，不是新造）
    cover = (ROOT / "gui" / "cover.py").read_text(encoding="utf-8")
    for hexv in ("#2C6C5F", "#35577D", "#8E4B26"):
        assert hexv in cover, "这支色不在封面色板里：" + hexv

    # 不许出现通用软件的语义色
    for bad in ("#00ff00", "#ff0000", "#22c55e", "#ef4444"):
        assert bad not in block, "拖拽段里出现了通用语义色：" + bad


def case_ui_drop_first_frame_snaps_into_place():
    """第一次显形那一帧不许有位移过渡，否则墨团会从左上角飞过来。

    兜底的 --x/--y 是 50%，那是相对墨团自身 560px 算的，落在区域左上 280,280；
    带着 420ms 的 transform 过渡显形，第一眼就是"从别处飘到光标"。所以首次写
    坐标要挂 bloom-snap 关掉过渡，写完逼一次样式计算让坐标当场就位，再摘掉类。
    只钉实现不变量，不钉具体毫秒数。
    """
    got = _rendered_dom(
        """
        (function () {
          document.body.setAttribute("data-view", "drop");
          var area = document.querySelector("#drop-area");
          area.removeAttribute("data-drop");
          window.__dt = new DataTransfer();
          window.__dt.items.add(new File(["x"], "x.txt", {type: "text/plain"}));
          window.__fireAt = function (x, y) {
            document.querySelector("#drop-area").dispatchEvent(new DragEvent("dragover", {
              bubbles: true, cancelable: true, dataTransfer: window.__dt, clientX: x, clientY: y
            }));
          };
          window.__snapshots = [];
          var origGcs = window.getComputedStyle;
          window.getComputedStyle = function (el) {
            if (el && el.classList && el.classList.contains("bloom") && area.classList.contains("bloom-snap")) {
              var cs = origGcs.call(window, el);
              window.__snapshots.push({
                x: area.style.getPropertyValue("--x"),
                y: area.style.getPropertyValue("--y"),
                property: cs.transitionProperty,
                duration: cs.transitionDuration
              });
            }
            return origGcs.apply(window, arguments);
          };
        })();
        """,
        """
        var area = document.querySelector("#drop-area");
        var rect = area.getBoundingClientRect();
        var out = {};
        window.__fireAt(120, 80);
          out.seatedAfterFirst = window.__getDropVars().bloomSeated;
          out.snapRemovedAfterFirst = !area.classList.contains("bloom-snap");
          out.firstSnapshots = window.__snapshots.slice();
          out.firstX = area.style.getPropertyValue("--x");
          out.firstY = area.style.getPropertyValue("--y");
          out.firstXFollows = Math.abs(parseFloat(out.firstX) - (120 - rect.left)) <= 1;
          out.firstYFollows = Math.abs(parseFloat(out.firstY) - (80 - rect.top)) <= 1;

          window.__fireAt(200, 140);
          out.snapshotsAfterSecond = window.__snapshots.length;
          out.secondX = area.style.getPropertyValue("--x");
          out.secondXFollows = Math.abs(parseFloat(out.secondX) - (200 - rect.left)) <= 1;

          window.__fireAt(200, 140);
        area.dispatchEvent(new DragEvent("drop", {
          bubbles: true, cancelable: true, dataTransfer: window.__dt
        }));
        out.dropScheduledTimer = window.__getDropVars().dropClearTimer !== null;
        area.dispatchEvent(new DragEvent("dragleave", {
          bubbles: true, cancelable: true, dataTransfer: window.__dt, relatedTarget: null
        }));
        out.seatedAfterDrop = window.__getDropVars().bloomSeated;

          area.classList.add("bloom-snap");
          var cs = getComputedStyle(document.querySelector(".bloom"));
          out.manualProperty = cs.transitionProperty;
          out.manualDuration = cs.transitionDuration;
        area.classList.remove("bloom-snap");
        return out;
        """,
    )
    assert got["seatedAfterFirst"] is True, got
    assert got["snapRemovedAfterFirst"] is True, got
    assert len(got["firstSnapshots"]) == 1, got
    snap = got["firstSnapshots"][0]
    assert snap["property"] == "opacity", got
    assert snap["duration"] in ("0.1s", "0.18s", "0.28s"), got
    assert got["firstXFollows"] is True and got["firstYFollows"] is True, got
    assert got["snapshotsAfterSecond"] == 1, got
    assert got["secondXFollows"] is True, got
    assert got["dropScheduledTimer"] is True, got
    assert got["seatedAfterDrop"] is False, got
    assert got["manualProperty"] == "opacity", got
    assert got["manualDuration"] in ("0.1s", "0.18s", "0.28s"), got


def case_ui_drag_office_docs_get_no_verdict():
    """办公文档拖进来也不再单独判「非书也」：悬停只有迎宾态。

    2026-11-17 起悬停期不分类，办公文档和别的文件走同一条路：迎宾 → 松手 →
    Python 按后缀拒。这条钉住「不许偷偷把办公文档的判词加回来」。
    """
    got = _rendered_dom(
        'document.body.setAttribute("data-view", "drop");',
        """
        var area = document.querySelector("#drop-area");
        var view = document.querySelector("#view-drop");
        var samples = [
          ["x.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
          ["x.xlsx", "application/vnd.ms-excel"],
          ["x.pptx", "application/vnd.ms-powerpoint"],
          ["x.odt", "application/vnd.oasis.opendocument.text"],
          ["x.wps", "application/kswps"]
        ];
        var results = samples.map(function (pair) {
          area.removeAttribute("data-drop");
          var dt = new DataTransfer();
          dt.items.add(new File(["x"], pair[0], {type: pair[1]}));
          ["dragenter", "dragover"].forEach(function (name) {
            area.dispatchEvent(new DragEvent(name, {
              bubbles: true, cancelable: true, dataTransfer: dt, clientX: 100, clientY: 100
            }));
          });
          return {
            name: pair[0],
            state: area.getAttribute("data-drop"),
            bookCopy: view.textContent.includes("书稿已得"),
            otherCopy: view.textContent.includes("非书也"),
            bookClass: !!document.querySelector(".t-book"),
            otherClass: !!document.querySelector(".t-other")
          };
        });
        return {results: results};
        """,
    )
    assert len(got["results"]) == 5, got
    for row in got["results"]:
        assert row["state"] == "drag", row
        assert row["bookCopy"] is False, row
        assert row["otherCopy"] is False, row
        assert row["bookClass"] is False, row
        assert row["otherClass"] is False, row


def case_ui_drag_without_files_type_is_silent():
    """拖的不是文件（网页选中文字）就不表态：不摆墨团、不改字。

    悬停期只剩一个可靠信号：types 里有没有 "Files"（实测：拖文件一定有；
    拖网页里选中的文字没有）。没有就返回。
    """
    src = _ui_source()
    fn = src[src.find("function isFileDrag"):src.find("function placeBloom")]
    assert '"Files"' in fn, "没有按 Files 判「是不是拖文件」"
    assert "dt.types" in fn, "没读 dt.types"
    drag = src[src.find('["dragenter", "dragover"].forEach'):]
    drag = drag[:drag.find('["dragleave", "dragend"].forEach')]
    i_guard = drag.find("if (!isFileDrag(ev.dataTransfer)) { return; }")
    i_set = drag.find('setDropState("drag")')
    assert i_guard >= 0 and i_set >= 0, "拖拽主循环缺了「判是不是文件」或「改状态」"
    assert i_guard < i_set, "信息不足时没在改状态之前返回"
    assert drag.find("placeBloom(ev)") > i_guard, "没文件的拖拽也在摆墨团"


def case_ui_drag_page_text_is_not_a_book():
    """选中文字不带 "Files"：走同一条「不表态」的路（0.2.3 新口径）。

    旧实现在 dt.types 里排 text/plain 等名单；现在只看有没有 "Files"，
    名单连同 MIME 判据一起退场 —— 这条钉住名单不许默默回来。
    """
    got = _rendered_dom(
        'document.body.setAttribute("data-view", "drop");',
        """
        var area = document.querySelector("#drop-area");
        var view = document.querySelector("#view-drop");
        area.removeAttribute("data-drop");
        var dt = new DataTransfer();
        dt.items.add("hello", "text/plain");
        ["dragenter", "dragover"].forEach(function (name) {
          area.dispatchEvent(new DragEvent(name, {
            bubbles: true, cancelable: true, dataTransfer: dt, clientX: 100, clientY: 100
          }));
        });
        area.dispatchEvent(new DragEvent("drop", {
          bubbles: true, cancelable: true, dataTransfer: dt
        }));
        return {
          dataDrop: area.getAttribute("data-drop"),
          dropActive: document.body.getAttribute("data-drop-active"),
          bookCopy: view.textContent.includes("书稿已得"),
          otherCopy: view.textContent.includes("非书也"),
          bookClass: !!document.querySelector(".t-book"),
          otherClass: !!document.querySelector(".t-other")
        };
        """,
    )
    assert got["dataDrop"] is None, got
    assert got["dropActive"] in (None, "0"), got
    assert got["bookCopy"] is False, got
    assert got["otherCopy"] is False, got
    assert got["bookClass"] is False, got
    assert got["otherClass"] is False, got


def case_ui_drag_exe_and_json_get_no_verdict():
    """Exe / json 不再单独判：悬停只有迎宾态，松手后由 Python 拒。

    2026-11-17 起判词退场；这条钉住 MIME 黑名单不许加回来。
    """
    got = _rendered_dom(
        'document.body.setAttribute("data-view", "drop");',
        """
        var area = document.querySelector("#drop-area");
        var view = document.querySelector("#view-drop");
        var samples = [
          ["x.exe", "application/x-msdownload"],
          ["x.json", "application/json"],
          ["x.msi", "application/x-msi"],
          ["x.zip", "application/zip-compressed"]
        ];
        var results = samples.map(function (pair) {
          area.removeAttribute("data-drop");
          var dt = new DataTransfer();
          dt.items.add(new File(["x"], pair[0], {type: pair[1]}));
          ["dragenter", "dragover"].forEach(function (name) {
            area.dispatchEvent(new DragEvent(name, {
              bubbles: true, cancelable: true, dataTransfer: dt, clientX: 100, clientY: 100
            }));
          });
          return {
            name: pair[0],
            state: area.getAttribute("data-drop"),
            bookCopy: view.textContent.includes("书稿已得"),
            otherCopy: view.textContent.includes("非书也"),
            bookClass: !!document.querySelector(".t-book"),
            otherClass: !!document.querySelector(".t-other")
          };
        });
        return {results: results};
        """,
    )
    assert len(got["results"]) == 4, got
    for row in got["results"]:
        assert row["state"] == "drag", row
        assert row["bookCopy"] is False, row
        assert row["otherCopy"] is False, row
        assert row["bookClass"] is False, row
        assert row["otherClass"] is False, row


def case_ui_drag_color_is_stable_within_one_drag():
    """一次拖拽只抽一次色：dragover 不许重抽（跳色像故障）。

    抽色挂在「还没进迎宾态」这个守卫里；整段拖拽 data-drop 一直是 "drag"，
    所以只会抽一次。
    """
    src = _ui_source()
    drag = src[src.find('["dragenter", "dragover"].forEach'):]
    drag = drag[:drag.find('["dragleave", "dragend"].forEach')]
    assert drag.count("pickDragTone();") == 1, "抽色没有限制在一次"
    i_pick = drag.find("pickDragTone();")
    i_guard = drag.find('if (area.getAttribute("data-drop") !== "drag")')
    assert 0 <= i_guard < i_pick, "没有「已在迎宾态就不重抽」的守卫"


# 已取消：`m-fonts` 单本勾 + `fontsTouched` + `fontstick` 场景都不存在了（0.4.6）。


# W173/0.4.6：④ 页「内嵌字体」勾已取消（`m-fonts`/`fontsTouched` 不存在），
# 付梓直接读偏好页 `#pf-fonts`；原 `case_ui_font_untouched_sends_null_to_the_build` 删除。
# 偏好页开关（`#pf-fonts` 能改 → 落盘 → 重开仍是该值）的覆盖在 `e2e_ui.py` 的替身场景。


def case_ui_azw3_tick_initial_comes_from_the_backend():
    """④ 页那个 AZW3 勾的初值从 `app_info().azw3_tick.checked` 拿，不写死。

    为什么必须这样：偏好里「只出 AZW3」和「EPUB+AZW3」两档都该勾上，
    「EPUB」档不勾。界面若还写死 `checked = false`（0.4.0 之前的样子），
    用户在偏好里选了「两个都要」、进 ④ 页什么都不动 → 只拿到 EPUB。
    规则只许在 `prefs.outputs_for()` / `azw3_checkbox()` 一处实现，
    界面只负责把后端给的初值摆上去。
    """
    got = _rendered_dom(
        "",
        """
        return (async function () {
          var box = document.querySelector("#m-azw3");
          var row = document.querySelector("#m-azw3-row");
          var out = {};
          var waitFor = function (predicate) {
            return new Promise(function (resolve) {
              var started = performance.now();
              var tick = function () {
                if (predicate() || performance.now() - started > 1000) { resolve(); return; }
                setTimeout(tick, 20);
              };
              tick();
            });
          };
          window.__setAzw3Tick({checked: true, locked: false});
          window.__renderMeta({});
          await waitFor(function () { return box.checked && box.getAttribute("aria-disabled") === "false"; });
          out.unlockedChecked = box.checked;
          out.unlockedAria = box.getAttribute("aria-disabled");
          out.unlockedFixed = row.classList.contains("is-fixed");
          window.__setAzw3Tick({checked: true, locked: true});
          window.__renderMeta({});
          await waitFor(function () { return box.getAttribute("aria-disabled") === "true" && row.classList.contains("is-fixed"); });
          out.lockedChecked = box.checked;
          out.lockedAria = box.getAttribute("aria-disabled");
          out.lockedFixed = row.classList.contains("is-fixed");
          window.__setAzw3Tick({checked: false, locked: false});
          window.__renderMeta({});
          await waitFor(function () { return !box.checked && box.getAttribute("aria-disabled") === "false"; });
          out.offChecked = box.checked;
          out.offAria = box.getAttribute("aria-disabled");
          return out;
        })();
        """,
    )
    assert got["unlockedChecked"] is True, got
    assert got["unlockedAria"] == "false", got
    assert got["unlockedFixed"] is False, got
    assert got["lockedChecked"] is True, got
    assert got["lockedAria"] == "true", got
    assert got["lockedFixed"] is True, got
    assert got["offChecked"] is False, got
    assert got["offAria"] == "false", got


def case_ui_azw3_locked_tick_uses_no_disabled():
    """`locked` 为真时**不许**用 `disabled`（设计实测过的实现口径）。

    原生 `disabled` 会把已勾的框画成灰底白勾（最深像素 `#1B1D1E` → `#CBC9C5`），
    看着像没勾上，意思正好说反。做法是保留 `checked`、吃掉点击、
    那一行的 `cursor` 设 `default`，且**界面上**不给任何提示文字。

    注意：允许代码注释里出现这个说法（注释不是界面）；这里查的是
    会送到用户眼前的东西 —— 文本节点与 title 属性。
    """
    src = _ui_source()
    css = src[:src.find("</style>")]
    # 必须有一条针对「锁死的勾」的样式，且是 cursor: default
    assert "cursor: default" in css, "锁死的勾没有 cursor:default（唯一允许的暗示）"
    # 锁死那段不许碰 disabled
    i = src.find("applyAzw3Tick")
    assert i >= 0, "找不到 applyAzw3Tick"
    seg = src[i:i + 1200]
    assert ".disabled = true" not in seg, "applyAzw3Tick 里用了 disabled"

    # 界面上不许出现说明文字：把注释与 <style> 去掉再查
    body = src[src.find("</style>"):]
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    body = re.sub(r"//[^\n]*", "", body)
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.DOTALL)
    for banned in ("已在偏好", "不可取消", "偏好页里设"):
        assert banned not in body, f"界面上多出了说明文字：{banned}"
    # 那个勾那一行也不许有 title（设计：不加悬停提示）
    row = body[body.find('id="m-azw3"'):]
    row = row[:row.find("</label>")]
    assert "title=" not in row, "那个勾上加了悬停提示"


def case_ui_azw3_locked_swallows_the_click():
    """锁死时点方块、点说明文字都不改状态 —— 在真浏览器里点，不读源码字符串。

    行为（2026-11-28 开发者定）：偏好是「只出 AZW3」时，④ 页那个勾是锁定态，
    点小方块、再点一次、点旁边文字，勾都不能变。旧用例断言的是
    `preventDefault` / `azw3Tick.checked` / `m-azw3-row` 这些源码片段：
    把拦截逻辑删了、字符串还在，它照样绿；改个变量名它反而红。

    证据在 `tools/e2e_ui.py` 的 tick 场景（真 headless Chrome 里点）：
    `④ 页锁定档点不掉（偏好 azw3）` 这一项就是它。
    """
    _assert_scenario_ok("tick", "④ 页锁定档点不掉（偏好 azw3）")
    # 对照：可取消的档点了要能变，证明上面那条不是「点哪儿都不动」的假绿。
    _assert_scenario_ok("tick", "④ 页未锁定档可取消（偏好 epub）")


def case_ui_azw3_sends_the_real_tick_state():
    """`startBuild` 送 `azw3` 时必须用勾的**真实状态**，不再是写死的 false。

    过渡期那条（界面始终送 false）在这条接上之后就该消失：
    偏好 `epub+azw3` + 界面不勾 → 用户确实说了不要，只出 EPUB；
    偏好 `epub+azw3` + 界面默认勾上（后端给的初值） → 两个都出。
    """
    src = _ui_source()
    start = src[src.find("function startBuild"):]
    start = start[:start.find("busyEnter")]
    assert 'azw3: state.el("m-azw3").checked' in start, \
        "startBuild 没送真实的勾选状态"
    assert "azw3: false" not in start, "还在写死 false"


def case_ui_no_longer_gates_azw3_on_calibre():
    """AZW3 是内置能力：界面不再有「没装 Calibre 就置灰」的分支。

    2026-11-28 切自研 KF8 后，`app_info().azw3` 恒为 True；旧分支（探测外部
    Calibre、false 时 `disabled` + 说明）必须删掉，否则界面里还留着「装
    Calibre」的文案，跟实际能力矛盾。`locked`（已定、归偏好页管）是另一件事，
    仍按偏好走。
    """
    got = _rendered_dom(
        """
        (function () {
          window.__setAzw3Tick({checked: true, locked: true});
          window.__appInfo = {azw3: false};
          window.__renderMeta({});
        })();
        """,
        """
        return new Promise(function (resolve) {
          var box = document.querySelector("#m-azw3");
          var row = document.querySelector("#m-azw3-row");
          var view = document.querySelector("#view-meta");
          var started = performance.now();
          var sample = function () {
            var done = box.getAttribute("aria-disabled") === "true" && row.classList.contains("is-fixed");
            if (done || performance.now() - started > 1500) {
              resolve({
                disabledEvenWhenCapabilityFalse: box.disabled,
                calibreCopyVisible: view.textContent.includes("Calibre") || view.textContent.includes("没装"),
                lockedAria: box.getAttribute("aria-disabled"),
                lockedFixed: row.classList.contains("is-fixed"),
                checked: box.checked
              });
              return;
            }
            setTimeout(sample, 25);
          };
          sample();
        });
        """,
    )
    assert got["disabledEvenWhenCapabilityFalse"] is False, got
    assert got["calibreCopyVisible"] is False, got
    assert got["lockedAria"] == "true", got
    assert got["lockedFixed"] is True, got
    assert got["checked"] is True, got

    from gui.api import Api

    info = Api().app_info()
    assert info["azw3"] is True, f"app_info().azw3 不再恒真：{info['azw3']}"
    # locked 仍按偏好算（与能力无关）
    assert set(info["azw3_tick"]) == {"checked", "locked"}, info["azw3_tick"]


def case_ui_click_area_is_the_frame_inside():
    """首屏只有裁切线围出的框能点（0.2.2 第 4 条）。

    以前整个窗口接 click，点哪儿都弹文件选择框，看着像满屏都是按钮。现在挂一个
    与 .marks 同一尺寸的透明热区 #drop-hot：框里是手型光标、点一下弹框；框外
    什么都不发生。「关于」按钮在框外，仍是独立按钮；标题字不吃鼠标，点字要落到
    底下的热区。
    """
    render = 'window.__setView("drop");'
    evaluate = """
        var area = document.querySelector("#drop-area");
        var hot = document.querySelector("#drop-hot");
        var marks = document.querySelector("#drop-area .marks");
        var title = document.querySelector(".drop-title");
        var ar = area.getBoundingClientRect();
        var hr = hot.getBoundingClientRect();
        var mr = marks.getBoundingClientRect();
        var cs = getComputedStyle(document.querySelector(".marks i"));
        var focusRule = "";
        Array.prototype.forEach.call(document.styleSheets, function (sheet) {
          try {
            Array.prototype.forEach.call(sheet.cssRules, function (rule) {
              if (rule.selectorText === "#drop-hot:focus-visible") { focusRule = rule.style.cssText; }
            });
          } catch (e) {}
        });
        var kids = Array.prototype.slice.call(area.children);
        var iHot = kids.indexOf(hot), iRipple = kids.indexOf(area.querySelector(".ripple")), iMarks = kids.indexOf(marks);

        window.__calls = [];
        hot.click();
        var hotClicks = window.__calls.filter(function (c) { return c.method === "pick_file"; }).length;
        window.__calls = [];
        area.click();
        var areaClicks = window.__calls.filter(function (c) { return c.method === "pick_file"; }).length;

        window.__calls = [];
        hot.focus();
        var enter = new KeyboardEvent("keydown", {key: "Enter", bubbles: true, cancelable: true});
        hot.dispatchEvent(enter);
        var enterCalls = window.__calls.filter(function (c) { return c.method === "pick_file"; }).length;
        window.__calls = [];
        var space = new KeyboardEvent("keydown", {key: " ", bubbles: true, cancelable: true});
        hot.dispatchEvent(space);
        var spaceCalls = window.__calls.filter(function (c) { return c.method === "pick_file"; }).length;

        return {
          hotMatchesHover: hot.matches(":hover"),
          hoverColor: cs.borderTopColor,
          hotPosition: getComputedStyle(hot).position,
          hotCursor: getComputedStyle(hot).cursor,
          insetTop: Math.round(hr.top - ar.top),
          insetLeft: Math.round(hr.left - ar.left),
          insetRight: Math.round(ar.right - hr.right),
          insetBottom: Math.round(ar.bottom - hr.bottom),
          sameBoxAsMarks: Math.abs(hr.left - mr.left) <= 0.5 && Math.abs(hr.top - mr.top) <= 0.5
            && Math.abs(hr.width - mr.width) <= 0.5 && Math.abs(hr.height - mr.height) <= 0.5,
          areaCursor: getComputedStyle(area).cursor,
          titlePointerEvents: getComputedStyle(title).pointerEvents,
          orderOk: iRipple >= 0 && iRipple < iHot && iHot < iMarks,
          ariaHidden: hot.getAttribute("aria-hidden"),
          role: hot.getAttribute("role"),
          tabindex: hot.getAttribute("tabindex"),
          focusRule: focusRule,
          hotClicks: hotClicks,
          areaClicks: areaClicks,
          enterCalls: enterCalls,
          spaceCalls: spaceCalls,
          enterPrevented: enter.defaultPrevented,
          spacePrevented: space.defaultPrevented
        };
        """
    got = _rendered_dom(render, evaluate, hover="#drop-hot", color_scheme="light")
    assert got["hotMatchesHover"] is True, got
    assert got["hoverColor"] == "rgb(27, 29, 30)", got
    assert got["hotPosition"] == "absolute", got
    assert got["hotCursor"] == "pointer", got
    assert (got["insetTop"], got["insetLeft"], got["insetRight"], got["insetBottom"]) == (40, 40, 40, 40), got
    assert got["sameBoxAsMarks"] is True, got
    assert got["areaCursor"] != "pointer", got
    assert got["titlePointerEvents"] == "none", got
    assert got["orderOk"] is True, got
    assert got["ariaHidden"] is None, got
    assert got["role"] == "button", got
    assert got["tabindex"] == "0", got
    assert "outline" in got["focusRule"] and "outline: none" not in got["focusRule"], got
    assert got["hotClicks"] == 1, got
    assert got["areaClicks"] == 0, got
    assert got["enterCalls"] == 1, got
    assert got["spaceCalls"] == 1, got
    assert got["enterPrevented"] is True, got
    assert got["spacePrevented"] is True, got
    # 深色主题：同一套几何与交互，悬停描边换成深色下的 --ink（#E8E4DA）。
    dark = _rendered_dom(render, evaluate, hover="#drop-hot", color_scheme="dark")
    assert dark["hotMatchesHover"] is True, dark
    assert dark["hoverColor"] == "rgb(232, 228, 218)", dark
    assert (dark["insetTop"], dark["insetLeft"], dark["insetRight"], dark["insetBottom"]) == (40, 40, 40, 40), dark
    assert dark["sameBoxAsMarks"] is True, dark
    assert dark["hotClicks"] == 1 and dark["areaClicks"] == 0, dark


def case_ui_font_initial_follows_the_prefs_page():
    """内嵌字体只由偏好页全局定（0.4.6）；④ 页已没有 `m-fonts` 勾。

    旧做法（原书带字体才勾 / TXT 一律勾 / ④ 页单本覆盖）会让 ④ 页永远盖住偏好页：
    用户在偏好页关掉内嵌字体，转出来照样带字体，那一项等于白设。
    现在内嵌与否**只由偏好页 `#pf-fonts` 全局定**，付梓时直接读偏好值；
    `gui/ui.html` 里 `m-fonts` 零命中，`fontsTouched` 不存在。
    """
    got = _rendered_dom(
        """
        (function () {
          window.__renderMeta({meta: {title: "书名", author: "作者", language: "zh-CN"}});
          window.__setCurrentJob("j1");
          window.__calls = [];
          window.__startBuild();
        })();
        """,
        """
        var call = window.__calls.filter(function (c) { return c.method === "build_epub"; }).pop();
        var meta = call ? call.args[1] : {};
        return {
          metaFontsAbsent: !Object.prototype.hasOwnProperty.call(meta, "fonts"),
          mFontsAbsent: !document.querySelector("#m-fonts"),
          pfFontsExists: !!document.querySelector("#pf-fonts")
        };
        """,
    )
    assert got["metaFontsAbsent"] is True, got
    assert got["mFontsAbsent"] is True, got
    assert got["pfFontsExists"] is True, got


# ---------- 第 1 组：整本糊行默认拒收 + 「仍然继续」口子 ----------


def _one_line_book_text() -> str:
    sentence = "他还记得那一天的情景，风很大，吹得窗棂一直在响。"
    return "".join(f"第{i}章 标题　{sentence * 8}" for i in range(1, 30))


def _poll_job(api: Api, job_id: str, rounds: int = 2000) -> dict:
    for _ in range(rounds):
        p = api.job_poll(job_id)
        if p["done"]:
            return p
        time.sleep(0.02)
    raise AssertionError("worker 没在预期时间内结束：" + job_id)


def case_one_line_book_is_rejected_with_a_continue_exit():
    """整本糊成一行：默认拒收，错误页必须能亮出「仍然继续」。

    铁律是不给没有换行的文本猜分段/断句，但规则不可能全对 —— 误判一次
    就把用户挡在门外很难受，所以拒收只立一道**默认**墙，job_poll 要带回
    can_continue，前端据此显示出口。拒收发生在写盘之前：一个字节都不该落。
    """
    root = _tmp_root("oneline-reject")
    src = root / "糊行书.txt"
    src.write_text(_one_line_book_text(), encoding="utf-8")
    api = Api()
    job_id = api.import_file(str(src))["job_id"]
    p = _poll_job(api, job_id)

    assert p["error"], "糊行书不该被当成成功导入"
    assert p["payload"] is None
    assert p["error_title"] == "这个文件不能处理", p["error_title"]
    assert p["can_continue"] is True, "默认拒收必须给口子"
    assert "整本书几乎都糊在一两个超长行里" in p["error"], p["error"]
    assert "仍然继续" in p["error"], p["error"]
    assert "回原文把换行修好" in p["error"], p["error"]
    # 一个字节都没写盘：session 还没拿到结果，也没有产物目录
    session = api._sessions[job_id]
    assert session.result is None
    assert session.outdir is None
    assert not list(root.glob("*_gui*")), "拒收了却已经建了产物目录"


def case_force_import_reruns_the_rejected_book():
    """点「仍然继续」：同一个 Session 挂旗子重跑，这次照旧清洗成书。

    旗子挂 Session.extra 而不是 adjust（clean.py 的 ADJUST_KEYS 只认三个键，
    多一个就 ValueError），且新 job_id 必须重新登记会话，否则后面 review /
    build_epub 全说「会话不在了」。
    """
    root = _tmp_root("oneline-force")
    src = root / "糊行书.txt"
    src.write_text(_one_line_book_text(), encoding="utf-8")
    api = Api()
    old_id = api.import_file(str(src))["job_id"]
    assert _poll_job(api, old_id)["can_continue"] is True

    r = api.force_import(old_id)
    assert r.get("job_id"), r
    new_id = r["job_id"]
    assert new_id != old_id, "重跑必须用新 job_id，前端才能重新轮询"
    q = _poll_job(api, new_id)
    assert not q["error"], q["error"]
    assert q["can_continue"] is False
    assert q["payload"] is not None, "「仍然继续」之后要照旧出结果页"
    assert q["payload"]["oneline"]["suspected"] is True
    assert q["payload"]["chapters"]["count"] == 0
    # 同一份会话、旗子挂上了、新 id 在会话表里
    assert api._sessions[new_id] is api._sessions[old_id]
    assert api._sessions[new_id].extra.get("force_one_line") is True
    assert api._sessions[new_id].result is not None


def case_normal_book_is_not_rejected_by_one_line_gate():
    """正常书不该被糊行闸门误拦（判据是 0 章 + 超长行，缺一不可）。"""
    root = _tmp_root("oneline-normal")
    src = root / "正常书.txt"
    src.write_text(
        "《正常书》\n作者：某人\n\n第一章　开\n\n正文第一段。\n\n"
        "第二章　终\n\n正文第二段。\n",
        encoding="utf-8",
    )
    api = Api()
    p = _poll_job(api, api.import_file(str(src))["job_id"])
    assert not p["error"], p["error"]
    assert p["can_continue"] is False
    assert p["payload"]["chapters"]["count"] == 2


def case_is_one_line_book_only_when_zero_chapters_and_suspected():
    """纯判据：切出章节就不拦，没超长行也不拦。

    基线 book05 曾出现 suspected 为真而全书正常（正文里引用了几个章节号），
    收紧后 suspected 只认超长行，但这里把两道闸门都钉住，防的是哪天有人
    把「有章节」那道去掉、把正常书挡在门外。
    """
    class _Book:
        def __init__(self, chapters):
            self.chapters = chapters

    true_report = {"oneline": {"suspected": True, "long_line_count": 1}}
    false_report = {"oneline": {"suspected": False, "long_line_count": 0}}
    assert Api._is_one_line_book(_Book([]), true_report) is True
    assert Api._is_one_line_book(_Book([]), false_report) is False
    assert Api._is_one_line_book(_Book([1]), true_report) is False
    assert Api._is_one_line_book(_Book([]), {}) is False


def case_toc_empty_prefix_has_a_readable_exit_in_alerts():
    """目录残留：告警简报、复核页「切章」行、详情三处都得说人话。

    只认和报告、一行都不删 —— 用例同时钉住 dropped.toc == 0。
    """
    text = (
        "第一章 楔子\n\n第二章 出海\n\n第三章 归途\n\n"
        "第一章 楔子\n\n他走进了屋子，天已经黑了。\n"
    )
    report = clean_text(text, source="x.txt").report
    session = _session_for(text, name="目录残留.txt")

    assert report["dropped"]["toc"] == 0, "报了出口就偷偷删行"
    codes = [it["code"] for it in report["warning_items"]]
    assert "toc_empty_prefix" in codes, codes
    assert _ALERT_BRIEF["toc_empty_prefix"].format(n=3) == "开头 3 章只有标题、没有正文"

    rows = _rows_chap(report)
    hits = [r for r in rows if r.get("code") == "toc_empty_prefix"]
    assert len(hits) == 1, rows
    assert hits[0]["tag"] == "切章"
    assert "开头 3 章" in hits[0]["tx"], hits[0]

    detail = _detail_chap(session, hits[0])
    assert detail["left"], "左边该列出那几张空壳章"
    assert "一条都没删" in detail["prose"], detail["prose"]
    assert "回原文把开头那段目录删掉" in detail["prose"], detail["prose"]


def case_toc_empty_prefix_detail_lists_only_the_opening_run():
    """复核页左侧只列「开头连续那一段」空壳，正文中间另有空章不许混进来
    （review c，与 clean.py 的 _toc_like_empty_prefix 同口径）。
    """
    from huoban.model import Book, Chapter, Paragraph

    chapters = [
        Chapter(title="目录一", number=1, paragraphs=[]),
        Chapter(title="目录二", number=2, paragraphs=[]),
        Chapter(title="正文", number=3, paragraphs=[Paragraph(kind="body", text="他走进了屋子。")]),
        Chapter(title="中间空章", number=4, paragraphs=[]),
    ]
    book = Book(title="t", author="", encoding="utf-8", source="x.txt",
                chapters=chapters, front_matter=[], tail_matter=[])
    session = _session_for()
    session.result.book = book
    session.result.report = {"samples": {}}
    detail = _detail_chap(session, {"code": "toc_empty_prefix"})
    titles = [it["t"] for it in detail["left"]]
    assert titles == ["目录一", "目录二"], titles


def case_error_page_wires_the_continue_button():
    """错误页「仍然继续」：DOM、showError 出口、poll 触发、按钮监听四处都得接上。

    showError 有 20 多个调用点，只有 can_continue 那一条能亮出这颗按钮；
    没亮的时候它必须 hidden，不能变成一个永远点得动的死按钮。
    """
    got = _rendered_dom(
        "",
        """
        return new Promise(function (resolve) {
          var btn = document.querySelector("#btn-err-continue");
          window.__jobPollResult = {
            error: "整本糊行", error_title: "清洗失败", error_detail: "detail",
            can_continue: true
          };
          window.__setActiveJobId("j1");
          window.__calls = [];
          window.__poll("j1");
          var started = performance.now();
          var tick = function () {
            if (!btn.hidden || performance.now() - started > 1500) {
              var visibleAfterCan = !btn.hidden;
              var label = btn.textContent;
              btn.click();
              var forceCalls = window.__calls.filter(function (c) { return c.method === "force_import"; });
              window.__showError("x", "y", {});
              resolve({
                visibleAfterCan: visibleAfterCan,
                label: label,
                forceCalls: forceCalls,
                hiddenWithoutContinue: btn.hidden
              });
              return;
            }
            setTimeout(tick, 25);
          };
          tick();
        });
        """,
    )
    assert got["visibleAfterCan"] is True, got
    assert "仍然继续" in got["label"], got
    assert len(got["forceCalls"]) == 1, got
    assert got["forceCalls"][0]["args"] == ["j1"], got
    assert got["hiddenWithoutContinue"] is True, got


def case_error_page_body_keeps_jargon_in_the_detail():
    """出错页的正文说人话：实现术语与英文堆栈只能进「技术细节」（2026-11-17 判过）。

    正文（`e-body`）回答的是「我该做什么」；pywebview、job_poll、hooks、轮询这些
    是维护者的话，堆栈更是。它们全归 opts.detail 那个折角，正文只留能照做的动作。
    注意：断言拦的是「作为正文出现」，不是把这些话从文件里删掉 —— 挪进技术细节
    之后它们仍该在，删掉反而是把证据丢了。
    """
    got = _rendered_dom(
        """
        window.__showError("打不开", "先换个文件试试。", {
          detail: "pywebview 的桥没有注入成功。job_poll 返回了空值。hooks 缺失。轮询出错。Traceback: boom"
        });
        """,
        """
        var body = document.querySelector("#e-body").textContent;
        var detail = document.querySelector("#e-detail").textContent;
        var words = ["pywebview", "job_poll", "Traceback", "hooks", "轮询"];
        return {
          bodyClean: words.every(function (word) { return body.indexOf(word) < 0; }),
          detailKeepsJargon: words.every(function (word) { return detail.indexOf(word) >= 0; }),
          bodyText: body,
          detailText: detail
        };
        """,
    )
    assert got["bodyClean"] is True, got
    assert got["detailKeepsJargon"] is True, got

    polled = _rendered_dom(
        """
        window.__setActiveJobId("j1");
        window.__jobPollResult = {
          error: "这本书打不开，换一本试试。",
          error_title: "打不开",
          error_detail: "job_poll 返回了空值。Traceback: boom",
          can_continue: false
        };
        window.__poll("j1");
        """,
        """
        return new Promise(function (resolve) {
          var started = performance.now();
          var tick = function () {
            var body = document.querySelector("#e-body").textContent;
            var detail = document.querySelector("#e-detail").textContent;
            if (body || performance.now() - started > 1500) {
              resolve({
                bodyClean: body.indexOf("job_poll") < 0 && body.indexOf("Traceback") < 0,
                detailKeepsJargon: detail.indexOf("job_poll") >= 0 && detail.indexOf("Traceback") >= 0,
                bodyText: body,
                detailText: detail
              });
              return;
            }
            setTimeout(tick, 25);
          };
          tick();
        });
        """,
    )
    assert polled["bodyClean"] is True, polled
    assert polled["detailKeepsJargon"] is True, polled


def case_error_page_detail_box_lines_up_with_the_body():
    """技术细节的灰框要和正文左对齐，矮窗下只留外层一层滚动（2026-11-17 判过）。

    正文被那根 2px 印色竖线与 18px 间距推到右边，而 .err-more 是 .err-head 的兄弟，
    默认贴着 .err-main 的左缘 —— 差的正好是这 20px。矮窗下 pre 自己还带 max-height，
    和外层 .scroll 叠成两层滚动，用户不知道该滚哪一个。
    """
    got = _rendered_dom(
        'window.__showError("x", "一句话。", {detail: Array(160).join("细节行\\n")});',
        """
        var body = document.querySelector("#e-body");
        var pre = document.querySelector("#e-more pre");
        var br = body.getBoundingClientRect();
        var pr = pre.getBoundingClientRect();
        var cs = getComputedStyle(pre);
        return {
          leftDelta: Math.abs(pr.left - br.left),
          maxHeight: cs.maxHeight,
          overflow: cs.overflow,
          innerOverflow: pre.scrollHeight - pre.clientHeight
        };
        """,
        viewport=(720, 520),
    )
    assert got["leftDelta"] <= 0.5, got
    assert got["maxHeight"] == "none", got
    assert got["innerOverflow"] <= 0, got


def case_error_page_exits_are_a_ladder():
    """三颗出口按后果分档：「仍然继续」不再是虚线小字（2026-11-17 判过）。

    这屏唯一会改结果的动作是「仍然继续」（明知整本一行还要做），原来和
    「打开所在目录」（只是看一眼）同为虚线小字 —— 后果最重的看起来最轻。
    现在它提一档成描边按钮，和下面那行小字之间拉开 7px。
    """
    got = _rendered_dom(
        'window.__showError("x", "y", {detail: "z", reveal: "C:/dir", continue: function () {}});',
        """
        var cont = document.querySelector("#btn-err-continue");
        var rev = document.querySelector("#btn-err-reveal");
        return {
          continueClass: cont.className,
          revealClass: rev.className,
          revealMarginTop: getComputedStyle(rev).marginTop,
          continueVisible: !cont.hidden,
          revealVisible: !rev.hidden
        };
        """,
    )
    assert got["continueClass"] == "ghost", got
    assert got["revealClass"] == "dashed", got
    assert got["revealMarginTop"] == "7px", got
    assert got["continueVisible"] is True, got
    assert got["revealVisible"] is True, got


def case_error_page_body_splits_paragraphs():
    """正文按空行拆成段：段距交给 CSS，不再靠一个空行撑开（2026-11-17 判过乙）。

    原来是 `white-space: pre-wrap` + 文案里的空行，段间 25–26px；四段就吃掉 77px，
    720×520 上正文一长就要滚半天。拆成 `<p class="err-p">` 之后段距是一个值，
    长文案才收得回来。段内的单换行仍按换行显示（`.err-p` 自己 pre-wrap），文案口径不变。
    """
    body = "第一段\n第二行\n\n第二段\n\n\n第三段\n\n第四段"
    got = _rendered_dom(
        'window.__showError("x", ' + json.dumps(body, ensure_ascii=False) + ', {detail: "z"});',
        """
        var ps = Array.prototype.slice.call(document.querySelectorAll("#e-body p.err-p"));
        return {
          count: ps.length,
          texts: ps.map(function(p){ return p.textContent; }),
          classes: ps.map(function(p){ return p.className; }),
          emptyParagraphs: ps.filter(function(p){ return !p.textContent.trim(); }).length,
          singleNewlineInsideParagraph: ps.length > 0 && ps[0].textContent.indexOf("\\n") >= 0,
          preWrap: ps.length > 0 && getComputedStyle(ps[0]).whiteSpace === "pre-wrap",
          oldDirectTextGone: document.querySelector("#e-body").childNodes.length === ps.length
        };
        """,
    )
    assert got["count"] == 4, got
    assert got["texts"] == ["第一段\n第二行", "第二段", "第三段", "第四段"], got
    assert got["classes"] == ["err-p"] * 4, got
    assert got["emptyParagraphs"] == 0, got
    assert got["singleNewlineInsideParagraph"] is True, got
    assert got["preWrap"] is True, got
    assert got["oldDirectTextGone"] is True, got


def case_error_page_spacing_is_one_scale():
    """出错页的段距收成一档：标题下 6 / 段间 12 / 正文到技术细节 16（矮窗 12）。

    2026-11-17 开发者判「收窄」：原值 10 / 25–26（空行）/ 18（矮窗）。
    这几个数不是为这一屏新造的孤例 —— 6 与 12 都在文件里已有的档位里
    （9 / 10 / 12 / 14 / 16 都在用），技术细节那 16 与矮窗 12 同理。
    """
    src = _ui_source()
    css = src[:src.find("</style>")]

    def block(sel):
        i = css.find(sel + " {")
        assert i >= 0, "找不到样式块：" + sel
        j = css.find("}", i)
        return css[i:j]

    para = block(".err-body .err-p")
    assert "margin: 0 0 12px;" in para, "段距不是 12px"
    assert "white-space: pre-wrap;" in para, "段内换行没保住"
    assert "margin: 0 0 6px;" in block(".err-title"), "标题下没有收到 6px"
    assert "margin-top: 16px;" in block(".err-more"), "正文到技术细节不是 16px"
    assert ".err-more { margin-top: 12px; }" in css, "矮窗下技术细节没收到 12px"
    assert "margin: 0 0 10px;" not in css, "标题下的旧值还在"
    assert ".err-more { margin-top: 18px; }" not in css, "矮窗下技术细节的旧值还在"


def case_ui_context_menu_only_on_the_three_boxes():
    """右键菜单只挂在书名 / 作者 / 输出目录三个框上（2026-11-17 开发者定范围）。

    正式包里全局右键是关的（pywebview 把右键菜单、浏览器快捷键、DevTools 绑在同一个
    debug 开关上，见 `gui/app.py` 的 `_debug()`）—— 这一条不许把那道闸打开，所以入口是
    「这三个 id 之一」，不是「任何输入框」也不是「整页」。
    触发也不押 `contextmenu`：WebView2 关掉默认菜单之后它派不派发，各家说法不一。
    """
    got = _rendered_dom(
        'window.__setView("meta");',
        """
        var menu = document.querySelector("#ctx-menu");
        var rightClick = function (target, x, y) {
          var el = typeof target === "string" ? document.querySelector(target) : target;
          el.dispatchEvent(new MouseEvent("mousedown", {
            bubbles: true, cancelable: true, button: 2, clientX: x, clientY: y
          }));
          return {
            hidden: menu.hidden,
            left: menu.style.left,
            top: menu.style.top
          };
        };
        var title = rightClick("#m-title", 120, 90);
        var author = rightClick("#m-author", 130, 95);
        var outdir = rightClick("#m-outdir", 140, 100);
        var lang = rightClick("#m-lang", 150, 105);
        var blank = rightClick(document.body, 160, 110);
        var contextFallback = (function () {
          document.querySelector("#m-title").dispatchEvent(new MouseEvent("contextmenu", {
            bubbles: true, cancelable: true, clientX: 170, clientY: 115
          }));
          return menu.hidden;
        })();
        return {
          title: title, author: author, outdir: outdir, lang: lang, blank: blank,
          contextFallbackHidden: contextFallback
        };
        """,
    )
    for key in ("title", "author", "outdir"):
        assert got[key]["hidden"] is False, got
    assert got["title"]["left"] == "120px" and got["title"]["top"] == "90px", got
    assert got["author"]["left"] == "130px" and got["author"]["top"] == "95px", got
    assert got["outdir"]["left"] == "140px" and got["outdir"]["top"] == "100px", got
    assert got["lang"]["hidden"] is True, got
    assert got["blank"]["hidden"] is True, got
    assert got["contextFallbackHidden"] is True, got


def case_ui_context_menu_is_the_apps_own_paper():
    """菜单必须是自家的纸墨，不是系统弹层（2026-11-17 开发者明确要求）。

    粗看要像这身纸墨长出来的一块：纸底、墨字、印色当悬停，深浅交给变量跟着主题走。
    所以这一块里不许出现写死的白 / 灰 —— 那就是 Windows 那套弹层的样子。
    """
    render = """
        document.querySelector("#m-title").dispatchEvent(new MouseEvent("mousedown", {
          bubbles: true, cancelable: true, button: 2, clientX: 120, clientY: 90
        }));
        """
    evaluate = """
        var menu = document.querySelector("#ctx-menu");
        var paste = document.querySelector("#ctx-paste");
        var mc = getComputedStyle(menu);
        var pc = getComputedStyle(paste);
        return {
          hidden: menu.hidden,
          menuBackground: mc.backgroundColor,
          menuBorder: mc.borderTopColor,
          menuColor: mc.color,
          menuFont: mc.fontFamily,
          pasteHoverBackground: pc.backgroundColor
        };
        """
    got = _rendered_dom(render, evaluate, hover="#ctx-paste", color_scheme="light")
    assert got["hidden"] is False, got
    assert got["menuBackground"] == "rgb(241, 239, 232)", got
    assert got["menuBorder"] == "rgba(27, 29, 30, 0.16)", got
    assert got["menuColor"] == "rgb(27, 29, 30)", got
    assert "Noto Sans SC" in got["menuFont"], got
    assert "168, 58, 46" in got["pasteHoverBackground"], got
    for bad in ("rgb(255, 255, 255)", "rgb(240, 240, 240)", "rgb(229, 229, 229)", "rgb(243, 243, 243)"):
        assert bad not in (got["menuBackground"], got["menuColor"]), got
    # 深色主题：同一块纸墨跟着变量走（--paper #15181D / --ink #E8E4DA / --rule）。
    dark = _rendered_dom(render, evaluate, hover="#ctx-paste", color_scheme="dark")
    assert dark["hidden"] is False, dark
    assert dark["menuBackground"] == "rgb(21, 24, 29)", dark
    assert dark["menuBorder"] == "rgba(232, 228, 218, 0.2)", dark
    assert dark["menuColor"] == "rgb(232, 228, 218)", dark
    assert "Noto Sans SC" in dark["menuFont"], dark
    assert "214, 94, 77" in dark["pasteHoverBackground"], dark
    for bad in ("rgb(255, 255, 255)", "rgb(240, 240, 240)", "rgb(229, 229, 229)", "rgb(243, 243, 243)"):
        assert bad not in (dark["menuBackground"], dark["menuColor"]), dark


def case_ui_context_menu_paste_degrades_without_api():
    """拿不到 paste_text 时「粘贴」置灰、不隐藏（契约里的可缺省动作）。

    隐藏会让菜单在两次右键里位置跳一下，也让人以为这功能不存在；置灰是
    「这台机器上暂时按不动」。「全选」不依赖后端，照常可用。
    """
    got = _rendered_dom(
        'window.__setView("meta");',
        """
        return new Promise(function (resolve) {
          var input = document.querySelector("#m-title");
          var paste = document.querySelector("#ctx-paste");
          var selectall = document.querySelector("#ctx-selectall");
          var menu = document.querySelector("#ctx-menu");
          var rightClick = function () {
            input.dispatchEvent(new MouseEvent("mousedown", {
              bubbles: true, cancelable: true, button: 2, clientX: 120, clientY: 90
            }));
          };

          delete window.pywebview.api.paste_text;
          rightClick();
          var disabledWithoutApi = paste.disabled;
          var hiddenWithoutApi = paste.hidden;

          window.pywebview.api.paste_text = async function () { return {text: "P"}; };
          input.value = "abc";
          input.focus();
          input.setSelectionRange(1, 1);
          var inputEvents = 0;
          input.addEventListener("input", function () { inputEvents++; });
          rightClick();
          paste.click();
          var started = performance.now();
          var done = function () {
            if (input.value !== "abc" || performance.now() - started > 1500) {
              var pastedValue = input.value;
              var pastedSelection = input.selectionStart;
              var closedAfterPaste = menu.hidden;
              input.value = "abcdef";
              rightClick();
              selectall.click();
              resolve({
                disabledWithoutApi: disabledWithoutApi,
                hiddenWithoutApi: hiddenWithoutApi,
                pastedValue: pastedValue,
                pastedSelection: pastedSelection,
                inputEvents: inputEvents,
                closedAfterPaste: closedAfterPaste,
                selectedStart: input.selectionStart,
                selectedEnd: input.selectionEnd
              });
              return;
            }
            setTimeout(done, 25);
          };
          done();
        });
        """,
    )
    assert got["disabledWithoutApi"] is True, got
    assert got["hiddenWithoutApi"] is False, got
    assert got["pastedValue"] == "aPbc", got
    assert got["pastedSelection"] == 2, got
    assert got["inputEvents"] >= 1, got
    assert got["closedAfterPaste"] is True, got
    assert got["selectedStart"] == 0 and got["selectedEnd"] == 6, got


def case_ui_context_menu_closes_on_escape_and_view_change():
    """菜单不许赖在屏幕上：Esc、点别处、换屏三处都要收。

    它是 fixed 浮层，换屏（setView）不带走它就会悬在下一屏上 —— 那正是
    「界面没排完」的样子。
    """
    got = _rendered_dom(
        'window.__setView("meta");',
        """
        var menu = document.querySelector("#ctx-menu");
        var input = document.querySelector("#m-title");
        var open = function () {
          input.dispatchEvent(new MouseEvent("mousedown", {
            bubbles: true, cancelable: true, button: 2, clientX: 120, clientY: 90
          }));
        };
        open();
        var opened = !menu.hidden;
        document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
        var afterEscape = menu.hidden;
        open();
        document.body.dispatchEvent(new MouseEvent("mousedown", {
          bubbles: true, cancelable: true, button: 0, clientX: 10, clientY: 10
        }));
        var afterOutside = menu.hidden;
        open();
        window.__setView("prefs");
        var afterView = menu.hidden;
        return {
          opened: opened,
          afterEscape: afterEscape,
          afterOutside: afterOutside,
          afterView: afterView
        };
        """,
    )
    assert got["opened"] is True, got
    assert got["afterEscape"] is True, got
    assert got["afterOutside"] is True, got
    assert got["afterView"] is True, got


# ---------- 验收期补：清洗等待页必须飘这本书自己的话 ----------


def case_import_excerpt_returns_this_books_own_lines():
    """拖入时只读解码文件头，回送的每一片都必须是原文里真有的字。

    以前等待页飘的是写死的假广告（"更多精彩小说，尽在某某小说网"），
    用户在自己书上看到一眼就认出来不是自己的书。现在后端挑真广告行、
    真断行对、相邻两行真正文，绝不造字。
    """
    root = _tmp_root("excerpt")
    src = root / "真书.txt"
    body = (
        "更多精彩小说，尽在某某小说网 www.example-novel.com\n"
        "他站在城门口，\n"
        "望着远处的灯火。\n"
        "风从北面吹来，带着一股潮湿的寒意。\n"
        "那时候他还不知道，一切都将改变。\n"
    )
    src.write_text(body, encoding="utf-8")
    api = Api()
    out = api.import_excerpt(str(src))
    assert any("某某小说网" in s for s in out["drop"]), out["drop"]
    assert out["merge"], "干净断行对没挑出来"
    # 每一片都得是原文的连续子串（截短允许，造字不允许）
    for piece in out["drop"]:
        assert piece in body, piece
    for pair in out["merge"]:
        assert len(pair) == 2
        assert pair[0] in body and pair[1] in body, pair
    # 写死的假碎行是把一整行劈成两半（"风从北面吹来，/带着一股潮湿的寒意。"），
    # 而这里只取相邻两真行，不会凭空造出那种组合。
    assert ["风从北面吹来，", "带着一股潮湿的寒意。"] not in out["merge"], out["merge"]
    # EPUB / 不存在 / 空路径：都返回空清单，界面宁可安静
    assert api.import_excerpt(str(root / "无.txt")) == {"drop": [], "merge": []}
    assert api.import_excerpt("") == {"drop": [], "merge": []}
    assert api.import_excerpt(str(root / "书.epub")) == {"drop": [], "merge": []}


def case_import_excerpt_is_read_only_and_bounded():
    """只读取文件头、不改输入文件、不写盘、字段形状固定。"""
    root = _tmp_root("excerpt-ro")
    src = root / "只读.txt"
    src.write_text(
        "第一章 开\n\n" + "正文一句话，接下去说。\n" * 40,
        encoding="utf-8",
    )
    before = src.read_bytes()
    out = Api().import_excerpt(str(src))
    assert set(out.keys()) == {"drop", "merge"}
    assert src.read_bytes() == before, "import_excerpt 改了输入文件"
    # 每片都截到 22 字以内，不会把整本正文塞进动画
    for piece in out["drop"]:
        assert len(piece) <= 22
    for pair in out["merge"]:
        assert all(len(x) <= 22 for x in pair)
    assert len(out["drop"]) <= Api.EXCERPT_MAX_ITEMS
    assert len(out["merge"]) <= Api.EXCERPT_MAX_ITEMS


def case_ui_clean_wait_screen_uses_real_book_lines():
    """清洗等待页不再有写死的假广告，且拖入时会去后端取真内容。"""
    got = _rendered_dom(
        """
        window.__excerptResult = {drop: ["真广告行"], merge: [["上一行", "下一行"]]};
        window.__excerptDelay = 0;
        window.__startImport("C:/book.txt");
        """,
        """
        return new Promise(function (resolve) {
          var started = performance.now();
          var tick = function () {
            var bg = window.__getBgVars();
            if ((bg.bgFeed && bg.bgFeed.drop.length) || performance.now() - started > 1500) {
              var first = {
                feed: bg.bgFeed,
                fakeText: document.body.textContent.includes("example-novel.com"),
                hasSamples: typeof window.BG_SAMPLES !== "undefined"
              };
              window.__excerptResult = {drop: "bad", merge: null};
              window.__startImport("C:/book2.txt");
              setTimeout(function () {
                var invalid = window.__getBgVars().bgFeed;
                window.__excerptResult = {drop: ["书A"], merge: []};
                window.__excerptDelay = 300;
                window.__startImport("C:/a.txt");
                setTimeout(function () {
                  window.__excerptResult = {drop: ["书B"], merge: []};
                  window.__excerptDelay = 0;
                  window.__startImport("C:/b.txt");
                  setTimeout(function () {
                    resolve({first: first, invalid: invalid, latest: window.__getBgVars().bgFeed});
                  }, 600);
                }, 50);
              }, 300);
              return;
            }
            setTimeout(tick, 25);
          };
          tick();
        });
        """,
    )
    assert got["first"]["feed"] == {"drop": ["真广告行"], "merge": [["上一行", "下一行"]]}, got
    assert got["first"]["fakeText"] is False, got
    assert got["first"]["hasSamples"] is False, got
    assert got["invalid"] is None, got
    assert got["latest"] == {"drop": ["书B"], "merge": []}, got


# ---------- 右键粘贴：`paste_text`（剪贴板由 Python 读） ----------
#
# 契约（与 UI设计肥鱼 定的交界件）：无入参；成功 {"text": "..."}；剪贴板为空或
# 只有非文本 → {"text": ""}（**空不是失败**）；读不到 → {"error": "..."}。
# 可缺省方法：界面用 `a.paste_text &&` 守卫，缺席时「粘贴」置灰、「全选」照常。
# 剪贴板必须由 Python 读：spike 结论是 pywebview 没接 PermissionRequested，
# navigator.clipboard 的权限与安全上下文都不确定。


def case_paste_text_returns_the_clipboard_text():
    """读到什么就给什么，不裁剪、不改写（书名里可能有空格与全角标点）。"""
    import gui.api as api_mod

    want = "　《三体》 刘慈欣　"
    old = api_mod._read_clipboard
    api_mod._read_clipboard = lambda: want
    try:
        out = Api().paste_text()
    finally:
        api_mod._read_clipboard = old
    assert out == {"text": want}, out


def case_paste_text_empty_clipboard_is_not_an_error():
    """空剪贴板 / 只有图片 → 空串，且**不许**变成失败（菜单会误置灰成"坏了"）。"""
    import gui.api as api_mod

    old = api_mod._read_clipboard
    for empty in ("", None):
        api_mod._read_clipboard = lambda e=empty: "" if e is None else e
        try:
            out = Api().paste_text()
        finally:
            api_mod._read_clipboard = old
        assert out.get("text") == "", out
        assert "error" not in out, f"空剪贴板被当成失败了：{out}"


def case_paste_text_failure_returns_words_not_exception():
    """被别的程序占着时返回人话，不抛异常（界面据此把「粘贴」置灰）。"""
    import gui.api as api_mod

    def boom():
        raise OSError("剪贴板被别的程序占着")

    old = api_mod._read_clipboard
    api_mod._read_clipboard = boom
    try:
        out = Api().paste_text()
    finally:
        api_mod._read_clipboard = old
    assert out.get("error"), out
    assert "剪贴板" in out["error"], out
    assert "Traceback" not in out["error"], out


def case_paste_text_reads_the_windows_clipboard_for_real():
    """真读一次本机剪贴板：返回的一定是 str，且不抛。

    只断言类型与"不炸"：剪贴板里此刻是什么由机器决定，用例不能依赖它。
    这一条同时证明「用的是 Python 侧实现」——桩被移除后仍然出结果。
    """
    out = Api().paste_text()
    assert isinstance(out, dict), out
    if "error" in out:
        assert out["error"], out
    else:
        assert isinstance(out.get("text"), str), out


# ---------- 清洗中途检查点：取消在下一次回调内生效（todo/0.3.0.md） ----------
#
# 以前 `clean_file` 是一次同步调用、中途没有检查点，点「取消」只能等它跑完，
# 几十秒后书上完了才认账。现在 worker 传一个闭包给 `clean_file`，每约 2000 行
# 查一次旗子。这几条用例钉住「旗子真被查到」「取消被认成取消而不是失败」。


def _checkpoint_book(tmp: Path, lines: int = 40) -> Path:
    """造一本小书：只用它过格式/大小闸，清洗本身由桩替换。"""
    src = tmp / "检查点.txt"
    body = ["第一章　起", ""]
    body += ["正文一段，以句号收尾。" if i % 2 else "" for i in range(lines)]
    src.write_text("\n".join(body) + "\n", encoding="utf-8")
    return src


def _run_with_fake_clean(api_mod, *, total: int, cancel_at: int, path: Path):
    """替换 `clean_file`，让检查点按给定节奏回调；返回 (job, raised, steps)。"""
    job = Job(job_id="t-checkpoint")
    session = Session(source=path, adjust=None)
    steps: list[tuple[str, int, int]] = []

    def fake_clean_file(src, *, adjust=None, on_step=None):
        assert on_step is not None, "worker 没把 on_step 传给 clean_file"
        for i in range(1, total + 1):
            if i == cancel_at:
                job.cancel_requested = True
            # 先记账再回调：回调正是取消抛出的地方，抛出去之后这一行就不会再回来，
            # 而"停在哪一行"恰恰要靠这一步记下来。
            steps.append(("scan", i, total))
            on_step(i, total, "scan")
        raise AssertionError("旗子立了，清洗却一路跑到底")

    old = api_mod.clean_file
    api_mod.clean_file = fake_clean_file
    try:
        raised = None
        try:
            Api()._run_import(job, session)
        except BaseException as exc:  # noqa: BLE001
            raised = exc
    finally:
        api_mod.clean_file = old
    return job, raised, steps


def case_cancel_during_clean_fires_at_the_next_checkpoint():
    """立旗子在 7000 行，必须在下一个检查点（8000）就停，不是跑满 9000。"""
    import gui.api as api_mod

    root = _tmp_root("checkpoint")
    src = _checkpoint_book(root)
    job, raised, steps = _run_with_fake_clean(
        api_mod, total=9000, cancel_at=7000, path=src,
    )

    assert isinstance(raised, api_mod.Cancelled), (
        "取消没被认成 Cancelled，而是：%r" % (raised,)
    )
    expect = ((7000 // api_mod.CANCEL_CHECK_LINES) + 1) * api_mod.CANCEL_CHECK_LINES
    reached = steps[-1][1]
    assert reached == expect, (
        f"该在下一个检查点 {expect} 停下，实际停在 {reached}（共跑了 {len(steps)} 行）"
    )
    assert steps[-1][0] == "scan", steps[-1]
    # 卡点要能看见：跑到的位置记在 job 上
    assert str(expect) in job.last_step, job.last_step
    assert "scan" in job.last_step, job.last_step


def case_cancelled_clean_is_not_reported_as_failure():
    """取消走 `_spawn` 之后必须是「取消」，不能变成「清洗失败」。"""
    import gui.api as api_mod

    root = _tmp_root("checkpoint2")
    src = _checkpoint_book(root)
    api = Api()
    job, raised, _steps = _run_with_fake_clean(
        api_mod, total=9000, cancel_at=100, path=src,
    )
    assert isinstance(raised, api_mod.Cancelled), raised

    # 真走一遍 _spawn：同一个桩，同一条取消路径
    job2 = api._new_job("import")
    session = Session(source=src, adjust=None)

    def fake_clean_file(src, *, adjust=None, on_step=None):
        job2.cancel_requested = True
        for i in range(1, 9001):
            on_step(i, 9000, "scan")

    old = api_mod.clean_file
    api_mod.clean_file = fake_clean_file
    try:
        api._spawn(job2, lambda: api._run_import(job2, session))
        # 桩必须等线程跑完再还原：`_spawn` 是异步起线程，
        # 在它返回时就还原，线程拿到的已经是真的 clean_file 了。
        job2.thread.join(timeout=20)
    finally:
        api_mod.clean_file = old

    assert job2.done is True
    assert job2.cancelled is True, "取消没被记成取消"
    assert job2.error == "", f"取消被当成失败报出来了：{job2.error}"
    assert job2.error_title == "", f"取消被贴了个失败标题：{job2.error_title}"
    assert job2.payload is None, job2.payload
    # 产物目录不残留
    assert not (src.parent / f"{src.stem}_gui").exists(), "取消后还留了产物目录"


def case_job_last_step_stays_out_of_the_payload():
    """`last_step` 只进日志与技术细节，不许混进送界面的 payload。"""
    job = Job(job_id="t-laststep")
    assert hasattr(job, "last_step"), "Job 没有 last_step"
    assert job.last_step == "", "默认必须是空串（没跑过就没什么可说）"

    api = Api()
    api._jobs[job.job_id] = job
    view = api.job_poll(job.job_id)
    assert "last_step" not in view, f"job_poll 把 last_step 送到界面了：{view}"


# ---------- 关于页外链通道（方案 C：白名单写死在 Python 侧） ----------
#
# `todo/0.3.0.md` 的「【设计】“关于”页重设计」里的「外链通道（方案 C）」：三个正式地址写死、逐字比对，
# 其余一律拒绝并给「人话」。坑写在条目里：白名单不许由前端传任意 URL 直接放行，
# 也不许只靠 `target="_blank"`（那是全放行）。

ABOUT_GOOD_URLS = (
    "https://www.xiaohongshu.com/user/profile/63c200200000000027028222",
    "https://github.com/ChineseRyan/huoban",
    "https://ifdian.net/a/ChineseRyan",
)


def _stub_open(fn):
    """把「真去开浏览器」那一步换成假的。库代码只返回数据，测试也不该弹窗。"""
    import gui.api as api_mod

    old = api_mod._open_external
    api_mod._open_external = fn
    return api_mod, old


def case_about_links_is_the_same_source_as_the_whitelist():
    """页脚要显示的三条地址必须与放行白名单同源 —— 两处漂了就会出现「显示得出来、点不动」。

    ui.html 不写死 http 串（`case_ui_has_no_external_links` 要求单文件零外链），
    所以地址由这个接口供；`open_url` 又拿同一份做白名单。这条用例把两者焊在一起：
    接口给的每一条都必须真能被 `open_url` 放行。
    """
    from gui.api import _ABOUT_LINKS, _ABOUT_URLS

    out = Api().about_links()
    links = out["links"]
    assert set(links) == {"xiaohongshu", "github", "ifdian"}, links
    assert "error" not in out, out

    # 逐字等于白名单那三条（顺序无所谓，成员必须一模一样）
    assert sorted(links.values()) == sorted(_ABOUT_URLS), (links, _ABOUT_URLS)
    assert dict(_ABOUT_LINKS) == links, "键名或地址被改动了：%r" % (links,)

    opened: list[str] = []
    api_mod, old = _stub_open(opened.append)
    try:
        api = Api()
        for url in links.values():
            assert api.open_url(url).get("ok") is True, "%r 显示得出来却点不动" % (url,)
    finally:
        api_mod._open_external = old
    assert opened == [links["xiaohongshu"], links["github"], links["ifdian"]], opened


def case_open_url_allows_exactly_the_three_written_in_addresses():
    """只放行写死的三条地址，其余一律拒绝 —— 这不是「过滤一下」，是白名单。

    原来的 `gui/api.py` 只有 `os.startfile`：「用系统默认程序打开」这个能力谁都能传
    任意地址进来。关于页的外链要走 js_api，所以放行范围必须在 Python 侧写死。
    """
    from gui.api import _ABOUT_URLS

    assert tuple(_ABOUT_URLS) == ABOUT_GOOD_URLS, (
        "白名单被改了或宽度变了：%r" % (tuple(_ABOUT_URLS),)
    )

    opened: list[str] = []
    api_mod, old = _stub_open(opened.append)
    try:
        api = Api()
        for url in ABOUT_GOOD_URLS:
            out = api.open_url(url)
            assert out.get("ok") is True, (url, out)
            assert "error" not in out, (url, out)
        assert opened == list(ABOUT_GOOD_URLS), "放行的地址该原样交给系统浏览器：%r" % (opened,)

        opened.clear()
        # 每一条都必须被拒：同域名换路径 / 带 query / 更短 / http / 换大小写 /
        # 少一位 / 换协议。白名单是逐字比对，不是「同一个网站就放行」。
        bad = (
            "https://github.com/ChineseRyan/huoban-notes",
            "https://github.com/ChineseRyan/huoban?tab=readme",
            "https://github.com/ChineseRyan",
            "http://github.com/ChineseRyan/huoban",
            "https://GitHub.com/ChineseRyan/huoban",
            "https://www.xiaohongshu.com/user/profile/63c20020000000002702822",
            "https://www.xiaohongshu.com/",
            "https://ifdian.net/a/",
            "javascript:alert(1)",
            "file:///C:/Windows/System32/calc.exe",
            "",
            "   ",
        )
        for url in bad:
            out = api.open_url(url)
            assert out.get("ok") is not True, "%r 不该放行：%r" % (url, out)
            assert out.get("error"), "%r 被拒了却没给人话：%r" % (url, out)
            assert "Traceback" not in out["error"], out
        assert opened == [], "被拒的地址竟然真交给系统打开了：%r" % (opened,)
    finally:
        api_mod._open_external = old


def case_open_url_turns_open_failure_into_words():
    """系统浏览器打不开时只返回人话，不抛异常、不 print（库代码只返回数据）。"""
    def boom(_url):
        raise OSError("没有默认浏览器")

    api_mod, old = _stub_open(boom)
    try:
        out = Api().open_url(ABOUT_GOOD_URLS[1])
    finally:
        api_mod._open_external = old
    assert out.get("ok") is not True, out
    assert "没有默认浏览器" in out.get("error", ""), out


# ---------- 偏好页（0.4.0 · designs/偏好页-final-v1.html 与 -v2） ----------
# 这一组只读 ui.html 的文本，钉的是「定稿里那几条不许在落地时走样」：
# 热区、五行、两块印至少亮一块、长路径不复用 shortDir、长按 1000ms、
# 写失败只闪一行、退出只有箭头与 Esc。


def case_ui_prefs_view_exists_and_is_routed():
    """偏好页是独立视图，只由 `data-view="prefs"` 显示。"""
    got = _rendered_dom(
        'window.__setView("drop");',
        """
        return new Promise(function (resolve) {
          var view = document.querySelector("#view-prefs");
          document.querySelector("#btn-prefs").click();
          var started = performance.now();
          var tick = function () {
            var opened = document.body.getAttribute("data-view") === "prefs";
            if (opened || performance.now() - started > 1500) {
              var openedDisplay = getComputedStyle(view).display;
              document.querySelector("#pf-back").click();
              resolve({
                opened: opened,
                openedDisplay: openedDisplay,
                closedView: document.body.getAttribute("data-view"),
                closedDisplay: getComputedStyle(view).display
              });
              return;
            }
            setTimeout(tick, 25);
          };
          tick();
        });
        """,
    )
    assert got["opened"] is True, got
    assert got["openedDisplay"] == "block", got
    assert got["closedView"] == "drop", got
    assert got["closedDisplay"] == "none", got


def case_ui_prefs_has_the_five_rows():
    """账本五行一项不少，返口也在。"""
    got = _rendered_dom(
        'window.__setView("prefs");',
        """
        var labels = Array.prototype.slice.call(document.querySelectorAll("#view-prefs .pf-lab"))
          .map(function (e) { return e.textContent; });
        var delLabel = document.querySelector("#pf-del .t");
        if (delLabel) { labels.push(delLabel.textContent); }
        var ids = ["pf-fmt-epub", "pf-fmt-azw3", "pf-fonts", "pf-single",
                   "pf-outdir", "pf-del", "pf-note", "pf-back"].map(function (id) {
          var el = document.getElementById(id);
          return {id: id, exists: !!el, visible: !!el && getComputedStyle(el).display !== "none"};
        });
        return {labels: labels, ids: ids};
        """,
    )
    for label in ("输出格式", "内嵌字体", "只留成书", "输出到", "删去原稿"):
        assert label in got["labels"], (label, got)
    for row in got["ids"]:
        assert row["exists"] is True, row
        assert row["visible"] is True, row


def case_ui_prefs_seal_is_the_only_hot_zone():
    """入口那枚印：28×28、热区只认印本身；竖排「偏好」悬停才出、不吃鼠标。"""
    got = _rendered_dom(
        'window.__setView("drop");',
        """
        var btn = document.querySelector("#btn-prefs");
        var label = document.querySelector(".seal-label");
        var chrome = document.querySelector(".chrome");
        var rect = btn.getBoundingClientRect();
        var lc = getComputedStyle(label);
        var out = {
          btnExists: !!btn,
          sealClass: !!btn && btn.classList.contains("seal-btn"),
          width: rect.width,
          height: rect.height,
          writingMode: lc.writingMode,
          textOrientation: lc.textOrientation,
          pointerEvents: lc.pointerEvents,
          labelOpacity: lc.opacity,
          dropChrome: getComputedStyle(chrome).display
        };
        window.__setView("prefs");
        out.prefsChrome = getComputedStyle(chrome).display;
        out.prefsBackExists = !!document.querySelector("#pf-back");
        return out;
        """,
        hover="#btn-prefs",
    )
    assert got["btnExists"] is True, got
    assert got["sealClass"] is True, got
    assert got["width"] == 28 and got["height"] == 28, got
    assert got["writingMode"] == "vertical-rl", got
    assert got["textOrientation"] == "upright", got
    assert got["pointerEvents"] == "none", got
    assert got["labelOpacity"] == "1", got
    assert got["dropChrome"] != "none", got
    assert got["prefsChrome"] == "none", got
    assert got["prefsBackExists"] is True, got


def case_ui_prefs_format_always_keeps_one_lit():
    """输出格式两块印至少点亮一块；点击是 **toggle**，不是「亮着就锁死」。

    设计稿写的是「点最后一块亮着的不动」——只有「想把唯一亮着的那块点灭」
    才拦。旧实现多拦了一条「两块都亮时点哪块都不动」，导致 `epub+azw3` 与
    `azw3` 两档在界面上根本到不了（测试肥鱼 2026-11-28 报）。

    旧用例断言 `var next = !onNow;` 这类源码行：逻辑改成别的写法、行为没变，
    它也可能红；真把「两块都亮时点不动」加回来，只要那几行还在它就绿。
    这里改成在真浏览器里连点 6 下，看每一步两块印的亮灭与落盘的 format。
    """
    checks = _ui_scenario_checks("tick")
    steps = [label for label in checks if label.startswith("偏好页格式第")]
    assert len(steps) >= 7, f"浏览器里的格式点击步骤不够：{steps}"
    failed = [label for label in steps if not checks[label]]
    assert not failed, f"浏览器实测的格式点击不对：{failed}"
    # 关键那两步单独点名（免得以后有人把整段步骤删了还说「全过」）。
    _assert_scenario_ok("tick", "只剩 EPUB 亮时点它自己（应不动）")
    _assert_scenario_ok("tick", "两块都亮时点 EPUB（应灭掉它，只剩 AZW3）")
    _assert_scenario_ok("tick", "只剩 AZW3 亮时点它自己（应不动）")
    _assert_scenario_ok("tick", "两块都亮时点 AZW3（应灭掉它，只剩 EPUB）")


def case_ui_prefs_fonts_row_is_just_four_words():
    """「内嵌字体」四个字，不加解释、不加 title、不写「约 2 MB」。"""
    got = _rendered_dom(
        'window.__setView("prefs");',
        """
        var rows = Array.prototype.slice.call(document.querySelectorAll("#view-prefs .pf-row"));
        var row = rows.filter(function (r) { return r.textContent.indexOf("内嵌字体") >= 0; }).pop();
        var page = document.querySelector("#view-prefs").textContent;
        return {
          rowText: row ? row.textContent.trim() : null,
          titled: row ? row.querySelectorAll("[title]").length : null,
          hasSize: page.indexOf("约 2 MB") >= 0,
          hasFile: page.indexOf("字体文件") >= 0,
          hasVolume: page.indexOf("体积") >= 0
        };
        """,
    )
    assert got["rowText"] == "内嵌字体", got
    assert got["titled"] == 0, got
    assert got["hasSize"] is False, got
    assert got["hasFile"] is False, got
    assert got["hasVolume"] is False, got


def case_ui_prefs_long_path_does_not_reuse_shortDir():
    """偏好页「输出到」按甲方案显示长路径（头…尾），不是全站那个 shortDir。

    旧用例找 `function fitMiddle(node, full)`、再断言 `drawPrefOutdir` 的函数体里
    没有 `shortDir` —— 全是函数名/字符串：换个函数名就红，把显示改回
    shortDir 但只要调用名还在，它反而绿。

    改成真浏览器里塞一条 85 字的长路径，读**屏幕上实际显示的文字**
    （`tools/e2e_ui.py` 的 chev 场景，真 headless Chrome）。
    """
    _assert_scenario_ok("chev", "长路径按甲方案省略显示")
    checks = _ui_scenario_checks("chev")
    label = next(
        name for name in checks if "长路径按甲方案省略显示" in name
    )
    assert checks[label], f"长路径显示没通过：{label}"


def case_ui_prefs_delete_note_waits_for_the_full_hold():
    """删去原稿：1000ms 灌满才算勾上；浮字常驻，只有撤销才收起。"""
    got = _rendered_dom(
        'window.__setView("prefs");',
        """
        return new Promise(function (resolve) {
          var del = document.querySelector("#pf-del");
          var danger = document.querySelector("#pf-danger");
          var note = document.querySelector("#pf-note");
          var out = {noteText: note ? note.textContent : null};
          var fire = function (type) {
            del.dispatchEvent(new PointerEvent(type, {pointerId: 1, bubbles: true, cancelable: true}));
          };
          window.__calls = [];
          fire("pointerdown");
          setTimeout(function () {
            out.shortWhileDown = {
              armed: del.classList.contains("armed"),
              note: danger.classList.contains("show-note"),
              filling: del.classList.contains("filling")
            };
            fire("pointerup");
            setTimeout(function () {
              out.shortAfter = {
                armed: del.classList.contains("armed"),
                note: danger.classList.contains("show-note"),
                retract: del.classList.contains("retract"),
                calls: window.__calls.slice()
              };
              window.__calls = [];
              var started = performance.now();
              fire("pointerdown");
              var tick = function () {
                if (del.classList.contains("armed") || performance.now() - started > 2000) {
                  out.fullElapsed = Math.round(performance.now() - started);
                  out.full = {armed: del.classList.contains("armed"),
                              note: danger.classList.contains("show-note"),
                              calls: window.__calls.slice()};
                  fire("pointerup");
                  setTimeout(function () {
                    del.click();
                    setTimeout(function () {
                      out.undo = {armed: del.classList.contains("armed"),
                                  note: danger.classList.contains("show-note"),
                                  calls: window.__calls.slice()};
                      resolve(out);
                    }, 350);
                  }, 300);
                  return;
                }
                setTimeout(tick, 25);
              };
              tick();
            }, 350);
          }, 300);
        });
        """,
    )
    assert got["noteText"] == "原稿送进回收站，能捡回来", got
    assert got["shortWhileDown"] == {"armed": False, "note": True, "filling": True}, got
    assert got["shortAfter"]["armed"] is False, got
    assert got["shortAfter"]["note"] is False, got
    assert got["shortAfter"]["calls"] == [], got
    assert 900 <= got["fullElapsed"] <= 1600, got
    assert got["full"]["armed"] is True, got
    assert got["full"]["note"] is True, got
    assert [c["args"][0] for c in got["full"]["calls"]] == [{"delete_source": True}], got
    assert got["undo"]["armed"] is False, got
    assert got["undo"]["note"] is False, got
    assert [c["args"][0] for c in got["undo"]["calls"]] == [{"delete_source": True}, {"delete_source": False}], got


def case_ui_prefs_save_failure_is_one_quiet_line():
    """偏好写失败：只闪角落一行小字，不弹错误页。"""
    got = _rendered_dom(
        'window.__setView("prefs");',
        """
        return new Promise(function (resolve) {
          var hint = document.querySelector("#pf-hint");
          window.__prefsSaveReject = true;
          document.querySelector("#pf-fonts").click();
          var started = performance.now();
          var tick = function () {
            if (!hint.hidden || performance.now() - started > 1500) {
              var out = {
                visibleAfterFailure: !hint.hidden,
                hintText: hint.textContent,
                view: document.body.getAttribute("data-view"),
                errorDisplay: getComputedStyle(document.querySelector("#view-error")).display
              };
              window.__prefsSaveReject = false;
              document.querySelector("#pf-fonts").click();
              var startedClear = performance.now();
              var clearTick = function () {
                if (hint.hidden || performance.now() - startedClear > 1500) {
                  out.hiddenAfterSuccess = hint.hidden;
                  resolve(out);
                  return;
                }
                setTimeout(clearTick, 25);
              };
              clearTick();
              return;
            }
            setTimeout(tick, 25);
          };
          tick();
        });
        """,
    )
    assert got["visibleAfterFailure"] is True, got
    assert "偏好没能存下来" in got["hintText"], got
    assert got["view"] == "prefs", got
    assert got["errorDisplay"] == "none", got
    assert got["hiddenAfterSuccess"] is True, got


def case_ui_prefs_esc_and_arrow_both_go_back():
    """退出只有两处：左上箭头与 Esc。Esc 的**前置守卫**也必须放偏好吃 Esc。"""
    got = _rendered_dom(
        'window.__setView("drop");',
        """
        return new Promise(function (resolve) {
          var out = {};
          var waitFor = function (pred, next) {
            var started = performance.now();
            var tick = function () {
              if (pred() || performance.now() - started > 1500) { next(); return; }
              setTimeout(tick, 25);
            };
            tick();
          };
          document.querySelector("#btn-prefs").click();
          waitFor(function () { return document.body.getAttribute("data-view") === "prefs"; }, function () {
            document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
            out.escapeView = document.body.getAttribute("data-view");
            document.querySelector("#btn-prefs").click();
            waitFor(function () { return document.body.getAttribute("data-view") === "prefs"; }, function () {
              document.querySelector("#pf-back").click();
              out.arrowView = document.body.getAttribute("data-view");
              window.__setView("about");
              document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
              out.aboutEscapeView = document.body.getAttribute("data-view");
              resolve(out);
            });
          });
        });
        """,
    )
    assert got["escapeView"] == "drop", got
    assert got["arrowView"] == "drop", got
    assert got["aboutEscapeView"] == "drop", got


def case_ui_prefs_placeholder_defaults_match_the_backend():
    """界面 `prefState` 的占位默认必须与 `gui/prefs.py` 的 `DEFAULTS` 一致。

    `app_info()` 回来之前界面用这份占位值。两处漂了就会闪一下错的勾选
    （本批踩点：`single_file` 后端默认改 True 了，界面还写着 false）。
    这里只比值，不抄值 —— 后端再改默认时这条不会跟着错。
    """
    from gui.prefs import DEFAULTS

    src = _ui_source()
    m = re.search(r"state\.prefState = \{(.*?)\};", src, re.DOTALL)
    assert m, "ui.html 里找不到 prefState 定义"
    body = m.group(1)
    got: dict = {}
    for key in DEFAULTS:
        mm = re.search(
            rf"{key}\s*:\s*(true|false|\"[^\"]*\"|'[^']*')", body,
        )
        assert mm, f"prefState 里找不到 {key}"
        raw = mm.group(1)
        got[key] = (raw == "true") if raw in ("true", "false") else raw.strip("\"'")
    assert got == DEFAULTS, f"界面占位默认与后端不一致：{got} != {DEFAULTS}"


def case_ui_meta_outdir_starts_empty():
    """④ 页「输出到」预填必须是**空**：空 = 听偏好，填了才算单本覆盖。

    旧实现把源书旁的 `_gui` 预填进去，等于每本都「单独指定」，偏好页配的
    输出目录永远不生效（开发者 2026-11-28 报）。
    """
    src = _ui_source()
    meta = src[src.find("function renderMeta"):]
    meta = meta[:meta.find('setView("meta")')]
    assert 'el("m-outdir").value = payload.outdir' not in meta, \
        "④ 页还在把会话产物目录预填进「输出到」"
    assert 'el("m-outdir").value = ""' in meta, "「输出到」没有留空"


def case_ui_azw3_tick_recomputed_on_every_meta_render():
    """每次进 ④ 页都要按当前偏好重算 AZW3 勾，不能只在启动时取一次。

    旧实现只在 `pywebviewready` 时读一次 `azw3_tick`；用户去偏好页把格式
    改成「EPUB+AZW3」再回来，④ 页仍不勾（开发者 2026-11-28 报）。
    """
    src = _ui_source()
    meta = src[src.find("function renderMeta"):]
    meta = meta[:meta.find('setView("meta")')]
    assert "app_info" in meta, "renderMeta 没重新问偏好"
    assert "azw3_tick" in meta, "renderMeta 没重算 azw3 勾"
    # 语义不变：重算只影响未表态的那一本
    assert "applyAzw3Tick" in meta, "重算后没把勾摆上去"


def case_ui_prefs_outdir_chev_is_optically_centered():
    """偏好页「输出到」右侧箭头与路径文字**墨迹中线差 0**（测试肥鱼口径）。

    实测（真实深浅切换）：文字 271.00 / 箭头 269.00，差 -2.00；把 `.chev`
    的 `top` 改回 0 后两边都是 271.00。上一轮量法出错（行高按 fs*1.2 算、
    量的是 `‹` 而页面是 `›`、深色没设 `data-dark`），顺手加了个 `top:-2px`，
    反而把它推歪 —— 所以这里钉的是「**不许有垂直偏移**」。
    """
    src = _ui_source()
    i = src.find(".pf-pick .chev {")
    assert i >= 0, "找不到 .chev 的样式"
    seg = src[i:src.find("}", i)]
    assert "top:" not in seg, f"箭头又被加了垂直偏移：{seg}"


# ---------- 同名覆盖弹窗（第二批 · designs/覆盖旧产物-弹窗-甲.html） ----------
# 一个模子两套文案；两只按钮都描边；左按钮按住 1000ms；
# 浮字灌满才出、常驻、只有撤销收、关窗不收。


def case_ui_overwrite_dialog_has_both_copy_sets():
    """一个模子两套文案，按后端给的 kind 切；界面不自己判「撞的是谁」。"""
    got = _rendered_dom(
        'window.__setView("meta");',
        """
        var read = function (conflict) {
          window.__openOverwrite(conflict);
          return {
            line: document.querySelector("#ovl-line").textContent,
            hold: document.querySelector("#ovl-hold-label").textContent,
            toast: document.querySelector("#ovl-toast").textContent,
            hasDialog: !!document.querySelector("#ovl"),
            hasHold: !!document.querySelector("#ovl-hold"),
            hasOk: !!document.querySelector("#ovl-ok")
          };
        };
        return {
          source: read({kind: "source", name: "a", path: "a"}),
          product: read({kind: "product", name: "b", path: "b"}),
          unknown: read({kind: "whatever", name: "c", path: "c"})
        };
        """,
    )
    assert got["source"]["hasDialog"] is True, got
    assert got["source"]["hasHold"] is True and got["source"]["hasOk"] is True, got
    assert got["source"]["line"] == "文件覆盖，当心！", got
    assert got["source"]["hold"] == "删去原稿", got
    assert got["source"]["toast"] == "原稿送进回收站，能捡回来", got
    assert got["product"]["line"] == "发现同名文件，要覆盖吗？", got
    assert got["product"]["hold"] == "覆盖旧的", got
    assert got["product"]["toast"] == "旧书送进回收站，能捡回来", got
    assert got["unknown"]["line"] == got["product"]["line"], got
    assert got["unknown"]["hold"] == got["product"]["hold"], got


def case_ui_overwrite_dialog_has_no_filled_primary_button():
    """两颗按钮都描边，**没有墨底主按钮**（定案稿硬要求）。"""
    render = 'window.__setView("meta"); window.__openOverwrite({kind: "product", name: "b", path: "b"});'
    evaluate = """
        var ok = getComputedStyle(document.querySelector("#ovl-ok"));
        var hold = getComputedStyle(document.querySelector("#ovl-hold"));
        return {
          okBg: ok.backgroundColor,
          holdBg: hold.backgroundColor,
          okBorderColor: ok.borderTopColor,
          okBorderWidth: ok.borderTopWidth,
          okBorderStyle: ok.borderTopStyle,
          primaryBg: getComputedStyle(document.documentElement).getPropertyValue("--primary-bg").trim()
        };
        """
    got = _rendered_dom(render, evaluate, color_scheme="light")
    assert got["okBg"] == "rgba(0, 0, 0, 0)", got
    assert got["holdBg"] == "rgba(0, 0, 0, 0)", got
    assert got["okBorderColor"] == "rgb(107, 103, 92)", got
    assert got["okBorderWidth"] == "1px", got
    assert got["okBorderStyle"] == "solid", got
    assert got["okBg"] != got["primaryBg"], got
    # 深色主题：仍是描边、不铺墨底，描边色跟着 --ink-2（#A8A296）。
    dark = _rendered_dom(render, evaluate, color_scheme="dark")
    assert dark["okBg"] == "rgba(0, 0, 0, 0)", dark
    assert dark["holdBg"] == "rgba(0, 0, 0, 0)", dark
    assert dark["okBorderColor"] == "rgb(168, 162, 150)", dark
    assert dark["okBorderWidth"] == "1px", dark
    assert dark["okBorderStyle"] == "solid", dark
    assert dark["okBg"] != dark["primaryBg"], dark


def case_ui_overwrite_hold_waits_one_thousand_ms():
    """左按钮按住 1000ms 才生效；未满松手 200ms 收回。"""
    got = _rendered_dom(
        """
        window.__setView("meta");
        window.__setCurrentJob("j1");
        document.querySelector("#m-title").value = "x";
        window.__openOverwrite({kind: "product", name: "b", path: "b"});
        """,
        """
        return new Promise(function (resolve) {
          var hold = document.querySelector("#ovl-hold");
          var fill = document.querySelector("#ovl-hold .fill");
          var toast = document.querySelector("#ovl-toast");
          var out = {};
          var fire = function (type) {
            hold.dispatchEvent(new PointerEvent(type, {pointerId: 1, bubbles: true, cancelable: true}));
          };
          window.__calls = [];
          fire("pointerdown");
          setTimeout(function () {
            out.shortWhileDown = {
              armed: hold.classList.contains("armed"),
              filling: hold.classList.contains("filling"),
              toast: toast.classList.contains("is-shown")
            };
            out.fillTransition = getComputedStyle(fill).transitionDuration;
            fire("pointerup");
            out.retractClass = hold.classList.contains("retract");
            out.retractTransition = getComputedStyle(fill).transitionDuration;
            setTimeout(function () {
              out.shortAfter = {
                armed: hold.classList.contains("armed"),
                toast: toast.classList.contains("is-shown"),
                calls: window.__calls.slice()
              };
              window.__calls = [];
              var started = performance.now();
              fire("pointerdown");
              var tick = function () {
                if (hold.classList.contains("armed") || performance.now() - started > 2000) {
                  out.fullElapsed = Math.round(performance.now() - started);
                  out.full = {
                    armed: hold.classList.contains("armed"),
                    toast: toast.classList.contains("is-shown"),
                    open: document.querySelector("#ovl").classList.contains("is-open"),
                    calls: window.__calls.slice()
                  };
                  resolve(out);
                  return;
                }
                setTimeout(tick, 25);
              };
              tick();
            }, 350);
          }, 300);
        });
        """,
    )
    assert got["shortWhileDown"] == {"armed": False, "filling": True, "toast": False}, got
    assert got["fillTransition"] == "1s", got
    assert got["retractClass"] is True, got
    assert got["retractTransition"] == "0.18s", got
    assert got["shortAfter"]["armed"] is False, got
    assert got["shortAfter"]["toast"] is False, got
    assert got["shortAfter"]["calls"] == [], got
    assert 900 <= got["fullElapsed"] <= 1600, got
    assert got["full"]["armed"] is True, got
    assert got["full"]["toast"] is True, got
    assert got["full"]["open"] is False, got
    builds = [c for c in got["full"]["calls"] if c["method"] == "build_epub"]
    assert len(builds) == 1, got
    assert builds[0]["args"][1].get("confirm_overwrite") is True, got

    # 不可观测性质（保留）：1000 只在共享按住辅助里出现一次。
    src = _ui_source()
    start = src.index("function makeHoldButton")
    shared = src[start:src.index("\n  function setView", start)]
    assert src.count("}, 1000);") == 1, "1000ms 必须只在共享按住辅助里出现一次"
    assert shared.count("}, 1000);") == 1, shared[-300:]


def case_ui_overwrite_toast_stays_until_undo():
    """浮字四条：灌满出、常驻（不限时）、只有撤销收、关窗不收。"""
    got = _rendered_dom(
        """
        window.__setView("meta");
        window.__setCurrentJob("j1");
        document.querySelector("#m-title").value = "x";
        window.__openOverwrite({kind: "product", name: "b", path: "b"});
        """,
        """
        return new Promise(function (resolve) {
          var hold = document.querySelector("#ovl-hold");
          var toast = document.querySelector("#ovl-toast");
          var fire = function (type) {
            hold.dispatchEvent(new PointerEvent(type, {pointerId: 1, bubbles: true, cancelable: true}));
          };
          fire("pointerdown");
          var started = performance.now();
          var waitArmed = function () {
            if (hold.classList.contains("armed") || performance.now() - started > 2000) {
              var afterFull = {
                toast: toast.classList.contains("is-shown"),
                open: document.querySelector("#ovl").classList.contains("is-open")
              };
              window.__closeOverwrite();
              var afterClose = toast.classList.contains("is-shown");
              // 常驻：观察一个 3.2 秒窗口（旧自动收起定时器是 3 秒），期间不许消失。
              var stayStarted = performance.now();
              var stayed = function () {
                var hiddenEarly = !toast.classList.contains("is-shown");
                if (!hiddenEarly && performance.now() - stayStarted < 3200) {
                  setTimeout(stayed, 25);
                  return;
                }
                var undoStarted = performance.now();
                var undo = function () {
                  hold.click();
                  if (!toast.classList.contains("is-shown") || performance.now() - undoStarted > 1500) {
                    resolve({afterFull: afterFull, afterClose: afterClose,
                             hiddenEarly: hiddenEarly,
                             afterUndo: toast.classList.contains("is-shown")});
                    return;
                  }
                  setTimeout(undo, 100);
                };
                undo();
              };
              stayed();
              return;
            }
            setTimeout(waitArmed, 25);
          };
          waitArmed();
        });
        """,
    )
    assert got["afterFull"]["toast"] is True, got
    assert got["afterFull"]["open"] is False, got
    assert got["afterClose"] is True, got
    assert got["hiddenEarly"] is False, got
    assert got["afterUndo"] is False, got


def case_ui_overwrite_confirm_only_after_the_hold():
    """只有按住确认才带 confirm_overwrite 重新发起；「换个位置」什么都不发起。"""
    got = _rendered_dom(
        """
        window.__setView("meta");
        window.__setCurrentJob("j1");
        document.querySelector("#m-title").value = "x";
        window.__openOverwrite({kind: "product", name: "b", path: "b"});
        """,
        """
        return new Promise(function (resolve) {
          var hold = document.querySelector("#ovl-hold");
          var ok = document.querySelector("#ovl-ok");
          var fire = function (type) {
            hold.dispatchEvent(new PointerEvent(type, {pointerId: 1, bubbles: true, cancelable: true}));
          };
          var builds = function () {
            return window.__calls.filter(function (c) { return c.method === "build_epub"; });
          };
          window.__calls = [];
          fire("pointerdown");
          setTimeout(function () {
            fire("pointerup");
            setTimeout(function () {
              var shortBuilds = builds();
              window.__calls = [];
              var started = performance.now();
              fire("pointerdown");
              var tick = function () {
                if (hold.classList.contains("armed") || performance.now() - started > 2000) {
                  var fullBuilds = builds();
                  window.__openOverwrite({kind: "product", name: "b", path: "b"});
                  window.__calls = [];
                  ok.click();
                  setTimeout(function () {
                    resolve({shortBuilds: shortBuilds, fullBuilds: fullBuilds,
                             okBuilds: builds(), okVisible: !ok.hidden});
                  }, 200);
                  return;
                }
                setTimeout(tick, 25);
              };
              tick();
            }, 350);
          }, 300);
        });
        """,
    )
    assert got["shortBuilds"] == [], got
    assert len(got["fullBuilds"]) == 1, got
    assert got["fullBuilds"][0]["args"][1].get("confirm_overwrite") is True, got
    assert got["okBuilds"] == [], got
    assert got["okVisible"] is True, got


def case_ui_overwrite_dialog_opens_while_still_on_meta():
    """撞同名时弹窗浮在 ④ 页上：先问完，才允许切处理页（2026-11-29 开发者定）。

    顺序：点「付梓」→ 界面不动（还在 ④ 页）→ 弹窗 → 确认 → 才切处理页。
    所以 `startBuild()` 里 `busyEnter("build"` 必须在 `build_epub` 的回包里、
    确认不是 `needs_confirm` 之后才调；撞车分支直接 `openOverwrite(...)` 返回。
    轮询里也留一条兜底：万一成了竞态（预检之后、写之前文件才冒出来），
    先退回 ④ 页再弹，别把弹窗浮在处理页上。
    """
    src = _ui_source()
    start = src.index("function startBuild(")
    end = src.index("function pollBuild(", start)
    body = src[start:end]
    i_need = body.find("res.needs_confirm")
    i_open = body.find("openOverwrite(")
    i_busy = body.find('busyEnter("build"')
    assert i_need >= 0 and i_open >= 0, "startBuild 里没有 needs_confirm → openOverwrite 的分支"
    assert i_busy >= 0, "startBuild 里找不到 busyEnter"
    assert i_need < i_open < i_busy, (
        f"忙态还是先于弹窗：needs_confirm@{i_need}、openOverwrite@{i_open}、"
        f"busyEnter@{i_busy}（要先等回包判完再切处理页）"
    )
    poll = src[end: src.index("// ---------- 交互", end)]
    i = poll.find("needs_confirm")
    assert i >= 0, "pollBuild 里的竞态兜底分支没了"
    tail = poll[i: i + 600]
    assert 'setView("meta")' in tail, f"竞态兜底没退回 ④ 页：{tail[:300]}"


def case_ui_overwrite_layers_sit_above_the_chrome():
    """遮罩在 .chrome（30）之上，浮字在遮罩之上、且挂在视口上。"""
    got = _rendered_dom(
        'window.__setView("meta"); window.__openOverwrite({kind: "product"});',
        """
        var scrim = document.querySelector("#ovl");
        var chrome = document.querySelector(".chrome");
        var toast = document.querySelector("#ovl-toast");
        var btn = document.querySelector("#btn-theme");
        var r = btn.getBoundingClientRect();
        var hit = document.elementFromPoint(r.left + r.width/2, r.top + r.height/2);
        return {
          scrimZ: getComputedStyle(scrim).zIndex,
          chromeZ: getComputedStyle(chrome).zIndex,
          toastZ: getComputedStyle(toast).zIndex,
          toastPos: getComputedStyle(toast).position,
          hitIsTheme: !!hit && btn.contains(hit),
          hitTag: hit ? hit.tagName : null
        };
        """,
    )
    assert int(got["scrimZ"]) > int(got["chromeZ"]), got
    assert got["toastZ"] == "50", got
    assert got["toastPos"] == "fixed", got
    assert got["hitIsTheme"] is False, got


# ---------- 第三批设计定稿：结果页动作条 / 两处「输出到」 ----------
# 三份稿：designs/主按钮位置-两页对齐-2.html（甲版）、
# designs/偏好页-输出到-清空与换目录-2.html、designs/④页-输出到-两种状态.html。
# 与前两批一样只读 ui.html，钉「定稿里的尺寸与状态不许在落地时走样」。


def case_ui_result_actions_are_a_window_band():
    """② 结果页动作条挂到窗口层，复核/装帧等宽（丙方案）。

    · `.actions` 绝对定位贴窗口（left/right 28、bottom 14），右缘与 ④ 页「付梓」重合；
    · `.ghost` 全站左右内边距 22px，`#view-result` 不再有 30px 特例覆盖；
    · 两枚并排按钮靠 `--action-min-width` 等宽；不管 ③ 复核页与 ④ 页的动作条。
    """
    got = _rendered_dom(
        "",
        """
        var out = {vw: innerWidth, vh: innerHeight};
        var box = function (el) { var r = el.getBoundingClientRect(); return {width: r.width, height: r.height, left: r.left, right: r.right, bottom: r.bottom}; };
        window.__render({name: "x.txt", stats: {}, dropped: {}, fixed: {}, merged: {}, lines: {}, alerts: [], content_state: "text", kind: "txt"});
        var actions = document.querySelector("#view-result .actions");
        var review = document.querySelector("#btn-review");
        var epub = document.querySelector("#btn-epub");
        var discard = document.querySelector("#btn-discard");
        out.actions = box(actions);
        out.actionsPosition = getComputedStyle(actions).position;
        out.review = box(review); out.epub = box(epub); out.discard = box(discard);
        out.reviewMin = getComputedStyle(review).minWidth;
        out.epubMin = getComputedStyle(epub).minWidth;
        out.discardMin = getComputedStyle(discard).minWidth;
        out.reviewPadding = getComputedStyle(review).padding;
        out.epubRight = epub.getBoundingClientRect().right;
        window.__renderDone({stem: "x", title: "x", author: "", chapters: 1, alerts: []});
        out.done = Array.prototype.slice.call(document.querySelectorAll("#view-done .done-exit-row button"))
          .map(function (b) { return {min: getComputedStyle(b).minWidth, width: b.getBoundingClientRect().width}; });
        window.__renderMeta({});
        out.buildRight = document.querySelector("#btn-build").getBoundingClientRect().right;
        return out;
        """,
    )
    assert got["actionsPosition"] == "absolute", got
    assert abs(got["actions"]["left"] - 28) <= 0.5, got
    assert abs((got["vw"] - got["actions"]["right"]) - 28) <= 0.5, got
    assert abs((got["vh"] - got["actions"]["bottom"]) - 14) <= 0.5, got
    assert abs(got["review"]["width"] - got["epub"]["width"]) <= 0.5, got
    assert got["reviewMin"] == "90.09px" and got["epubMin"] == "90.09px", got
    assert got["discardMin"] == "auto", got
    assert got["discard"]["width"] < 90, got
    assert got["reviewPadding"] == "12px 22px", got
    assert all(button["min"] == "90.09px" and button["width"] >= 90.09 for button in got["done"]), got
    assert abs(got["epubRight"] - got["buildRight"]) <= 0.5, got


def case_ui_prefs_outdir_has_a_clear_cross():
    """偏好页「输出到」：路径可点换目录、箭头常驻、有目录时出清空叉。

    定稿 `designs/偏好页-输出到-清空与换目录-2.html`：
      · 叉是 `.pf-pick` 外面的兄弟节点，视觉 11×11、热区 26×26、印色；
      · 悬停不铺底、不缩放（2026-11-28 开发者口径，盖过稿里的 10% 底）；
      · 清空 = `prefPatch({outdir: ""})`，箭头不吃任何状态逻辑。
    """
    render = 'window.__setView("prefs"); window.__setPrefOutdir("G:\\\\a\\\\b");'
    evaluate = """
        var pick = document.querySelector("#pf-outdir");
        var chev = document.querySelector("#pf-chev");
        var clear = document.querySelector("#pf-outdir-clear");
        var out = {};
        out.order = !!(pick && chev && clear)
          && !!(pick.compareDocumentPosition(chev) & Node.DOCUMENT_POSITION_FOLLOWING)
          && !!(chev.compareDocumentPosition(clear) & Node.DOCUMENT_POSITION_FOLLOWING);
        out.pick2 = !!(clear && clear.parentElement && clear.parentElement.classList.contains("pf-pick2"));
        var chevBefore = chev.getBoundingClientRect();
        window.__setPrefOutdir("G:\\\\a\\\\b");
        var chevAfter = chev.getBoundingClientRect();
        out.chevStable = chevBefore.left === chevAfter.left && chevBefore.top === chevAfter.top;
        var cr = clear.getBoundingClientRect();
        var sr = clear.querySelector("svg").getBoundingClientRect();
        out.clear = {
          width: cr.width, height: cr.height, hidden: clear.hidden,
          color: getComputedStyle(clear).color,
          background: getComputedStyle(clear).backgroundColor,
          transform: getComputedStyle(clear).transform,
          svgWidth: sr.width, svgHeight: sr.height
        };
        window.__setPrefOutdir("");
        out.hiddenWhenEmpty = clear.hidden;
        window.__setPrefOutdir("G:\\\\a\\\\b");
        window.__calls = [];
        clear.click();
        out.clearClick = {calls: window.__calls.slice(), hiddenAfter: clear.hidden};
        window.__calls = [];
        pick.click();
        out.pathCalls = window.__calls.slice();
        return out;
        """
    got = _rendered_dom(render, evaluate, hover="#pf-outdir-clear", color_scheme="light")
    assert got["order"] is True, got
    assert got["pick2"] is True, got
    assert got["chevStable"] is True, got
    assert got["clear"]["width"] == 26 and got["clear"]["height"] == 26, got
    assert got["clear"]["hidden"] is False, got
    assert got["clear"]["color"] == "rgb(168, 58, 46)", got
    assert got["clear"]["background"] in ("rgba(0, 0, 0, 0)", "transparent"), got
    assert got["clear"]["transform"] == "none", got
    assert got["clear"]["svgWidth"] == 11 and got["clear"]["svgHeight"] == 11, got
    assert got["hiddenWhenEmpty"] is True, got
    assert [c["args"][0] for c in got["clearClick"]["calls"] if c["method"] == "prefs_save"] == [{"outdir": ""}], got
    assert got["clearClick"]["hiddenAfter"] is True, got
    assert any(c["method"] == "pick_dir" for c in got["pathCalls"]), got
    # 深色主题：同一套几何与行为，叉的颜色跟着 --seal（#D65E4D）。
    dark = _rendered_dom(render, evaluate, hover="#pf-outdir-clear", color_scheme="dark")
    assert dark["order"] is True and dark["pick2"] is True, dark
    assert dark["clear"]["width"] == 26 and dark["clear"]["height"] == 26, dark
    assert dark["clear"]["hidden"] is False, dark
    assert dark["clear"]["color"] == "rgb(214, 94, 77)", dark
    assert dark["clear"]["background"] in ("rgba(0, 0, 0, 0)", "transparent"), dark
    assert dark["clear"]["transform"] == "none", dark
    assert dark["clear"]["svgWidth"] == 11 and dark["clear"]["svgHeight"] == 11, dark
    assert dark["hiddenWhenEmpty"] is True, dark


def case_ui_meta_outdir_follows_prefs_and_clears():
    """④ 页「输出到」：空 = 跟随偏好；有值才出叉，叉在路径与「选目录」之间。

    定稿 `designs/④页-输出到-两种状态.html`：
      · placeholder 是「跟随偏好」，不是偏好路径（提示字才不会变成值）；
      · 叉与偏好页同一枚（视觉 11、热区 26），位置 [路径][叉][选目录]；
      · 行高先定死 29px、间距 6px，叉出现不顶高这一行；
      · 点叉只清这一本的单本覆盖，退回跟随偏好，不动偏好文件。
    """
    src = _ui_source()
    tag = re.search(r'<input[^>]*id="m-outdir"[^>]*>', src)
    assert tag, "找不到 ④ 页输出目录输入框"
    assert 'placeholder="跟随偏好"' in tag.group(0), tag.group(0)

    inp = src.find('id="m-outdir"')
    clear = src.find('id="m-outdir-clear"')
    btn = src.find('id="btn-outdir"')
    assert 0 < inp < clear < btn, "叉不在路径与「选目录」之间"

    i = src.find(".dd-clear {")
    assert i >= 0, "找不到 .dd-clear 样式"
    seg = src[i: src.index("}", i)]
    for needle in ("width: 26px", "height: 26px", "color: var(--seal)"):
        assert needle in seg, f"清空叉缺「{needle}」：{seg}"
    i = src.find(".dd-clear svg {")
    assert i >= 0, "找不到清空叉的 svg 尺寸"
    seg = src[i: src.index("}", i)]
    assert "width: 11px" in seg and "height: 11px" in seg, f"叉的视觉不是 11×11：{seg}"

    i = src.find(".outdir-row {")
    seg = src[i: src.index("}", i)]
    assert "height: 29px" in seg and "gap: 6px" in seg, f"这一行没定死 29/6：{seg}"

    i = src.find(".dd-clear:hover svg path {")
    assert i >= 0, "叉悬停没有加粗笔画"
    seg = src[i: src.index("}", i)]
    assert "stroke-width: 1.9" in seg and "background" not in seg, seg

    start = src.index("function syncOutdirClear(")
    body = src[start: src.index("\n  function ", start)]
    assert 'clear.hidden = inp.value.trim() === ""' in body, body

    start = src.index('el("m-outdir").addEventListener("input"')
    seg = src[start: start + 700]
    assert "syncOutdirClear" in seg and "syncMoreNote" in seg, seg

    start = src.index('el("m-outdir-clear").addEventListener("click"')
    seg = src[start: start + 500]
    assert 'el("m-outdir").value = ""' in seg, "点叉没有把这一本清空"
    assert "syncOutdirClear" in seg and "syncMoreNote" in seg, seg

    # 每次进 ④ 页 value 归空、叉也必须跟着藏
    meta = src[src.find("function renderMeta"):]
    meta = meta[:meta.find('setView("meta")')]
    assert 'el("m-outdir").value = ""' in meta
    assert "syncOutdirClear" in meta, "renderMeta 没把叉摆回隐藏"


def case_ui_meta_outdir_row_aligns_with_the_ticks():
    """④ 页「输出到」撤 4px 补偿，标签与 16px 自绘勾同为对齐 429。

    · `.outdir-row` 不再有 `padding-left: 4px`，也不用别的方式左移这一行；
    · 上面 `.check-row` 的自绘勾是 16px，勾已自绘后勾左缘＝行左缘；
    · `.check-row` 12px 字 + `line-height: 1.65` 得 19.8px 行高，不许被勾撑高。

    真实像素要在真 Chrome 里量（tools/ 的界面回归）；这条用例钉住造成对齐 429 的
    CSS，以后把 4px 补偿加回来或把勾改大时能立刻红。
    """
    src = _ui_source()
    i = src.find(".outdir-row {")
    assert i >= 0, "找不到 .outdir-row 的样式"
    seg = src[i: src.index("}", i)]
    assert not re.search(r"padding(?:-left)?\s*:\s*[^;}]*\b4px\b", seg), (
        f"「输出到」这一行仍有 4px 左补偿，不能对齐 429：{seg}"
    )
    j = src.find(".check-row {")
    assert j >= 0, "找不到 .check-row 的样式"
    row = src[j: src.index("}", j)]
    assert "font-size: var(--fs-12)" in row and "line-height: 1.65" in row, (
        f"勾行行高不再是 12px × 1.65 = 19.8px：{row}"
    )
    assert not re.search(r"(?:^|[;{\n]\s*)(?:height|padding|padding-top|padding-bottom)\s*:", row), (
        f"勾行被显式撑高或加纵向 padding：{row}"
    )
    t = src.find('.check-row input[type="checkbox"] {')
    assert t >= 0, "找不到 16px 自绘勾"
    tick = src[t: src.index("}", t)]
    for needle in ("appearance: none", "-webkit-appearance: none", "width: 16px", "height: 16px"):
        assert needle in tick, f"自绘勾缺「{needle}」，无法保持 429 对齐：{tick}"


def case_ui_meta_outdir_text_is_optically_centered():
    """④ 页「输出到」里三段字的墨迹中线两两 ≤0.5px —— 真浏览器 4 倍截图量。

    输入框内边距上下不对称时，字在框里会被推高/压低；`.outdir-row` 又给输入框加了
    `top: 1px` 的补偿。这段补偿怎么来的见设计稿，用户能感知的只有一件事：
    **三段字有没有落在同一根墨迹中线上**。

    旧写法断言 `padding: 4px 0 5px`、`top: 1px` 两个样式字面量：换个等价写法
    （`top: 1.0px`）就红，而字其实一个字都没动；反过来把上下内边距改坏、
    只要那两个串还在，它也可能绿。现在走 `tools/e2e_ink.py` 的 4 倍截图管线
    （`--only inkmeta`），量的是**墨迹**中线 —— DOM 盒子的 top+height/2 不等于
    字形中心，薄盒子上会得出假绿。

    0.7.0 起界面走系统字体栈；量测在系统字体下执行，判据（0.5px）本身不动。
    """
    label = "④ 页输出到三段文字墨迹居中对齐"
    _assert_scenario_ok("inkmeta", label)
    # 前置：真的量到三对中线，否则「没量到」会被当成通过（空判）。
    detail = _scenario_detail("inkmeta", label)
    assert "三对中线差" in detail, f"没量到三对中线差：{detail!r}"
    pairs = detail.count("=")
    assert pairs >= 3, f"只量到 {pairs} 对中线差：{detail!r}"


def case_ui_mobile_meta_header_stays_pinned_and_centered():
    """手机 ④ 页：页名与返回箭头同处 52px 顶栏，居中且滚动时不跟着内容走。

    0.7.1 用户反馈：小屏手机/展开更多选项后，页名随滚动上下移动，返回箭头却固定在
    左上角。根因是 `.scroll` 为纵向 flex，`.pagetop` 默认 `flex-shrink: 1` 被压扁，
    且它本身在滚动容器里而不是吸顶。这里用 390×667 真渲染量：静止与滚动后顶栏
    中心都必须与 44×44 箭头中心同在 y=26，滚动后顶栏 top 仍为 0。
    """
    got = _rendered_dom(
        """
        window.__setView("meta");
        document.documentElement.setAttribute("data-mobile", "1");
        document.querySelector("#more-options").open = true;
        """,
        """
        var sc = document.querySelector("#view-meta .scroll");
        var pt = document.querySelector("#view-meta .pagetop");
        var bk = document.getElementById("btn-meta-back");
        sc.scrollTop = 0;
        var r0 = pt.getBoundingClientRect();
        var b0 = bk.getBoundingClientRect();
        sc.scrollTop = 120;
        var r1 = pt.getBoundingClientRect();
        var b1 = bk.getBoundingClientRect();
        return {
          scrollable: sc.scrollHeight > sc.clientHeight,
          st: sc.scrollTop,
          restTop: r0.top,
          restHeight: r0.height,
          restPtCenter: r0.top + r0.height / 2,
          restBkCenter: b0.top + b0.height / 2,
          scrolledTop: r1.top,
          scrolledHeight: r1.height,
          scrolledPtCenter: r1.top + r1.height / 2,
          scrolledBkCenter: b1.top + b1.height / 2
        };
        """,
        viewport=(390, 667),
        needs_fonts=False,
    )
    assert got["scrollable"] is True and got["st"] >= 100, f"测试内容没滚起来，测不到吸顶：{got}"
    assert abs(got["restHeight"] - 52) <= 0.5, f"静止时顶栏不是 52px 高：{got}"
    assert abs(got["restTop"]) <= 0.5, f"静止时顶栏没贴顶：{got}"
    assert abs(got["restPtCenter"] - got["restBkCenter"]) <= 0.5, f"静止时页名与箭头不居中：{got}"
    assert abs(got["scrolledTop"]) <= 0.5, f"滚动后页名跟着内容滚走了：{got}"
    assert abs(got["scrolledHeight"] - 52) <= 0.5, f"滚动后顶栏被压扁了：{got}"
    assert abs(got["scrolledPtCenter"] - got["scrolledBkCenter"]) <= 0.5, f"滚动后页名与箭头不居中：{got}"


def case_ui_prefs_outdir_text_and_arrow_are_optically_centered():
    """偏好页「输出到」：路径文字与右侧箭头的墨迹中线差 ≤1px（深浅两版都要）。

    开发者 0.4.0 测试期记下的已知问题：旧量法把行高当字高、把 `‹` 当成页面上的
    `›`，于是加了 `top:-2px` 反而把箭头推歪。用户看到的是「文字和箭头齐不齐」。
    这里走 `--only inkchev` 的 4 倍截图量墨迹中线，浅色、深色两版都断。

    0.7.0 起界面走系统字体栈；量测在系统字体下执行，判据（1px）本身不动。
    """
    label = "输出目录文字与箭头墨迹居中对齐"
    _assert_scenario_ok("inkchev", label)
    # 前置：两版都真的量到了墨迹，别让「没量到」混成通过。
    _assert_scenario_ok("inkchev", "深浅两版都量到了墨迹")
    detail = _scenario_detail("inkchev", label)
    assert "浅色版" in detail and "深色版" in detail, f"两版没都量到：{detail!r}"


def case_ui_meta_option_labels_have_no_explanations():
    """④ 页「更多选项」两条：内嵌字体只有四个字、AZW3 只写「导出 AZW3」。

    定稿 designs/④页-输出到-两种状态.html 的七条之②③④：
      · 内嵌字体 —— 删「（约 2 MB，关掉包更小）」与 title；
      · 「同时导出 AZW3（Kindle 用）」→「导出 AZW3」。
    （与 AGENTS.md「界面上只写四个字」同一条规矩。）
    """
    got = _rendered_dom(
        'window.__renderMeta({});',
        """
        var label = document.querySelector("#m-azw3-label");
        var row = document.querySelector("#m-azw3-row");
        var view = document.querySelector("#view-meta");
        var surrounding = row ? row.outerHTML : "";
        return {
          exists: !!label,
          labelText: label ? label.textContent : "",
          labelTag: label ? label.tagName : "",
          noTitleOnLabel: !!label && !label.hasAttribute("title"),
          noTitleOnRow: !!row && !row.hasAttribute("title"),
          noSameTime: !surrounding.includes("同时导出"),
          noKindle: !surrounding.includes("Kindle"),
          noMfonts: !document.querySelector("#m-fonts"),
          noEmbeddedFontsConflict: !!view && !view.textContent.includes("内嵌字体")
        };
        """,
    )
    assert got["exists"] is True, got
    assert got["labelText"] == "导出 AZW3", got
    assert got["labelTag"] == "SPAN", got
    assert got["noTitleOnLabel"] is True, got
    assert got["noTitleOnRow"] is True, got
    assert got["noSameTime"] is True, got
    assert got["noKindle"] is True, got
    assert got["noMfonts"] is True, got
    assert got["noEmbeddedFontsConflict"] is True, got


def case_ui_meta_facts_row_is_gone():
    """④ 页「原文 TXT · 一百回 · 已校定」那一行整行不显示（连那条横线）。

    定稿 designs/④页-输出到-两种状态.html 的七条之一：删节点、删填值那行、
    删 .more 的 border-top —— 稿是按「删掉」画的，不是 display:none。
    """
    got = _rendered_dom(
        'window.__renderMeta({facts: ["SHOULD_NOT_APPEAR"]});',
        """
        var more = document.querySelector("#more-options");
        var view = document.querySelector("#view-meta");
        var styles = more ? getComputedStyle(more) : null;
        return {
          noMfacts: !document.querySelector("#m-facts"),
          noMetaFacts: !document.querySelector(".meta-facts"),
          noInjectedFacts: !!view && !view.innerHTML.includes("SHOULD_NOT_APPEAR"),
          noInjectedFactsInSummary: !!more && !more.textContent.includes("SHOULD_NOT_APPEAR"),
          moreExists: !!more,
          borderTopWidth: styles ? styles.borderTopWidth : "missing",
          borderTopStyle: styles ? styles.borderTopStyle : "missing"
        };
        """,
    )
    assert got["noMfacts"] is True, got
    assert got["noMetaFacts"] is True, got
    assert got["noInjectedFacts"] is True, got
    assert got["noInjectedFactsInSummary"] is True, got
    assert got["moreExists"] is True, got
    assert got["borderTopWidth"] == "0px", got
    assert got["borderTopStyle"] == "none", got


def case_ui_prefs_outdir_text_is_not_clipped():
    """「与书稿放在一起」不能被行盒按 cap 高修短后又被 overflow 裁掉。"""
    got = _rendered_dom(
        'window.__setView("prefs");',
        """
        var v = document.querySelector("#pf-outdir-v");
        var c = getComputedStyle(v);
        return {
          text: v.textContent, clientHeight: v.clientHeight, scrollHeight: v.scrollHeight,
          fontSize: c.fontSize, lineHeight: c.lineHeight, overflow: c.overflow
        };
        """,
    )
    assert got["text"] == "与书稿放在一起", got
    assert got["clientHeight"] >= 12, got
    assert got["scrollHeight"] <= got["clientHeight"] + 1, got


def case_ui_about_qr_settles_hidden_after_hover():
    """悬停中途离开后，二维码必须落到完全透明并隐藏，不许停在半透明。

    headless Chromium 复现不出 WebView2 那次「卡在半透明」，所以这条钉的是
    最终状态契约（opacity=0、visibility=hidden），不是红过的现场。
    """
    got = _rendered_dom(
        'window.__setView("about");',
        """
        var qr = document.querySelector(".ab-qr");
        var c = getComputedStyle(qr);
        return {opacity: c.opacity, visibility: c.visibility};
        """,
        hover=".ab-donate",
        unhover=True,
    )
    assert got["opacity"] == "0", got
    assert got["visibility"] == "hidden", got


def case_ui_accept_flip_text_fits_the_button():
    """校定按钮翻上来的字必须放得进内容区，不许被 overflow 裁掉。"""
    got = _rendered_dom(
        "window.__renderReview({name: 'x', groups: []});",
        """
        var flip = document.querySelector("#btn-accept .flip");
        var b = document.querySelector("#btn-accept .flip .b");
        return {
          text: b ? b.textContent : null,
          flipClient: flip ? flip.clientWidth : null,
          flipClientHeight: flip ? flip.clientHeight : null,
          bScroll: b ? b.scrollWidth : null,
          bScrollHeight: b ? b.scrollHeight : null,
          buttonWidth: document.querySelector("#btn-accept").getBoundingClientRect().width,
          buttonHeight: document.querySelector("#btn-accept").getBoundingClientRect().height
        };
        """,
    )
    assert got["text"] == "装帧", got
    assert got["bScroll"] <= got["flipClient"], got
    assert got["bScrollHeight"] <= got["flipClientHeight"], got
    assert abs(got["buttonWidth"] - 90.09) <= 0.5, got
    assert got["buttonHeight"] == 46, got


def case_ui_check_marks_are_real_svg():
    """所有共用勾都必须是 SVG 命名空间的 path，且几何真的画得出来。"""
    got = _rendered_dom(
        """
        window.__setView("prefs");
        window.__setPrefChk("pf-fonts", true);
        document.querySelector("#more-options").open = true;
        """,
        """
        var NS = "http://www.w3.org/2000/svg";
        var svgs = Array.prototype.slice.call(document.querySelectorAll("svg[data-icon=check]"));
        var pfPath = document.querySelector(".pf-chk.on .box svg path");
        var delPath = document.querySelector("#pf-del .tick svg path");
        var pfBox = pfPath ? pfPath.getBBox().width : null;
        var delBox = delPath ? delPath.getBBox().width : null;
        var pfOpacity = pfPath ? getComputedStyle(pfPath).opacity : null;
        window.__setView("meta");
        document.querySelector("#more-options").open = true;
        var rowPath = document.querySelector("#m-azw3-row .check-mark svg path");
        return {
          count: svgs.length,
          allSvgNs: svgs.every(function (s) { return s.namespaceURI === NS; }),
          allPathsSvgNs: svgs.every(function (s) {
            return s.firstElementChild && s.firstElementChild.namespaceURI === NS;
          }),
          pfBox: pfBox,
          delBox: delBox,
          rowBox: rowPath ? rowPath.getBBox().width : null,
          pfOpacity: pfOpacity
        };
        """,
        needs_fonts=False,
    )
    assert got["count"] >= 4, got
    assert got["allSvgNs"] is True, got
    assert got["allPathsSvgNs"] is True, got
    assert got["pfBox"] and got["pfBox"] > 0, got
    assert got["delBox"] and got["delBox"] > 0, got
    assert got["rowBox"] and got["rowBox"] > 0, got
    assert got["pfOpacity"] == "1", got


# ---------- 用例表 ----------

def case_noteref_style_is_superscript_and_visible():
    """成品样式表里注码的真计算样式：小一号、上标、不带动下划线、浅色下是印色。

    KPW3 实测：没有 `a.noteref` 规则时它只是一段普通行内数字，夹在中文长段里
    几乎看不见。这里在真浏览器里量计算样式，不看源码字符串。
    深色模式不写死颜色：常规规则里没有 color，浅色块之外一律跟随阅读器
    （由 test_epub 的深色模式契约守住）。
    """
    from huoban.epub import _css_text

    css = _css_text(None)
    page = Path(tempfile.mkdtemp(prefix="t2e-noteref-")) / "noteref.html"
    page.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        + css
        + "</style></head><body><p>正文<a class='noteref' href='#n1'>1</a>继续。</p></body></html>",
        encoding="utf-8",
    )
    evaluate = """
        var a = document.querySelector("a.noteref");
        var st = getComputedStyle(a);
        return {
          fontSize: st.fontSize,
          verticalAlign: st.verticalAlign,
          decoration: st.textDecorationLine,
          color: st.color,
          bodySize: getComputedStyle(document.body).fontSize
        };
        """
    got = _rendered_dom("", evaluate, source=page, needs_fonts=False, color_scheme="light")
    assert got["bodySize"] == "16px", got
    assert got["fontSize"] == "12px", got          # 0.75em × 16px
    assert got["verticalAlign"] == "super", got
    assert got["decoration"] == "none", got
    assert got["color"] == "rgb(168, 58, 46)", got  # 浅色下的印色 #A83A2E
    # 深色主题：几何不变；颜色**不写死**（浅色块不生效，跟随阅读器）。
    dark = _rendered_dom("", evaluate, source=page, needs_fonts=False, color_scheme="dark")
    assert dark["fontSize"] == "12px", dark
    assert dark["verticalAlign"] == "super", dark
    assert dark["decoration"] == "none", dark
    assert dark["color"] != "rgb(168, 58, 46)", dark


def case_reimport_reuses_outdir_when_path_has_uppercase():
    """R1-10：源路径含大写字母时，同源重导必须复用目录，不增生 `(2)`。

    `claim.json` 里存的是 casefold 后的路径，比较端却拿 `resolve()` 的原样
    字符串 —— Windows 上 `D:\\Books\\BookOne.txt` 与 casefold 后的写法永远不等。
    后果是同一个文件每导一次就多一个 `<书名> (2)_gui`，用户以为程序在复制书。
    """
    from gui import workdir as wd
    from gui.api import _import_outdir

    root = _tmp_root("r110")
    bookdir = root / "Books"
    bookdir.mkdir()
    src = bookdir / "BookOne.TXT"
    src.write_text(SAMPLE, encoding="utf-8")

    old_root = os.environ.get("HUOBAN_WORK_ROOT")
    try:
        os.environ["HUOBAN_WORK_ROOT"] = str(root / "appwork")
        # 这条测的是 `<书名>_gui` 的复用；「只留成书」勾上时根本没有这个目录
        # （成品直接落源文件目录），所以显式关掉它。
        with _prefs_for(single_file=False, outdir=""):
            # 第一段：端到端连跑两次 GUI 导入（就是报告里复现的那个场景）
            s1 = Session(source=src, adjust=None)
            Api()._run_import(Job(job_id="r110a"), s1)
            s2 = Session(source=src, adjust=None)
            Api()._run_import(Job(job_id="r110b"), s2)
        assert s2.outdir == s1.outdir, (
            f"端到端同源重导增生：第一次 {s1.outdir.name}，第二次 {s2.outdir.name}"
        )
        assert not [
            p.name for p in s1.outdir.parent.iterdir() if p.name.endswith("(2)_gui")
        ], "同源重导增生出了 (2) 目录"

        # 第二段：直接钉 `_import_outdir` 这个判定点（不经过清洗，失败时定位更近）
        first = _import_outdir(src, "同一本")
        first.mkdir()
        assert wd.write_claim(src, first) is True, "claim 没写进去，用例无法复现"
        again = _import_outdir(src, "同一本")
    finally:
        if old_root is None:
            os.environ.pop("HUOBAN_WORK_ROOT", None)
        else:
            os.environ["HUOBAN_WORK_ROOT"] = old_root

    assert again == first, f"路径含大写时同源重导没有复用，给了：{again.name}"


def case_failed_azw3_commit_does_not_claim_source_deleted():
    """R1-11：原稿与 AZW3 目标是硬链接、转换失败 → `source_deleted` 必须与磁盘一致。

    撞原稿走的是「覆盖确认」分支：旧代码无条件把 `source_deleted` 标真，理由是
    「原稿已经在 `_commit_part` 里进了回收站」。可 AZW3 转换失败时根本没提交，
    真正的原稿路径还好端端在盘上 —— 界面却告诉用户「原稿已删除」。
    """
    root = _tmp_root("r111")
    src = root / "原书.txt"
    src.write_text(SAMPLE, encoding="utf-8")
    before = src.read_bytes()
    session = _fake_session(root)
    session.source = src
    azw3_path = session.outdir / "假书.azw3"
    os.link(src, azw3_path)  # 目标与原稿同一 inode：_build_plan 会认成撞原稿

    import gui.api as api_mod

    real = api_mod.Api._export_azw3

    def fail(_self, _epub_path, _azw3_path):
        return {"error": "模拟转换失败"}

    api_mod.Api._export_azw3 = fail
    job = Job(job_id="r111")
    try:
        Api()._run_build(
            job,
            session,
            {
                "title": "假书",
                "format": "epub+azw3",
                "delete_source": True,
                "confirm_overwrite": True,
                "fonts": False,
            },
        )
    finally:
        api_mod.Api._export_azw3 = real

    assert src.exists() and src.read_bytes() == before, "原稿被动了"
    payload = job.payload or {}
    assert payload.get("source_deleted") is False, (
        "payload 说原稿已删除，但原路径还在盘上："
        f"source_deleted={payload.get('source_deleted')!r}"
    )


def case_second_build_before_the_first_finishes_is_refused():
    """R4-01：同一 Session 在首个 build 完成前再调 `build_epub` → 第二次被拒。

    原来两个调用各自起 worker、各自做同步预检：预检那一刻目标文件还不存在，
    于是两个 worker 写同一路径，都报「成功」，后者静默盖掉前者。判据：第二次
    必须立刻拿到错误、不起 worker；最后成品只有一份。
    """
    import threading

    root = _tmp_root("r401")
    session = _fake_session(root)
    session.source = root / "假书.txt"
    session.source.write_text(SAMPLE, encoding="utf-8")

    api = Api()
    with api._lock:
        api._sessions["s1"] = session

    started = threading.Event()
    release = threading.Event()
    real_run = api._run_build

    def slow_run(job, sess, meta):
        started.set()
        if not release.wait(30):
            raise RuntimeError("用例卡住：没有放行第一个 build")
        return real_run(job, sess, meta)

    api._run_build = slow_run
    try:
        first = api.build_epub("s1", {"title": "假书", "fonts": False})
        assert first.get("job_id"), f"第一个 build 没起任务：{first}"
        assert started.wait(10), "第一个 build 没跑起来"
        second = api.build_epub("s1", {"title": "假书", "fonts": False})
        assert not second.get("job_id"), f"并发第二次 build 没被拒绝：{second}"
        assert second.get("error"), f"拒绝时没给一句人话：{second}"
        builds = [j for j in api._jobs.values() if j.stage == "build"]
        assert len(builds) == 1, f"起了 {len(builds)} 个 build worker"
    finally:
        release.set()

    job_id = first["job_id"]
    deadline = time.time() + 60
    while time.time() < deadline and not api.job_poll(job_id).get("done"):
        time.sleep(0.02)
    poll = api.job_poll(job_id)
    assert poll.get("done"), "第一个 build 没跑完"
    assert not poll.get("error"), poll
    products = [p.name for p in session.outdir.iterdir() if p.suffix == ".epub"]
    assert products == ["假书.epub"], f"成品不是恰好一份：{products}"


def case_concurrent_prefs_saves_keep_both_keys():
    """R4-02：两个并发 `prefs_save` 各改不同键 → 两个键都要留住。

    原实现是「load → 改一个键 → save 整份」：两个调用都读到旧值后再各写整份，
    后写的那份把另一个键盖回旧值。界面两次都回 `ok: true`，用户却在下次启动
    发现有一个选项自己变回去了。
    """
    import threading

    from gui import prefs as prefs_mod

    root = _tmp_root("r402")
    old_path = os.environ.get("HUOBAN_PREFS_PATH")
    os.environ["HUOBAN_PREFS_PATH"] = str(root / "prefs.json")
    real_save = prefs_mod.save
    results: list[dict] = []

    def slow_save(prefs, path=None):
        # 把「两个调用都读完、都准备写」的那个窗口固定下来：不加这一下，
        # 线程可能读完就写完了，竞态能不能撞上全看调度，用例会时红时绿。
        time.sleep(0.08)
        return real_save(prefs, path)

    start = threading.Barrier(3)

    def one(patch):
        start.wait(timeout=10)
        results.append(Api().prefs_save(patch))

    prefs_mod.save = slow_save
    try:
        t1 = threading.Thread(target=one, args=({"format": "azw3"},))
        t2 = threading.Thread(target=one, args=({"fonts": False},))
        t1.start()
        t2.start()
        start.wait(timeout=10)
        t1.join(30)
        t2.join(30)
        saved = prefs_mod.load()
    finally:
        prefs_mod.save = real_save
        if old_path is None:
            os.environ.pop("HUOBAN_PREFS_PATH", None)
        else:
            os.environ["HUOBAN_PREFS_PATH"] = old_path

    assert len(results) == 2 and all(r.get("ok") for r in results), results
    assert saved["format"] == "azw3", f"format 被另一个键的写入盖掉了：{saved}"
    assert saved["fonts"] is False, f"fonts 被另一个键的写入盖掉了：{saved}"


def case_discard_releases_every_alias_of_the_session():
    """R4-03：`apply_adjust` 之后用新 jobId 丢弃 → 旧 jobId 与正文缓存都要释放。

    重跑清洗会在新 jobId 下登记同一个 Session，旧 id 为了兼容撤销保留着。
    但「不要了」只 pop 了传进来的那一个键：旧 id 继续指着同一个 Session，
    `CleanResult`（整本正文）与复核缓存永远不释放。
    """
    root = _tmp_root("r403")
    src = root / "原书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    def wait(api, jid, timeout=60):
        deadline = time.time() + timeout
        poll = api.job_poll(jid)
        while time.time() < deadline and not poll.get("done"):
            time.sleep(0.02)
            poll = api.job_poll(jid)
        return poll

    api = Api()
    jid = api.import_file(str(src))["job_id"]
    first = wait(api, jid)
    assert first.get("done") and not first.get("error"), first

    again = api.apply_adjust(jid, None)
    jid2 = again.get("job_id")
    assert jid2, f"apply_adjust 没起任务：{again}"
    second = wait(api, jid2)
    assert second.get("done") and not second.get("error"), second

    session = api._sessions.get(jid)
    assert session is not None and api._sessions.get(jid2) is session
    session.extra["review"] = ("stamp", [])
    session.extra["raw_lines"] = ["原始正文"]

    api.discard(jid2)

    assert jid not in api._sessions, "旧 jobId 还留在会话表里（正文缓存释放不掉）"
    assert jid2 not in api._sessions, "新 jobId 没释放"
    assert "review" not in session.extra, "复核缓存没释放"
    assert "raw_lines" not in session.extra, "正文缓存没释放"


def case_import_refuses_work_files_that_alias_the_source():
    """R1-05：work 区的 claim.json / adjust.json 是输入的硬链接 → 必须失败。

    只做到「原稿没被改」不够：写入被静默跳过时界面仍报导入成功，用户拿到
    一份没有归属记录/没有调整记录的会话，后面重导还会增生 `(2)`。判据是
    **明确报错**，不是静默降级。
    """
    import gui.api as api_mod
    from gui import workdir as wd

    root = _tmp_root("alias")
    for name in ("claim.json", "adjust.json"):
        src = root / f"原书_{name}.txt"
        src.write_text(SAMPLE, encoding="utf-8")
        before = src.read_bytes()

        old_root = os.environ.get("HUOBAN_WORK_ROOT")
        try:
            os.environ["HUOBAN_WORK_ROOT"] = str(root / "appwork" / name)
            work = wd.ensure(src)
            os.link(src, work / name)
            job = Job(job_id=f"alias-{name}")
            session = Session(source=src, adjust={"protect_lines": [1]})
            try:
                api_mod.Api()._run_import(job, session)
                raised = ""
            except BaseException as exc:  # noqa: BLE001
                raised = type(exc).__name__
        finally:
            if old_root is None:
                os.environ.pop("HUOBAN_WORK_ROOT", None)
            else:
                os.environ["HUOBAN_WORK_ROOT"] = old_root
        assert raised, f"{name} 是输入硬链接时没有失败（界面会显示导入成功）"
        assert src.read_bytes() == before, "原稿被 work 区的归属/调整 JSON 覆盖了"


def case_build_refuses_to_write_book_json_over_the_source():
    """S-02：打包回写的 work/book.json 是输入的硬链接 → 必须失败。

    与 R1-05 同类，属漏网的写盘点：导入那一步查了 book.json，打包回写
    这一步没查；本书名改过之后，原稿会被章节树 JSON 换掉。只加一句警告
    继续把书打出来不算合格——用户看到的是一次「成功」。
    """
    root = _tmp_root("s02")
    result = clean_text(SAMPLE, source="原书.txt")
    src = root / "原书.txt"
    src.write_text(SAMPLE, encoding="utf-8")
    before = src.read_bytes()
    outdir = root / "原书_gui"
    outdir.mkdir()
    work = root / "work"
    work.mkdir()
    os.link(src, work / "book.json")
    session = Session(source=src, result=result, outdir=outdir, work=work)
    job = Job(job_id="s02")
    try:
        Api()._run_build(job, session, {"title": "原书", "fonts": False})
        raised = ""
    except BaseException as exc:  # noqa: BLE001
        raised = type(exc).__name__
    assert raised, "打包回写 book.json 撞输入时没有失败（只加警告、构建仍成功）"
    assert src.read_bytes() == before, "原稿被回写的 book.json 覆盖了"
    assert not (outdir / "原书.epub").exists(), "失败前不该已经把成品写进产物目录"


def case_cancel_during_azw3_keeps_the_source():
    """R1-06：AZW3 转换期间取消、且勾了「删去原稿」→ 原稿必须还在。

    取消旗子在 AZW3 那一步之后没有任何检查点：AZW3 照样提交、原稿照样进
    回收站，而「取消」本该等于「这次没发生」。用户以为没事，书却没了。
    """
    import huoban.azw3 as azw3_mod
    from gui.api import Cancelled

    root = _tmp_root("r106")
    src = root / "原书.txt"
    src.write_text(SAMPLE, encoding="utf-8")
    session = _fake_session(root)
    session.source = src
    job = Job(job_id="r106")
    real_convert = azw3_mod.convert

    class _Got:
        def __init__(self, path: Path):
            self.path = path
            self.size_bytes = 1234
            self.seconds = 0.1

    def fake_convert(epub_path, out_path, **_kw):
        job.cancel_requested = True  # 用户在 AZW3 转换期间点了取消
        out = Path(out_path)
        out.write_bytes(b"fake azw3")
        return _Got(out)

    cancelled = False
    azw3_mod.convert = fake_convert
    try:
        try:
            Api()._run_build(
                job,
                session,
                {
                    "title": "原书",
                    "format": "azw3",
                    "delete_source": True,
                    "fonts": False,
                },
            )
        except Cancelled:
            cancelled = True
        except SystemExit:
            pass  # 明确报错也算合格，只要原稿没被动过
    finally:
        azw3_mod.convert = real_convert

    assert src.exists(), "AZW3 转换中取消后，原稿被送进回收站了"
    assert cancelled, "取消没有被认成取消（应抛 Cancelled，而不是走完成功）"


def case_reimport_failed_image_swap_does_not_claim_success():
    """R1-08：旧图撤走了、新图没换进来 → 不许静默报成功。

    换图是「先回收旧目录、再 rename 换入」：rename 失败时旧图已经没了、
    新图还在暂存里，代码建个空目录继续走 —— 报告说保留了图，磁盘上没有。
    """
    import zipfile

    root = _tmp_root("r108")
    src = root / "带图书.epub"
    png = (
        b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR"
        + (60).to_bytes(4, "big") + (80).to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"
    )
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>带图书</dc:title></metadata><manifest>"
            '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="p1" href="Images/pic.png" media-type="image/png"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/c1.xhtml",
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head>'
            '<body><h1>第一章</h1><p><img src="Images/pic.png"/></p></body></html>',
        )
        zf.writestr("OEBPS/Images/pic.png", png)

    real_rename = Path.rename

    def flaky_rename(self, target):
        if self.name == "images" and Path(target).name == "images":
            raise OSError(13, "模拟改不了名")
        return real_rename(self, target)

    old_root = os.environ.get("HUOBAN_WORK_ROOT")
    raised = None
    Path.rename = flaky_rename
    try:
        os.environ["HUOBAN_WORK_ROOT"] = str(root / "appwork")
        job = Job(job_id="r108")
        session = Session(source=src, adjust=None)
        try:
            Api()._run_import_epub(job, session)
        except BaseException as exc:  # noqa: BLE001
            raised = exc
    finally:
        Path.rename = real_rename
        if old_root is None:
            os.environ.pop("HUOBAN_WORK_ROOT", None)
        else:
            os.environ["HUOBAN_WORK_ROOT"] = old_root

    assert raised is not None, "换图失败却静默继续，界面会报成导入成功"


def case_cancel_import_keeps_the_previous_product():
    """R1-09：复用带旧成品的产物目录后取消导入 → 旧成品必须还在。

    导入阶段的「取消」回收的是**整个 outdir**；复用时里面躺着用户上一次
    的成书，一起进回收站就找不回来了。
    """
    root = _tmp_root("r109")
    src = root / "原书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    old_root = os.environ.get("HUOBAN_WORK_ROOT")
    outdir = None
    old_product = None
    try:
        os.environ["HUOBAN_WORK_ROOT"] = str(root / "appwork")
        # 这条测 `<书名>_gui` 的复用与取消；只留成书时根本没有这个目录，
        # 显式关掉它再跑。
        with _prefs_for(single_file=False, outdir=""):
            # 第一趟：正常导入，建立归属（claim 记下这个产物目录）
            first = Session(source=src, adjust=None)
            Api()._run_import(Job(job_id="first"), first)
            outdir = Path(first.outdir)
            # 用户上一次的成品已经在里面
            old_product = outdir / "上一本.epub"
            old_product.write_bytes(b"PD old")
            # 第二趟：让它**真的复用**同一个产物目录（同源复用的自动判断另有
            # R1-10 那条大小写 bug 挡着，这里先把它打桩绕开，只测取消回收）。
            import gui.api as api_mod
            from gui import workdir as wd

            job = Job(job_id="second")
            real_claim = wd.write_claim
            real_pick = api_mod._import_outdir

            def claiming_then_cancel(src_path, outdir_path):
                got = real_claim(src_path, outdir_path)
                job.cancel_requested = True
                return got

            wd.write_claim = claiming_then_cancel
            api_mod._import_outdir = lambda _src, _title: outdir
            try:
                Api()._run_import(job, Session(source=src, adjust=None))
            except BaseException:  # noqa: BLE001
                pass
            finally:
                wd.write_claim = real_claim
                api_mod._import_outdir = real_pick
    finally:
        if old_root is None:
            os.environ.pop("HUOBAN_WORK_ROOT", None)
        else:
            os.environ["HUOBAN_WORK_ROOT"] = old_root

    assert outdir is not None and old_product is not None, "第一趟导入没跑通"
    assert old_product.exists(), "取消导入后，复用目录里上一次的成品被一起回收了"


def case_discard_only_recycles_this_tasks_product():
    """R1-09/S-03：结果页「不要了」只收本任务的成品，目录里用户自己的东西不动。

    原来回收的是**整个 outdir**：复用一个目录时，里面上一次的成书、甚至用户
    自己放进去的文件，会跟着一起进回收站。
    """
    root = _tmp_root("discard")
    outdir = root / "书_gui"
    outdir.mkdir()
    product = outdir / "书.epub"
    product.write_bytes(b"PD new")
    mine = outdir / "我自己放的.txt"
    mine.write_bytes("别动我".encode())

    api = Api()
    job = Job(job_id="d1")
    job.payload = {"outdir": str(outdir), "product": str(product), "epub": str(product)}
    api._jobs["d1"] = job

    r = api.discard("d1")
    assert r.get("ok") is True, r
    assert not product.exists(), "本任务的成品没收进回收站"
    assert mine.exists(), "用户自己放的文件被一起回收了"
    assert outdir.exists(), "整个复用目录被回收了"


def case_build_refuses_cover_png_that_aliases_the_source():
    """R1-05：work 的 cover.png 被做成原稿的硬链接 → 不许写。

    封面是每次打包都重画的中间态，写盘前不查；`cover.png` 做成原稿的硬链接，
    原书就被一张 PNG 换掉了，而界面报打包成功。
    """
    root = _tmp_root("cover-alias")
    src = root / "原书.txt"
    src.write_text(SAMPLE, encoding="utf-8")
    before = src.read_bytes()
    work = root / "work"
    work.mkdir()
    os.link(src, work / "cover.png")
    session = Session(
        source=src,
        result=clean_text(SAMPLE, source="原书.txt"),
        outdir=root,
        work=work,
    )
    meta = {"title": "原书", "author": "", "cover_mode": "auto"}
    got = Api()._cover_for_build(session, meta)
    assert src.read_bytes() == before, "原稿被封面 PNG 覆盖了"
    assert got is None, f"撞车的目标不该写回：{got}"
    # 自证：同样的调用在一个干净的 work 目录里能出封面 —— 上面的 None 是拒绝，
    # 不是封面功能坏了（否则这条用例会假过）。
    work2 = root / "work2"
    work2.mkdir()
    session2 = Session(
        source=src,
        result=clean_text(SAMPLE, source="原书.txt"),
        outdir=root,
        work=work2,
    )
    assert Api()._cover_for_build(session2, meta) is not None, "封面功能本身坏了"


def _epub_source_with_same_product_name(root: Path) -> Path:
    """造一本 `书.epub` 的输入：成品名与源文件同名（撞原稿场景）。"""
    src = root / "书.epub"
    _book_epub_with_back(src)
    return src


def case_source_overwrite_with_delete_source_skips_the_dialog():
    """撞原稿 + 偏好勾了「删去原稿」= 已授权：不弹窗，直接付梓。

    `docs/notes/reject-write-dialog.md` 的口径：弹窗条件是「删去原稿」**没勾**。
    旧实现只要 conflict 非空就返回 needs_confirm，把这条盖掉了。
    """
    root = _tmp_root("src-overwrite-ok")
    src = _epub_source_with_same_product_name(root)
    original = src.read_bytes()

    with _prefs_for(single_file=True, outdir="", delete_source=True):
        api = Api()
        jid = api.import_file(str(src))["job_id"]
        assert _poll_job(api, jid).get("error") == "", "导入就失败了，用例没法复现"
        res = api.build_epub(jid, {"title": "书", "format": "epub", "fonts": False})
        assert "needs_confirm" not in res, f"已授权删原稿，却还弹窗：{res}"
        assert res.get("job_id"), res
        done = _poll_job(api, res["job_id"])

    assert not done.get("error"), done.get("error")
    assert src.read_bytes().startswith(b"PK"), "成品没有落在原稿路径上"
    assert src.read_bytes() != original, "原稿没被换掉"
    assert not [p.name for p in root.iterdir() if ".part" in p.name], "留下了临时件"
    assert (done.get("payload") or {}).get("source_deleted") is True, done.get("payload")


def case_source_overwrite_failure_keeps_the_original():
    """同上但写盘失败：原稿必须还在，成品不存在（安全顺序与弹窗无关）。"""
    import huoban.epub as epub_mod

    root = _tmp_root("src-overwrite-fail")
    src = _epub_source_with_same_product_name(root)
    original = src.read_bytes()
    real = epub_mod.write_epub

    def boom(*args, **kwargs):
        raise OSError("模拟写盘失败")

    with _prefs_for(single_file=True, outdir="", delete_source=True):
        api = Api()
        jid = api.import_file(str(src))["job_id"]
        assert _poll_job(api, jid).get("error") == ""
        epub_mod.write_epub = boom
        try:
            res = api.build_epub(jid, {"title": "书", "format": "epub", "fonts": False})
            assert res.get("job_id"), f"已授权删原稿，却先去弹窗了：{res}"
            done = _poll_job(api, res["job_id"])
        finally:
            epub_mod.write_epub = real

    assert done.get("error"), "写盘失败没有报成失败"
    assert src.read_bytes() == original, "失败时原稿被动了"
    assert not [p.name for p in root.iterdir() if ".part" in p.name], "留下了临时件"


def case_source_overwrite_without_delete_source_still_asks():
    """偏好没勾「删去原稿」→ 撞原稿仍然要问（kind=source）。"""
    root = _tmp_root("src-overwrite-ask")
    src = _epub_source_with_same_product_name(root)
    original = src.read_bytes()

    with _prefs_for(single_file=True, outdir="", delete_source=False):
        api = Api()
        jid = api.import_file(str(src))["job_id"]
        assert _poll_job(api, jid).get("error") == ""
        res = api.build_epub(jid, {"title": "书", "format": "epub", "fonts": False})

    assert res.get("needs_confirm") is True, res
    assert (res.get("conflict") or {}).get("kind") == "source", res
    assert src.read_bytes() == original, "问之前动了原稿"


def case_product_overwrite_still_asks_even_with_delete_source():
    """撞旧产物（kind=product）：偏好勾没勾「删去原稿」都仍要弹窗。"""
    root = _tmp_root("product-overwrite-ask")
    src = root / "书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    with _prefs_for(single_file=True, outdir="", delete_source=True):
        api = Api()
        jid = api.import_file(str(src))["job_id"]
        assert _poll_job(api, jid).get("error") == ""
        (root / "书.epub").write_bytes(b"OLD PRODUCT")
        res = api.build_epub(jid, {"title": "书", "format": "epub", "fonts": False})

    assert res.get("needs_confirm") is True, res
    assert (res.get("conflict") or {}).get("kind") == "product", res
    assert (root / "书.epub").read_bytes() == b"OLD PRODUCT", "问之前动了旧产物"


def case_delete_source_missing_file_is_not_reported_as_deleted():
    """A25：原稿在付梓前就已经不在原处时，不许报 source_deleted=true。"""
    root = _tmp_root("delete-missing")
    src = root / "书.txt"
    src.write_text(SAMPLE, encoding="utf-8")

    with _prefs_for(single_file=True, outdir="", delete_source=True):
        api = Api()
        jid = api.import_file(str(src))["job_id"]
        assert _poll_job(api, jid).get("error") == "", "导入失败，用例没法复现"
        # 模拟「本程序之外」先把原稿挪走（不删，只是原位不再有它）
        src.rename(root / "被外部挪走.txt")
        res = api.build_epub(jid, {"title": "书", "format": "epub", "fonts": False})
        assert res.get("job_id"), res
        done = _poll_job(api, res["job_id"])

    payload = done.get("payload") or {}
    assert not done.get("error"), done.get("error")
    assert payload.get("source_deleted") is False, (
        f"原稿本来就不在了，却报了已删除：{payload.get('source_deleted')}"
    )
    texts = " ".join(str(a.get("text") or "") for a in payload.get("alerts") or [])
    assert "不在" in texts or "没有" in texts, f"没有说清原稿本来就不在：{texts}"


def case_commit_failure_leaves_no_unexplained_new_file():
    """A26：旧文件已回收、改名失败时，目录里不许留看不懂的 `.new`。"""
    root = _tmp_root("commit-fail")
    target = root / "书.epub"
    target.write_bytes(b"OLD")
    part = root / ".书.part-test.epub"
    part.write_bytes(b"NEW")
    real = gapi.os.replace

    def boom(src, dst):
        if str(dst) == str(target):
            raise OSError("模拟改名失败")
        return real(src, dst)

    gapi.os.replace = boom
    try:
        try:
            gapi._commit_part(part, target)
        except OSError as exc:
            message = str(exc)
        else:
            raise AssertionError("改名失败没有抛错")
    finally:
        gapi.os.replace = real

    leftovers = sorted(p.name for p in root.iterdir())
    assert "书.epub.new" not in leftovers, f"留下了看不懂的 .new：{leftovers}"
    assert "回收站" in message, message


def case_discard_reports_failure_without_recycle_bin():
    """B11：没有回收能力时 discard 不许报 ok，文件也不许真删。"""
    root = _tmp_root("no-recycle")
    product = root / "书.epub"
    product.write_bytes(b"PK")
    api = Api()
    job = Job("j", stage="build")
    job.payload = {"product": str(product), "outdir": str(root)}
    api._jobs["j"] = job
    api._sessions["j"] = Session(source=root / "src.txt", outdir=root, work=root / "work")
    original = getattr(gapi, "_recycle_capable", None)
    gapi._recycle_capable = lambda: False
    try:
        res = api.discard("j")
    finally:
        if original is None:
            del gapi._recycle_capable
        else:
            gapi._recycle_capable = original
    assert res.get("ok") is False, f"没有回收站却报成功：{res}"
    assert "回收站" in str(res.get("error") or ""), res
    assert product.is_file(), "没有回收能力时不许真删"


def case_cancel_reports_failure_without_recycle_bin():
    """B11：没有回收能力时 cancel 不许只立旗就报 ok。"""
    api = Api()
    job = Job("j", stage="build")
    api._jobs["j"] = job
    original = getattr(gapi, "_recycle_capable", None)
    gapi._recycle_capable = lambda: False
    try:
        res = api.cancel("j")
    finally:
        if original is None:
            del gapi._recycle_capable
        else:
            gapi._recycle_capable = original
    assert res.get("ok") is False, f"没有回收站却报取消成功：{res}"
    assert "回收站" in str(res.get("error") or ""), res


def case_cover_normalization_refuses_input_alias() -> None:
    """A02：自定义封面归一化目标撞原书硬链接时必须拒绝。"""
    from PIL import Image
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "cover.png"
        Image.new("RGB", (8, 8), (200, 30, 30)).save(src, "PNG")
        original = root / "原书.txt"
        original.write_text("原书字节，绝不能动。", encoding="utf-8")
        target = root / "cover_custom.jpg"
        os.link(original, target)
        before = original.read_bytes()
        try:
            gapi._normalize_cover_image(src, target, protect=(original,))
        except (WriteConflict, OSError):
            pass
        else:
            raise AssertionError("封面硬链接别名没有被拒绝")
        assert original.read_bytes() == before


def case_publish_intermediates_refuses_nested_alias_before_copy() -> None:
    """A03：嵌套 images/victim.bin 撞原书时，整次发布失败且原书不变。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        work, out = root / "work", root / "out"
        (work / "images").mkdir(parents=True)
        (out / "images").mkdir(parents=True)
        original = root / "原书.txt"
        original.write_text("原书字节，绝不能动。", encoding="utf-8")
        os.link(original, out / "images" / "victim.bin")
        (work / "images" / "victim.bin").write_bytes(b"REPLACEMENT-FROM-WORK")
        (work / "report.json").write_text("{}", encoding="utf-8")
        before = original.read_bytes()
        problem = gapi._publish_intermediates(work, out, original)
        assert problem, "嵌套硬链接没有被拒绝"
        assert original.read_bytes() == before, "原书被中间态覆盖"


def _build_session(root: Path, title: str) -> Session:
    src = root / f"{title}.txt"
    src.write_text(f"第一章 {title}\n\n正文一段。\n", encoding="utf-8")
    result = clean_text(src.read_text(encoding="utf-8"), source=str(src))
    work = root / f"work-{title}"
    work.mkdir()
    out = root / f"out-{title}"
    out.mkdir()
    return Session(source=src, result=result, outdir=out, work=work, state="idle")


def case_gui_rechecks_target_after_precheck_race() -> None:
    """A06：预检后目标被换成原书硬链接，提交点仍必须拒绝。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        api = Api()
        session = _build_session(root, "审计样本")
        target = session.outdir / "审计样本.epub"
        before = session.source.read_bytes()
        original = api._cover_for_build
        def hook(_sess, _meta):
            os.link(session.source, target)
        api._cover_for_build = hook
        job = Job("probe", stage="build")
        try:
            try:
                api._run_build(job, session, {"title": "审计样本", "fonts": False})
            except (WriteConflict, OSError, SystemExit):
                pass
            else:
                assert job.payload and job.payload.get("needs_confirm") is True, job.payload
        finally:
            api._cover_for_build = original
        assert session.source.read_bytes() == before, "原书被 GUI 构建覆盖"


def case_gui_commit_failure_leaves_no_partial_formal_file() -> None:
    """A06：正式件提交失败时不能留下半截 EPUB。"""
    from huoban import writes
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        api = Api()
        session = _build_session(root, "第二本")
        target = session.outdir / "第二本.epub"
        original = writes.os.replace
        def fail(*_args, **_kwargs):
            raise OSError("audit commit failure")
        writes.os.replace = fail
        try:
            try:
                api._run_build(Job("probe", stage="build"), session,
                               {"title": "第二本", "fonts": False})
            except (OSError, SystemExit):
                pass
            else:
                raise AssertionError("提交失败没有抛错")
        finally:
            writes.os.replace = original
        assert not target.exists(), "失败后留下了半截正式 EPUB"


def case_same_session_rejects_second_worker() -> None:
    """A14：apply_adjust/force_import 在首个 worker 结束前必须拒绝第二次。"""
    for method in ("apply_adjust", "force_import"):
        api = Api()
        session = Session(source=Path("fake.txt"), result=clean_text("第一章\n正文"), state="idle")
        api._sessions["s"] = session
        started, second, release = threading.Event(), threading.Event(), threading.Event()
        count = 0
        lock = threading.Lock()
        def fake_import(_job, _session, *, lock=lock, started=started,
                        second=second, release=release):
            # B023：这几个事件/锁每轮循环都会重新创建，用默认参数把**当前这一轮**
            # 的对象绑进闭包。下面本来就等第一个 worker 结束才进下一轮，绑不绑
            # 行为一样；绑上是让"闭包晚绑定"这类事故没有落脚点。
            nonlocal count
            with lock:
                count += 1
                if count == 1:
                    started.set()
                else:
                    second.set()
            release.wait(10)
        api._run_import = fake_import
        first = getattr(api, method)("s", {}) if method == "apply_adjust" else api.force_import("s")
        assert started.wait(5), (method, first)
        again = getattr(api, method)("s", {}) if method == "apply_adjust" else api.force_import("s")
        assert not second.wait(2), (method, first, again)
        assert again.get("error"), (method, again)
        release.set()
        deadline = time.time() + 5
        while time.time() < deadline and not api.job_poll(first["job_id"]).get("done"):
            time.sleep(0.01)


def case_js_bridge_rejects_unapproved_paths() -> None:
    """A16：渲染器桥不能任意读 TXT、开文件或写 AZW3。"""
    from gui.api import JsApi
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        api = Api()
        bridge = JsApi(api)
        secret = root / "secret.txt"
        secret.write_text("第一章\n秘密正文", encoding="utf-8")
        assert bridge.import_excerpt(str(secret)).get("error")
        opened = []
        api.open_file = lambda path: opened.append(path) or {"ok": True}
        assert bridge.open_file(str(secret)).get("error")
        assert not opened, opened
        assert bridge.export_kf8(str(root / "any.epub"), str(root / "any.azw3")).get("error")


def case_js_bridge_does_not_open_arbitrary_output_sibling() -> None:
    """A16：产物目录可能是源书目录，不能因此放开同目录任意文件。"""
    from gui.api import JsApi
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        api = Api()
        bridge = JsApi(api)
        secret = root / "secret.txt"
        secret.write_text("秘密正文", encoding="utf-8")
        api._sessions["s"] = Session(source=root / "source.txt", outdir=root, work=root / "work", state="idle")
        opened = []
        api.open_file = lambda path: opened.append(path) or {"ok": True}
        assert bridge.open_file(str(secret)).get("error")
        assert not opened, opened


def case_js_bridge_allows_native_selected_input_and_session_product() -> None:
    """A16：原生选文件/拖放授权的输入与本会话成品仍可正常调用。"""
    from gui.api import JsApi
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        api = Api()
        bridge = JsApi(api)
        src = root / "selected.txt"
        src.write_text("第一章 开始\n\n正文一段。\n正文二段。\n", encoding="utf-8")
        api._authorize_input(src)
        assert not bridge.import_excerpt(str(src)).get("error")
        out = root / "out"
        out.mkdir()
        product = out / "selected.epub"
        product.write_bytes(b"PK")
        api._sessions["s"] = Session(source=src, outdir=out, work=root / "work", state="idle")
        api._authorize_product(product, out)
        opened = []
        api.open_file = lambda path: opened.append(str(path)) or {"ok": True}
        assert bridge.open_file(str(product)) == {"ok": True}
        assert opened == [str(product)], opened


# ---------- 审查确认的桌面 GUI 回归（0.7.2 修复批） ----------


def _wait_job(api: Api, job_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        poll = api.job_poll(job_id)
        if poll.get("done"):
            return poll
        time.sleep(0.02)
    raise AssertionError(f"任务 {job_id} 超时未完成")


def case_export_kf8_never_overwrites_source_or_user_files():
    """导出 AZW3 只认 .azw3，绝不覆盖原稿（含硬链接别名）或用户已有非本程序产物。"""
    from gui.api import JsApi
    from huoban.epub import write_epub

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        outdir = root / "out"
        outdir.mkdir()
        orig = root / "原稿.txt"
        orig_bytes = SAMPLE.encode("utf-8")
        orig.write_bytes(orig_bytes)
        other_orig = root / "另一本原稿.txt"
        other_bytes = "别书正文，不许动".encode("utf-8")
        other_orig.write_bytes(other_bytes)

        book = clean_text(SAMPLE, source=str(orig)).book
        epub = outdir / "书.epub"
        write_epub(book, epub)

        api = Api()
        api._authorize_product(epub, outdir)
        api._authorize_input(orig)
        api._authorize_input(other_orig)
        api._sessions["s-kf8"] = Session(
            source=orig, result=clean_text(SAMPLE, source=str(orig)),
            outdir=outdir, work=root / "work", state="idle",
        )
        bridge = JsApi(api)

        bad_ext = bridge.export_kf8(str(epub), str(outdir / "伪装.epub"))
        assert bad_ext.get("error"), f"非 .azw3 后缀没被拒：{bad_ext}"
        direct_bad = api.export_kf8(str(epub), str(outdir / "直接调用.txt"))
        assert direct_bad.get("error"), f"Api 层没拦非 .azw3：{direct_bad}"

        alias = outdir / "alias.azw3"
        os.link(orig, alias)
        r_alias = bridge.export_kf8(str(epub), str(alias))
        assert r_alias.get("error"), f"指向原稿的 .azw3 硬链接没被拒：{r_alias}"
        assert orig.read_bytes() == orig_bytes, "原稿被 export_kf8 覆盖了！"

        alias2 = outdir / "alias2.azw3"
        os.link(other_orig, alias2)
        r_alias2 = api.export_kf8(str(epub), str(alias2))
        assert r_alias2.get("error"), f"已授权输入的硬链接没被底层拒：{r_alias2}"
        assert other_orig.read_bytes() == other_bytes

        user_file = outdir / "用户原有.azw3"
        user_file.write_bytes(b"USER-OWN-AZW3")
        r_exist = bridge.export_kf8(str(epub), str(user_file))
        assert r_exist.get("error"), f"覆盖了非本程序产出的已存在 .azw3：{r_exist}"
        assert user_file.read_bytes() == b"USER-OWN-AZW3"

        good = outdir / "书.AZW3"
        r_ok = bridge.export_kf8(str(epub), str(good))
        assert r_ok.get("ok") is True and good.is_file(), f"正常导出被误伤：{r_ok}"
        r_again = bridge.export_kf8(str(epub), str(good))
        assert r_again.get("ok") is True, f"本程序产出的同名 .azw3 重复导出被误伤：{r_again}"


def case_review_payload_picked_covers_all_checked_rows():
    """复核 payload 每组新增全量 picked：del 给 kept 行号，merge 给 brk cut，非勾选组给空。"""
    from types import SimpleNamespace

    from huoban.model import Book

    report = {
        "dropped_lines": [
            {"line": i, "text": "广告 %d" % i, "kind": "ad"} for i in range(1, 106)
        ],
    }
    merges = [
        {"lines": [i * 10, i * 10 + 1], "result": "合并 %d" % i, "pieces": []}
        for i in range(1, 61)
    ]
    result = SimpleNamespace(report=report, book=Book(title="测试书"), merges=merges, text="")
    session = SimpleNamespace(
        result=result,
        adjust={"protect_lines": [3, 41, 88, 105], "merge_breaks": [21, 551, 777]},
        extra={}, source=Path("不存在的原稿_xyz.txt"),
    )
    payload = _review_payload(session)
    by_key = {g["key"]: g for g in payload["groups"]}
    del_g = by_key["del"]
    assert len(del_g["rows"]) == REVIEW_PAGE
    assert len(del_g["keys"]) == 105, len(del_g["keys"])
    assert sorted(del_g["picked"]) == [3, 41, 88, 105], del_g["picked"]
    assert len(del_g["picked"]) == 4

    merge_g = by_key["merge"]
    assert merge_g["keys"][:2] == [11, 21]
    assert sorted(merge_g["picked"]) == [21, 551, 777], merge_g["picked"]
    assert len(merge_g["picked"]) == 3, "合成断开行的 cut 也要进 picked"

    for key, g in by_key.items():
        if not g["act"]:
            assert g["picked"] == [], (key, g["picked"])


def _rv_page_groups_payload() -> dict:
    rows = [
        {"ln": i, "tx": "广告 %d" % i, "tag": "广告", "kept": True}
        for i in range(1, 41)
    ]
    return {
        "name": "分页书",
        "groups": [{
            "key": "del", "name": "删除", "unit": "行", "act": True,
            "hint": "", "num": 100, "rows": rows, "keys": list(range(1, 101)),
            "picked": list(range(1, 101)), "note": "", "more": True,
        }],
        "page": REVIEW_PAGE,
    }


def case_ui_review_submit_keeps_unloaded_picks():
    """只取消第 1 页 1 个勾、翻过页后提交，protect_lines 必须含其余全部 99 行。"""
    all_rows = [
        {"ln": i, "tx": "广告 %d" % i, "tag": "广告", "kept": True}
        for i in range(1, 101)
    ]
    got = _rendered_dom(
        (
            "window.__allRows = " + json.dumps(all_rows, ensure_ascii=False) + ";"
            "window.__render({name: '分页书', file: '分页书.txt', meta: {}});"
            "window.__setCurrentJob('rv-job-1');"
            "window.pywebview.api.review_more = function (job, key, offset, count) {"
            "  var chunk = window.__allRows.slice(offset, offset + count);"
            "  return Promise.resolve({rows: chunk, total: 100, more: offset + chunk.length < 100});"
            "};"
            "window.__sentAdjust = null;"
            "window.pywebview.api.apply_adjust = function (job, adjust) {"
            "  window.__sentAdjust = adjust;"
            "  return new Promise(function () {});"
            "};"
            "window.__renderReview(" + json.dumps(_rv_page_groups_payload(), ensure_ascii=False) + ");"
        ),
        """
        return (async function () {
          var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
          document.querySelector("#b-list input[type=checkbox]").click();
          var w = document.querySelector("#view-review .b-listwrap");
          for (var i = 0; i < 100 && window.__getRv().groups[0].rows.length < 100; i++) {
            w.scrollTop = w.scrollHeight + 1000;
            w.dispatchEvent(new Event("scroll"));
            await sleep(30);
          }
          var loaded = window.__getRv().groups[0].rows.length;
          document.getElementById("btn-accept").click();
          for (var j = 0; j < 100 && !window.__sentAdjust; j++) { await sleep(20); }
          return {
            loaded: loaded,
            adjust: window.__sentAdjust || null,
            view: document.body.getAttribute("data-view")
          };
        })();
        """,
        needs_fonts=False,
    )
    assert got["loaded"] == 100, f"分页没有真的加载到 100 行：{got}"
    assert got["adjust"] is not None, f"校定没有提交 apply_adjust：{got}"
    protect = got["adjust"].get("protect_lines") or []
    assert set(protect) == set(range(2, 101)) and len(protect) == 99, (
        f"跨页勾选丢失或全不选状态被污染：count={len(protect)} "
        f"missing={sorted(set(range(1, 101)) - set(protect))[:10]}"
    )


def case_ui_review_none_survives_more_and_marks_dirty():
    """点「全不选」后加载下一页不能重新勾上；与 base 有差异应触发 apply_adjust 重洗。"""
    got = _rendered_dom(
        (
            "window.__allRows = " + json.dumps([
                {"ln": i, "tx": "广告 %d" % i, "tag": "广告", "kept": True}
                for i in range(1, 101)
            ], ensure_ascii=False) + ";"
            "window.__render({name: '分页书', file: '分页书.txt', meta: {}});"
            "window.__setCurrentJob('rv-job-2');"
            "window.pywebview.api.review_more = function (job, key, offset, count) {"
            "  var chunk = window.__allRows.slice(offset, offset + count);"
            "  return Promise.resolve({rows: chunk, total: 100, more: offset + chunk.length < 100});"
            "};"
            "window.__sentAdjust = null;"
            "window.pywebview.api.apply_adjust = function (job, adjust) {"
            "  window.__sentAdjust = adjust;"
            "  return new Promise(function () {});"
            "};"
            "window.__renderReview(" + json.dumps(_rv_page_groups_payload(), ensure_ascii=False) + ");"
        ),
        """
        return (async function () {
          var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
          var noneBtn = Array.prototype.slice.call(document.querySelectorAll("#b-bar .sk-act"))
            .filter(function (b) { return b.textContent === "全不选"; })[0];
          noneBtn.click();
          var checkedNow = document.querySelectorAll("#b-list input[type=checkbox]:checked").length;
          var w = document.querySelector("#view-review .b-listwrap");
          for (var i = 0; i < 100 && window.__getRv().groups[0].rows.length < 80; i++) {
            w.scrollTop = w.scrollHeight + 1000;
            w.dispatchEvent(new Event("scroll"));
            await sleep(30);
          }
          await sleep(50);
          var loaded = window.__getRv().groups[0].rows.length;
          var checkedAfterMore = document.querySelectorAll("#b-list input[type=checkbox]:checked").length;
          var pickedKeys = Object.keys(window.__getRv().picked).length;
          document.getElementById("btn-accept").click();
          for (var j = 0; j < 100 && window.__sentAdjust === null; j++) { await sleep(20); }
          return {
            checkedNow: checkedNow, loaded: loaded,
            checkedAfterMore: checkedAfterMore, pickedKeys: pickedKeys,
            sent: window.__sentAdjust, view: document.body.getAttribute("data-view")
          };
        })();
        """,
        needs_fonts=False,
    )
    assert got["checkedNow"] == 0, f"全不选没生效：{got}"
    assert got["loaded"] >= 80, f"翻页没触发 review_more：{got}"
    assert got["checkedAfterMore"] == 0 and got["pickedKeys"] == 0, (
        f"rvMore 把服务端 kept 重新种回勾选了：{got}"
    )
    assert got["sent"] is not None and got["sent"] == {}, (
        f"全不选后 dirty 检测没识别出改动、未提交空 adjust：{got}"
    )


def case_apply_adjust_failure_keeps_session_state_and_old_files():
    """重洗失败/重入时 session.adjust 与 session.result 保持旧一致状态，旧中间文件不动。"""
    import gui.api as api_mod

    root = _tmp_root("adjfail")
    src_file = root / "原稿.txt"
    src_file.write_text(SAMPLE, encoding="utf-8")
    api = Api()
    with _prefs_for(single_file=True, outdir=""):
        jid = api.import_file(str(src_file))["job_id"]
        first = _wait_job(api, jid)
        assert first.get("done") and not first.get("error"), first

        init_res = api.apply_adjust(jid, {"protect_lines": [8]})
        jid_base = init_res["job_id"]
        _wait_job(api, jid_base)
        session = api._sessions[jid]
        old_adjust_ref = session.adjust
        old_result = session.result
        assert old_adjust_ref == {"protect_lines": [8]}, old_adjust_ref

        work = session.work
        names = ("book.json", "report.json", "adjust.json")
        before_bytes = {name: (work / name).read_bytes() for name in names}

        new_adjust = {"protect_lines": [8, 9]}
        observed = {}
        real_clean_file = api_mod.clean_file

        def failing_clean(path, *, adjust=None, on_step=None):
            observed["worker_adjust"] = adjust
            observed["session_adjust_same"] = session.adjust is old_adjust_ref
            observed["result_same"] = session.result is old_result
            reenter = api.apply_adjust(jid, {"protect_lines": [8, 10]})
            observed["reenter_error"] = reenter.get("error")
            raise RuntimeError("boom-in-rerun")

        api_mod.clean_file = failing_clean
        try:
            res = api.apply_adjust(jid, new_adjust)
            assert res.get("job_id"), f"正常重洗没起 job：{res}"
            poll = _wait_job(api, res["job_id"])
        finally:
            api_mod.clean_file = real_clean_file

        assert poll.get("error") and api._jobs[res["job_id"]].error_detail, poll
        assert session.adjust is old_adjust_ref, f"失败后 adjust 被改了：{session.adjust}"
        assert session.result is old_result, "失败后 result 被改了"
        assert observed.get("worker_adjust") == new_adjust, (
            f"worker 没用本次待生效 adjust 清洗：{observed}"
        )
        assert observed.get("session_adjust_same") is True and observed.get("result_same") is True
        assert observed.get("reenter_error"), f"并发重入没被拒：{observed}"
        for name in names:
            assert (work / name).is_file(), f"失败后旧中间文件没了：{name}"
            assert (work / name).read_bytes() == before_bytes[name], f"旧 {name} 内容变了"


def case_apply_adjust_cancel_keeps_session_state_and_old_files():
    """重洗写盘后才发现取消：不回收旧中间文件，不提交新 adjust/result。"""
    import gui.api as api_mod

    root = _tmp_root("adjcancel")
    src_file = root / "原稿.txt"
    src_file.write_text(SAMPLE, encoding="utf-8")
    api = Api()
    with _prefs_for(single_file=True, outdir=""):
        jid = api.import_file(str(src_file))["job_id"]
        first = _wait_job(api, jid)
        assert first.get("done") and not first.get("error"), first

        init_res = api.apply_adjust(jid, {"protect_lines": [8]})
        _wait_job(api, init_res["job_id"])
        session = api._sessions[jid]
        old_adjust_ref = session.adjust
        old_result = session.result
        work = session.work
        names = ("book.json", "report.json", "adjust.json")
        before_bytes = {name: (work / name).read_bytes() for name in names}

        real_clean_file = api_mod.clean_file

        def cancel_during_later_write(path, *, adjust=None, on_step=None):
            out = real_clean_file(path, adjust=adjust, on_step=on_step)
            with api._lock:
                active = api._jobs.get(session.active_job)
            if active is not None:
                active.cancel_requested = True
            return out

        api_mod.clean_file = cancel_during_later_write
        try:
            res = api.apply_adjust(jid, {"protect_lines": [9]})
            jid_cancel = res.get("job_id")
            assert jid_cancel, res
            _wait_job(api, jid_cancel)
        finally:
            api_mod.clean_file = real_clean_file

        job = api._jobs[jid_cancel]
        assert job.cancelled is True and job.error == "", (job.cancelled, job.error)
        assert session.adjust is old_adjust_ref, f"取消后 adjust 变了：{session.adjust}"
        assert session.result is old_result, "取消后 result 变了"
        for name in names:
            assert (work / name).is_file(), f"取消回收了运行前就存在的中间文件：{name}"
            assert (work / name).read_bytes() == before_bytes[name], f"取消后旧 {name} 内容被换"


def case_apply_adjust_parse_bound_uses_source_total_lines():
    """_parse_adjust 的行号上界必须取原文总行数，不能取清洗后文本行数。"""
    from types import SimpleNamespace

    import huoban.clean as clean_mod

    api = Api()
    session = Session(
        source=Path("不存在-bound.txt"),
        result=SimpleNamespace(text="只有两行\n第二行", report={"lines": {"total": 57}}),
    )
    session.state = "idle"
    api._sessions["bound-job"] = session
    seen = []
    real_parse = clean_mod._parse_adjust

    def spy_parse(payload, total_lines):
        seen.append(total_lines)
        return real_parse(payload, total_lines)

    clean_mod._parse_adjust = spy_parse
    try:
        api.apply_adjust("bound-job", {"protect_lines": [50]})
        deadline = time.time() + 10
        while time.time() < deadline and session.state != "idle":
            time.sleep(0.02)
    finally:
        clean_mod._parse_adjust = real_parse
    assert seen and seen[0] == 57, f"_parse_adjust 拿到的行数上界不对：{seen}"


def case_discard_rejects_running_session():
    """building/importing 会话禁止 discard：不摘会话、不清 result、不回收文件。"""
    root = _tmp_root("discard-busy")
    api = Api()
    for state in ("importing", "building"):
        prod = root / f"{state}.epub"
        prod.write_bytes(b"KEEP-PRODUCT")
        result_obj = object()
        session = Session(
            source=root / "src.txt", result=result_obj, outdir=root,
            work=root / "work", state=state, active_job=f"w-{state}",
        )
        session.aliases.add(f"alias-{state}")
        job = Job(job_id=f"busy-{state}", done=False, payload={"product": str(prod), "outdir": str(root)})
        api._jobs[job.job_id] = job
        api._sessions[job.job_id] = session
        api._sessions[f"alias-{state}"] = session

        res = api.discard(job.job_id)
        assert res.get("ok") is False and res.get("error"), f"{state} 状态 discard 没拒：{res}"
        assert session.result is result_obj, f"{state} 状态 result 被清空"
        assert session.state == state and session.active_job == f"w-{state}"
        assert api._sessions.get(job.job_id) is session
        assert api._sessions.get(f"alias-{state}") is session
        assert api._jobs.get(job.job_id) is job
        assert prod.is_file(), f"{state} 状态产物被回收"

        session.state = "idle"
        session.active_job = ""
        job.done = True
        job.payload = {}
        done_res = api.discard(job.job_id)
        assert done_res.get("ok") is True, f"完成后正常 discard 被误伤：{done_res}"
        assert job.job_id not in api._sessions and session.result is None


def case_spawn_exception_records_detail_without_printing_traceback():
    """worker 异常只落 error/error_detail，不往 stderr 打栈，stderr 为 None 也不炸。"""
    import io

    api = Api()

    def boom():
        raise RuntimeError("worker-boom-detail")

    buf = io.StringIO()
    job1 = api._new_job()
    with contextlib.redirect_stderr(buf):
        api._spawn(job1, boom)
        job1.thread.join(timeout=10)
    assert job1.done is True and "RuntimeError: worker-boom-detail" in job1.error_detail, job1
    assert job1.error, "异常必须给用户一句人话"
    assert buf.getvalue() == "", f"worker 往 stderr 打印了内容：{buf.getvalue()[:300]}"

    job2 = api._new_job()
    saved_stderr = sys.stderr
    try:
        sys.stderr = None
        api._spawn(job2, boom)
        job2.thread.join(timeout=10)
    finally:
        sys.stderr = saved_stderr
    assert job2.done is True and "RuntimeError: worker-boom-detail" in job2.error_detail


def case_authorized_inputs_evicts_oldest_in_order():
    """授权输入超 32 条按序淘汰最早加入的，最新加入的保留且去重。"""
    api = Api()
    base = _tmp_root("fifo-inputs")
    paths = [base / f"p{i:02d}.txt" for i in range(33)]
    for p in paths[:32]:
        api._authorize_input(p)
    assert api._input_authorized(paths[0]) and api._input_authorized(paths[31])
    api._authorize_input(paths[32])
    assert not api._input_authorized(paths[0]), "最早加入的输入没有被淘汰"
    assert api._input_authorized(paths[32]), "最新加入的输入被误踢"
    for p in paths[1:]:
        assert api._input_authorized(p), f"顺序错乱误踢了非最旧项：{p}"

    api._authorize_input(paths[20])
    api._authorize_input(paths[20])
    api._authorize_input(base / "p33.txt")
    assert len(api._authorized_inputs) <= 32, f"去重后长度超限：{len(api._authorized_inputs)}"
    assert api._input_authorized(base / "p33.txt") and api._input_authorized(paths[32])


def case_ui_cover_preview_late_responses_never_override_newer_choice():
    """封面预览序号门：不要封面作废在途与防抖；换一个乱序返回只认最后一次。"""
    got = _rendered_dom(
        """
        window.__pending = [];
        window.__previewCalls = 0;
        window.pywebview.api.preview_cover = function (job, opts) {
          window.__previewCalls += 1;
          return new Promise(function (resolve, reject) {
            window.__pending.push({opts: opts, resolve: resolve, reject: reject});
          });
        };
        window.__setCurrentJob("job-cover");
        window.__renderMeta({meta: {title: "封面测试"}});
        """,
        """
        return (async function () {
          var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
          var cs = window.__getCoverState();
          cs.mode = "auto";
          cs.lookKey = "init-key";
          var t = document.getElementById("m-title");
          t.value = "改过书名";
          t.dispatchEvent(new Event("input", {bubbles: true}));

          document.getElementById("btn-cover-none").click();
          var pendingBeforeResolve = window.__pending.length;
          if (window.__pending[0]) {
            window.__pending[0].resolve({
              data_url: "data:image/png;base64,SLOW",
              look: {kind: "program", template: "paper"},
              look_key: "slow-look", look_name: "迟到的自动封面"
            });
          }
          await sleep(480);
          var imgAfterNone = document.querySelector("#cover-frame img");
          var nonePart = {
            mode: cs.mode,
            btnAutoOn: document.getElementById("btn-cover-auto").classList.contains("on"),
            btnAutoText: document.getElementById("btn-cover-auto").textContent,
            hasImg: !!imgAfterNone,
            pendingCount: window.__pending.length,
            pendingBeforeResolve: pendingBeforeResolve
          };

          cs.mode = "auto";
          cs.lookKey = "look-0";
          cs.look = {kind: "program", template: "paper"};
          window.__pending = [];
          document.getElementById("btn-cover-auto").click();
          document.getElementById("btn-cover-auto").click();
          var twoCount = window.__pending.length;
          if (twoCount >= 2) {
            window.__pending[1].resolve({
              data_url: "data:image/png;base64,SECOND",
              look: {kind: "program", template: "paper"},
              look_key: "key-2", look_name: "第二款"
            });
            await sleep(30);
            window.__pending[0].resolve({
              data_url: "data:image/png;base64,FIRST",
              look: {kind: "program", template: "paper"},
              look_key: "key-1", look_name: "第一款"
            });
          }
          await sleep(60);
          var imgEl = document.querySelector("#cover-frame img");
          var stepPart = {
            twoCount: twoCount,
            lookKey: cs.lookKey,
            cap: document.getElementById("cover-cap-name").textContent,
            src: imgEl ? imgEl.getAttribute("src") : ""
          };
          return {nonePart: nonePart, stepPart: stepPart};
        })();
        """,
        needs_fonts=False,
    )
    none = got["nonePart"]
    assert none["mode"] == "none", f"在途预览晚到把「不要封面」推翻了：{none}"
    assert none["btnAutoOn"] is False and none["btnAutoText"] == "自动生成", none
    assert none["hasImg"] is False, f"不要封面后旧封面图复活：{none}"
    assert none["pendingCount"] == none["pendingBeforeResolve"] == 1, (
        f"点不要封面没清掉书名防抖定时器，又多发了预览：{none}"
    )
    step = got["stepPart"]
    assert step["twoCount"] == 2, f"连点两次没发出两次预览：{step}"
    assert step["lookKey"] == "key-2" and step["cap"] == "第二款", (
        f"第一个慢响应覆盖了第二个结果：{step}"
    )
    assert step["src"] == "data:image/png;base64,SECOND", step


def case_ui_review_go_recovers_and_timer_never_steals_view():
    """校定 reject 回 review 后按钮可再点；校定 330ms 内离开 review 不被定时器抢走。"""
    got = _rendered_dom(
        """
        window.__mkRv = function () {
          return {
            name: "校定书",
            groups: [{
              key: "del", name: "删除", unit: "行", act: true, hint: "",
              num: 1, rows: [{ln: 10, tx: "广告行", tag: "广告", kept: false}],
              keys: [10], picked: [], note: "", more: false
            }]
          };
        };
        window.__adjustCalls = 0;
        window.__failAdjust = true;
        window.pywebview.api.apply_adjust = function (job, adjust) {
          window.__adjustCalls += 1;
          if (window.__failAdjust) { return Promise.reject(new Error("simulated adjust failure")); }
          return new Promise(function () {});
        };
        window.__setCurrentJob("rv-go-job");
        window.__render({name: "校定书", file: "校定书.txt", meta: {}});
        window.__renderReview(window.__mkRv());
        """,
        """
        return (async function () {
          var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
          var view = function () { return document.body.getAttribute("data-view"); };
          document.querySelector("#b-list input[type=checkbox]").click();
          document.getElementById("btn-accept").click();
          var i;
          for (i = 0; i < 150 && view() !== "error"; i++) { await sleep(20); }
          var viewOnError = view();
          var callsFirst = window.__adjustCalls;
          document.getElementById("btn-back").click();
          await sleep(20);
          var viewAfterBack = view();
          var stillPicked = !!window.__getRv().picked["del:10"];

          window.__failAdjust = false;
          document.getElementById("btn-accept").click();
          for (i = 0; i < 100 && window.__adjustCalls < 2; i++) { await sleep(20); }
          await sleep(50);
          var callsRetry = window.__adjustCalls;

          // dirty=false 分支：点校定立刻点返回，不能把 review 抢走切进 meta
          window.__renderReview(window.__mkRv());
          document.getElementById("btn-accept").click();
          document.getElementById("btn-review-back").click();
          await sleep(600);
          var viewTimerClean = view();
          var callsTimerClean = window.__adjustCalls;

          // dirty=true 分支：点校定立刻回 result，不能把校定或 meta 切过去
          window.__renderReview(window.__mkRv());
          document.querySelector("#b-list input[type=checkbox]").click();
          document.getElementById("btn-accept").click();
          document.getElementById("btn-review-back").click();
          await sleep(600);
          var viewTimerDirty = view();

          return {
            viewOnError: viewOnError, callsFirst: callsFirst,
            viewAfterBack: viewAfterBack, stillPicked: stillPicked,
            callsRetry: callsRetry,
            viewTimerClean: viewTimerClean, callsTimerClean: callsTimerClean,
            viewTimerDirty: viewTimerDirty, callsFinal: window.__adjustCalls
          };
        })();
        """,
        needs_fonts=False,
    )
    assert got["viewOnError"] == "error" and got["callsFirst"] == 1, got
    assert got["viewAfterBack"] == "review" and got["stillPicked"] is True, got
    assert got["callsRetry"] == 2, f"校定失败后回上一步再点校定失灵：{got}"
    assert got["viewTimerClean"] == "result" and got["callsTimerClean"] == 2, (
        f"干净校定 330ms 定时器离开后抢屏：{got}"
    )
    assert got["viewTimerDirty"] == "result" and got["callsFinal"] == 2, (
        f"脏校定 330ms 定时器离开后强切 busy/meta：{got}"
    )


def case_ui_result_title_attr_handles_web_file_object():
    """r-title 悬停提示兼容网页版 file 对象，不出现 [object Object]，桌面字符串不变。"""
    got = _rendered_dom(
        """
        window.__render({
          name: "网页书", file: {name: "网页书.txt", source: "/work/网页书.txt", bytes: 12},
          sourcePath: "/work/网页书.txt", meta: {title: "网页书"}
        });
        window.__webTip = document.getElementById("r-title").title;
        window.__render({
          name: "桌面书", file: "C:/docs/桌面书.txt", meta: {title: "桌面书"}
        });
        """,
        """
        return {webTip: window.__webTip, deskTip: document.getElementById("r-title").title};
        """,
        needs_fonts=False,
    )
    assert "[object Object]" not in got["webTip"] and got["webTip"], got
    assert got["deskTip"] == "C:/docs/桌面书.txt", got


_CASES = [
    # 0.4.1：只留成书不建 _gui（成品直接落源文件目录）
    case_single_file_on_puts_product_beside_the_source,
    case_single_file_off_keeps_the_gui_dir,
    case_single_file_on_with_delete_source_keeps_the_product_beside_source,
    case_single_file_epub_import_cancel_never_recycles_the_source_folder,
    case_cancel_build_cleans_work_intermediates,
    # 撞原稿 + 已勾「删去原稿」= 已授权，不弹窗；撞旧产物照旧问
    case_source_overwrite_with_delete_source_skips_the_dialog,
    case_source_overwrite_failure_keeps_the_original,
    case_source_overwrite_without_delete_source_still_asks,
    case_product_overwrite_still_asks_even_with_delete_source,
    case_safe_name_keeps_chinese_and_spaces,
    case_safe_name_replaces_illegal_chars,
    case_safe_name_handles_reserved_names,
    case_safe_name_empty_falls_back,
    case_safe_name_truncates_long_title,
    case_book_meta_paragraphs_match_epub_side,
    case_book_meta_title_can_be_edited_by_user,
    case_review_groups_cover_five_kinds,
    case_review_rows_carry_line_and_tag,
    case_review_rows_are_brief,
    case_review_delete_detail_shows_context,
    case_review_merge_rows_and_detail,
    case_review_merge_is_full_not_sample,
    case_review_marks_kept_from_adjust,
    case_review_marks_break_from_adjust,
    case_review_paginates_and_more,
    case_review_detail_out_of_range_is_error,
    case_review_empty_book_has_no_rows,
    # 试用反馈：多卷书复核页的假警报
    case_chapter_rows_groups_volumes_no_false_alerts,
    case_chapter_rows_five_keys_and_idx_roundtrip,
    case_review_groups_are_cached_per_result,
    case_apply_adjust_rejects_bad_shape_without_job,
    case_api_has_underscore_window,
    case_app_info_reports_azw3_availability,
    case_app_info_carries_the_azw3_tick_initial_state,
    case_azw3_tick_stays_locked_even_without_calibre,
    case_azw3_tick_never_carries_a_disabled_flag,
    case_import_summary_is_not_a_clean_bill,
    case_import_summary_never_leaks_image_names,
    case_import_summary_carries_source_size,
    case_pick_file_offers_epub_too,
    case_import_outdir_reuses_only_same_source,
    case_import_outdir_finds_own_numbered_dir,
    case_import_outdir_third_source_skips_occupied,
    case_import_outdir_treats_broken_book_json_as_taken,
    case_build_failure_says_packaging_not_cleaning,
    case_build_keeps_epub_when_book_json_is_locked,
    case_unique_dir_never_reuses_existing,
    case_unique_dir_numbering_is_sequential,
    case_epub_roundtrip_keeps_the_original_back_cover,
    case_epub_broken_package_is_input_error,
    case_broken_package_message_explains_itself,
    case_epub_failure_leaves_no_stage_dir,
    case_zero_byte_file_is_rejected_at_entry,
    case_format_gate_comes_before_the_size_gate,
    case_office_files_get_their_own_wording,
    case_summary_content_state_flags_a_textless_book,
    case_import_summary_separates_images_only_from_empty,
    case_content_state_rules_are_exhaustive,
    case_book_meta_has_source_cover_default,
    case_cover_for_build_uses_edited_title,
    case_preview_cover_uses_edited_title_and_author,
    case_ui_meta_page_sends_author_to_cover_preview,
    case_cover_source_without_file_returns_none,
    case_cover_modes_none_and_image_default_to_none,
    case_build_writes_epub_to_custom_outdir,
    case_build_outdir_falls_back_when_unusable,
    case_azw3_failure_reason_goes_into_the_done_alert_area,
    case_overwrite_confirmation_keeps_part_names_out_of_the_done_page,
    case_book_glyphs_are_the_books_own_characters,
    case_ui_ink_glyphs_come_from_the_payload,
    case_book_glyphs_fall_back_to_front_matter_when_no_chapters,
    case_review_payload_gives_every_row_key_for_select_all,
    # 2026-11-22 开发者定：数字 0 的那一类，小灯直接点亮
    case_review_zero_group_lights_up_without_a_click,
    case_ui_drop_listener_blocks_the_default_action,
    # 0.4.4：拖放注册静默失败（on() 不抛异常、计数仍为 0）
    case_register_drop_retries_when_listener_count_stays_zero,
    case_register_drop_succeeds_when_count_becomes_one,
    case_register_drop_never_double_registers_an_existing_listener,
    # 0.4.4 诊断：事件带文件却取不到绝对路径
    case_drop_event_with_files_but_no_path_writes_diagnostic,
    case_drop_event_without_files_does_not_log,
    case_drop_event_with_path_does_not_log,
    # 0.4.5：回调里抛异常必须留痕（事件线程会静默吞掉）+ 行为级派发回归
    case_drop_callback_dispatches_the_path_to_the_page,
    case_drop_callback_failure_is_logged_and_swallowed,
    case_drop_callback_failure_before_paths_says_so,
    case_product_dir_holds_only_the_product,
    case_build_clears_legacy_intermediates_from_the_product_dir,
    case_every_intermediate_name_is_declared,
    case_work_dir_survives_a_title_change_for_repackaging,
    case_report_survives_in_work_dir_for_later_review,
    case_discard_recycles_the_product_dir,
    case_repack_after_title_change_reuses_the_same_work_dir,
    case_report_path_points_at_the_work_dir_not_the_product_dir,
    case_ui_resize_check_refuses_to_run_without_a_url,
    case_ui_resize_check_fails_a_size_where_nothing_was_measured,
    case_ui_every_button_has_a_listener,
    case_ui_every_view_is_reachable,
    case_ui_done_page_keeps_its_payload,
    case_ui_done_page_has_no_azw3_row,
    case_ui_polling_respects_the_job_badge,
    case_ui_has_no_external_links,
    case_ui_is_one_lf_file,
    # 0.2.3 第 1 条（2026-11-17 开发者定）：悬停只有迎宾态 ——
    # 一团跟手的墨（五色随机、单次不换）+「请松手」，悬停期不判书/非书
    case_ui_drop_has_welcome_state,
    case_ui_drop_does_not_classify_during_drag,
    case_ui_drop_state_holds_until_verdict,
    case_ui_drag_colors_come_from_cover_palette,
    case_ui_drag_color_is_stable_within_one_drag,
    case_ui_drop_first_frame_snaps_into_place,
    case_ui_drag_office_docs_get_no_verdict,
    case_ui_drag_without_files_type_is_silent,
    case_ui_click_area_is_the_frame_inside,
    case_ui_font_initial_follows_the_prefs_page,
    case_ui_drag_page_text_is_not_a_book,
    # 用户反馈（2026-11-09）：exe/json 拖进虚框不许亮「书稿已得」（现由迎宾态统一覆盖）
    case_ui_drag_exe_and_json_get_no_verdict,
    # 0.4.0 格式三档：那个 AZW3 勾的初值与「已勾但不可取消」（界面对接后端）
    case_ui_azw3_tick_initial_comes_from_the_backend,
    case_ui_azw3_locked_tick_uses_no_disabled,
    case_ui_azw3_locked_swallows_the_click,
    case_ui_azw3_sends_the_real_tick_state,
    case_ui_no_longer_gates_azw3_on_calibre,
    # 第 1 组：糊行默认拒收 + 仍然继续 / 目录残留出口 / 错误页接线
    case_one_line_book_is_rejected_with_a_continue_exit,
    case_force_import_reruns_the_rejected_book,
    case_normal_book_is_not_rejected_by_one_line_gate,
    case_is_one_line_book_only_when_zero_chapters_and_suspected,
    case_toc_empty_prefix_has_a_readable_exit_in_alerts,
    case_error_page_wires_the_continue_button,
    # 0.3.0 出错页逐屏重审（2026-11-17 开发者判过 1–5 条）：正文说人话、
    # 技术细节与正文左对齐且矮窗只有一层滚动、三颗出口按后果分档
    case_error_page_body_keeps_jargon_in_the_detail,
    case_error_page_detail_box_lines_up_with_the_body,
    case_error_page_exits_are_a_ladder,
    # 0.3.0 出错页段间距收窄（2026-11-17 判过乙：按空行拆段、段距 12）
    case_error_page_body_splits_paragraphs,
    case_error_page_spacing_is_one_scale,
    # 0.3.0 书名 / 作者 / 输出目录输入框的右键菜单（2026-11-17 开发者定范围与配色）
    case_ui_context_menu_only_on_the_three_boxes,
    case_ui_context_menu_is_the_apps_own_paper,
    case_ui_context_menu_paste_degrades_without_api,
    case_ui_context_menu_closes_on_escape_and_view_change,
    # 验收期补的：装饰边框切章 / 清洗等待页飘真内容 / 付梓字模不印古文
    case_import_excerpt_returns_this_books_own_lines,
    case_import_excerpt_is_read_only_and_bounded,
    case_ui_clean_wait_screen_uses_real_book_lines,
    # 验收期第二轮：作者一致性 / 复核页只列开头连续空章
    case_author_box_defines_the_author_everywhere,
    case_toc_empty_prefix_detail_lists_only_the_opening_run,
    # 试用反馈第三轮：封面不跳回第一张 / 删掉「3 / 45」/ 字模不印重字
    case_preview_cover_keeps_the_look_on_screen,
    case_build_uses_the_look_on_screen,
    case_back_cover_goes_into_the_package,
    case_back_cover_falls_back_to_the_imported_one,
    case_ui_cover_caption_has_no_queue_position,
    case_ui_cover_redraw_keeps_the_current_look,
    # 0.3.0 关于页：外链通道（方案 C）白名单在 Python 侧
    case_paste_text_returns_the_clipboard_text,
    case_paste_text_empty_clipboard_is_not_an_error,
    case_paste_text_failure_returns_words_not_exception,
    case_paste_text_reads_the_windows_clipboard_for_real,
    case_cancel_during_clean_fires_at_the_next_checkpoint,
    case_cancelled_clean_is_not_reported_as_failure,
    case_job_last_step_stays_out_of_the_payload,
    case_about_links_is_the_same_source_as_the_whitelist,
    case_open_url_allows_exactly_the_three_written_in_addresses,
    case_open_url_turns_open_failure_into_words,
    # 0.4.0 偏好页（照 designs 定稿）
    case_ui_prefs_view_exists_and_is_routed,
    case_ui_prefs_has_the_five_rows,
    case_ui_prefs_seal_is_the_only_hot_zone,
    case_ui_prefs_format_always_keeps_one_lit,
    case_ui_prefs_fonts_row_is_just_four_words,
    case_ui_prefs_long_path_does_not_reuse_shortDir,
    case_ui_prefs_delete_note_waits_for_the_full_hold,
    case_ui_prefs_save_failure_is_one_quiet_line,
    case_ui_prefs_esc_and_arrow_both_go_back,
    case_ui_prefs_placeholder_defaults_match_the_backend,
    case_ui_meta_outdir_starts_empty,
    case_ui_azw3_tick_recomputed_on_every_meta_render,
    case_ui_prefs_outdir_chev_is_optically_centered,
    # 第二批：同名覆盖弹窗（照 designs/覆盖旧产物-弹窗-甲.html）
    case_ui_overwrite_dialog_has_both_copy_sets,
    case_ui_overwrite_dialog_has_no_filled_primary_button,
    case_ui_overwrite_hold_waits_one_thousand_ms,
    case_ui_overwrite_toast_stays_until_undo,
    case_ui_overwrite_confirm_only_after_the_hold,
    case_ui_overwrite_dialog_opens_while_still_on_meta,
    case_ui_overwrite_layers_sit_above_the_chrome,
    # 第三批设计定稿：结果页动作条 / 偏好页与 ④ 页的「输出到」清空叉
    case_ui_result_actions_are_a_window_band,
    case_ui_prefs_outdir_has_a_clear_cross,
    case_ui_meta_outdir_follows_prefs_and_clears,
    case_ui_meta_outdir_row_aligns_with_the_ticks,
    case_ui_meta_outdir_text_is_optically_centered,
    # 0.4.0 测试期已知问题：偏好页「输出到」文字与箭头的墨迹对齐（真截图量）
    case_ui_prefs_outdir_text_and_arrow_are_optically_centered,
    case_ui_mobile_meta_header_stays_pinned_and_centered,
    # 设计复验打回：④ 页七条里的 ①②③④（文案与「更多选项」上面那条横线）
    case_ui_meta_option_labels_have_no_explanations,
    case_ui_meta_facts_row_is_gone,
    case_ui_prefs_outdir_text_is_not_clipped,
    case_ui_accept_flip_text_fits_the_button,
    case_ui_check_marks_are_real_svg,
    case_noteref_style_is_superscript_and_visible,
    case_ui_about_qr_settles_hidden_after_hover,
    case_reimport_reuses_outdir_when_path_has_uppercase,
    case_failed_azw3_commit_does_not_claim_source_deleted,
    case_second_build_before_the_first_finishes_is_refused,
    case_concurrent_prefs_saves_keep_both_keys,
    case_discard_releases_every_alias_of_the_session,
    case_import_refuses_work_files_that_alias_the_source,
    case_build_refuses_to_write_book_json_over_the_source,
    case_cancel_during_azw3_keeps_the_source,
    case_reimport_failed_image_swap_does_not_claim_success,
    case_cancel_import_keeps_the_previous_product,
    case_discard_only_recycles_this_tasks_product,
    case_build_refuses_cover_png_that_aliases_the_source,
    case_cover_normalization_refuses_input_alias,
    case_publish_intermediates_refuses_nested_alias_before_copy,
    case_gui_rechecks_target_after_precheck_race,
    case_gui_commit_failure_leaves_no_partial_formal_file,
    case_same_session_rejects_second_worker,
    case_js_bridge_rejects_unapproved_paths,
    case_js_bridge_does_not_open_arbitrary_output_sibling,
    case_js_bridge_allows_native_selected_input_and_session_product,
    case_delete_source_missing_file_is_not_reported_as_deleted,
    case_commit_failure_leaves_no_unexplained_new_file,
    case_discard_reports_failure_without_recycle_bin,
    case_cancel_reports_failure_without_recycle_bin,
    # 审查确认的桌面 GUI 缺陷回归
    case_export_kf8_never_overwrites_source_or_user_files,
    case_review_payload_picked_covers_all_checked_rows,
    case_ui_review_submit_keeps_unloaded_picks,
    case_ui_review_none_survives_more_and_marks_dirty,
    case_apply_adjust_failure_keeps_session_state_and_old_files,
    case_apply_adjust_cancel_keeps_session_state_and_old_files,
    case_apply_adjust_parse_bound_uses_source_total_lines,
    case_discard_rejects_running_session,
    case_spawn_exception_records_detail_without_printing_traceback,
    case_authorized_inputs_evicts_oldest_in_order,
    case_ui_cover_preview_late_responses_never_override_newer_choice,
    case_ui_review_go_recovers_and_timer_never_steals_view,
    case_ui_result_title_attr_handles_web_file_object,
]


def main() -> int:
    failed = 0
    skipped = 0
    for case in _CASES:
        try:
            case()
        except _SkippedCase as exc:
            # 环境前置条件不满足：计入 skipped，**不算 passed、不算 failed**，不静默。
            skipped += 1
            print(f"SKIP {case.__name__}: {exc}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {case.__name__}")
    total = len(_CASES)
    passed = total - failed - skipped
    print(f"\n{passed}/{total} passed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())


