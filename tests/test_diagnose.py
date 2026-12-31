"""diagnose.cn_to_int 与 _CN_NUM/_CN_UNIT 的逐字用例。

为什么要单独钉这张表：中文数字转换是整个章节识别的地基 —— 模型层
（model.parse_heading）、清洗层的顿号分节闸门、体检的"序号是否递增"
全部走 diagnose.cn_to_int() 这一个实现。它错一个单位，整本书的章节
结构就会整族丢失（实测：《书A》第三回原文写作"第叁回"，大写数字
不在表里时那一章直接掉进上一章正文）。

这些用例钉的是**当前实测行为**，包括已知的取舍（位值式"二〇二四"
不支持）。行为要改，先改这里，别让它悄悄漂移。

约定沿用 tests/test_model.py：case_* 函数 + main() 逐条跑。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from huoban.diagnose import (  # noqa: E402
    _numbering,
    bare_cn_is_structure,
    cn_to_int,
    find_chapters,
    judge_ad_line,
    match_chapter,
    paragraph_shape,
    square_num_is_structure,
    star_short_is_structure,
    strip_frame,
    whole_book_in_one_line,
)


def _check(pairs: list[tuple[str, int | None]]) -> None:
    bad = [(s, cn_to_int(s), want) for s, want in pairs if cn_to_int(s) != want]
    assert not bad, bad


def case_ones_and_tens() -> None:
    """个位与十位：单个数字、十、十几、几十几。"""
    _check([
        ("一", 1), ("二", 2), ("两", 2), ("九", 9),
        ("十", 10), ("十一", 11), ("二十", 20), ("二十一", 21),
    ])


def case_hundreds_and_thousands() -> None:
    """百、千与"零"占位：零只是占位符，不参与运算。

    注意"一千零一十"= 1010：零后面接着"一十"，等价于"一千零一十"，
    这是中文数字的常规读法，不是 1000+0+10 之外的什么特殊规则。
    """
    _check([
        ("一百", 100), ("一百零一", 101), ("一百一十", 110), ("一百二十三", 123),
        ("两百", 200), ("两百零五", 205),
        ("一千", 1000), ("一千零一", 1001), ("一千零一十", 1010), ("三千六百", 3600),
    ])


def case_wan_splits_sections() -> None:
    """"万"把前面一段乘 10000 再累加，后面的"零三百"重新起算。

    "十万"= 100000：十 前面没有数字时按 1 算（"十"就是"一十"）。
    """
    _check([
        ("一万", 10000), ("一万零三百", 10300), ("十万", 100000),
    ])


def case_financial_numerals() -> None:
    """大写（壹贰叁…）与繁体异体（貳參陸）必须认。

    实测来源：《书A》"第叁回"；繁体版 txt 里"貳""參""陸"混用。
    """
    _check([
        ("壹", 1), ("叁", 3), ("貳", 2), ("參", 3), ("陆", 6), ("陸", 6),
        ("壹佰贰拾叁", 123),
    ])


def case_arabic_and_fullwidth_digits() -> None:
    """纯阿拉伯数字直接转；全角数字先折半角；前后空白先去掉。"""
    _check([
        ("12", 12), ("０１２", 12), (" 12 ", 12), ("007", 7),
    ])


def case_rejects_non_numbers() -> None:
    """不是数字的一律返回 None —— 调用方靠 None 判"这行不是章节标题"。

    "一亿"返回 None 是有意的：章节号不会有亿级，"亿"不在 _CN_UNIT 里。
    混排（"1万"）也返回 None：只认"纯阿拉伯"或"纯中文"两种形态。
    """
    _check([
        ("", None), ("第", None), ("abc", None), ("一亿", None), ("1万", None),
        ("三章", None),
    ])


def case_positional_form_is_not_supported() -> None:
    """位值式写法（"二〇二四"= 2024）不支持，这是已知取舍，不是 bug。

    本项目的用途只有章节号，章节号不用位值式（"第二〇章"这种写法不存在）。
    真遇上了，"二〇二四"会按"二 〇 二 四"逐个覆盖 num，最后剩下 4 ——
    错得离谱但只影响这种畸形输入，且不会误判成"章节结构可信"。
    这条用例的价值是：将来谁想支持位值式，会先看到这里已经明确放弃了。
    """
    _check([("二〇二四", 4), ("二〇", 0)])


def case_match_chapter_recognizes_financial_heading() -> None:
    """大写数字的标题行也要被认成章节标题，且家族名正确。

    "第叁回"若不被 match_chapter 认出来，model.parse_heading 就解析不出
    标题，这一回会被当成正文吞进上一章（《书A》24 章变 23 章）。
    """
    assert match_chapter("第三回　夜过石桥") == "第N章类"
    assert match_chapter("第叁回　夜过石桥") == "第N章类"
    assert match_chapter("第１２章 夜行") == "第N章类"
    assert match_chapter("1、夜行") == "数字顿号分节"
    assert match_chapter("他站了很久，没有说话。") is None


def case_whole_book_in_one_line_needs_a_long_line() -> None:
    """糊行判据只认「超过 3000 字的行」，短行里塞再多章节号也不算。

    TODO 第 1 组第 2 条：旧判据把「一行出现 >=3 个第X章」也当糊行，
    实测 51 本真实书唯一命中的是一行 78 字的注释清单（正文引用章节号
    是家常便饭）。三个字段名是跨模块契约（report.py / batch_check.py /
    smoke_test.py 都读），判据收紧但字段一个都不能少。
    """
    # 短行：三个章节标记，但只有几十字 → 不算糊行，只把证据留在字段里
    note = "注释：见第1章、第2章、第3章，另见第4章的附录。"
    assert len(note) < 100
    short = whole_book_in_one_line([note])
    assert short["suspected"] is False, short
    assert short["long_line_count"] == 0, short
    assert short["lines_with_multiple_chapters"] == 1, short

    # 干净的正常书：没有超长行，也不该误报
    plain = whole_book_in_one_line(["第一章　开", "", "他走了很久。", "", "第二章　终"])
    assert plain["suspected"] is False, plain

    # 真糊行：一整行 5000+ 字，判据必须仍为真（tools/smoke_test.py 也盯着）
    sentence = "他还记得那一天的情景，风很大，吹得窗棂一直在响。"
    body = "".join(f"第{i}章 标题　{sentence * 8}" for i in range(1, 30))
    assert len(body) > 3000
    long = whole_book_in_one_line([body])
    assert long["suspected"] is True, long
    assert long["long_line_count"] == 1, long
    assert long["long_line_samples"][0][1] == len(body), long["long_line_samples"]


def case_strip_frame_peels_symmetric_borders() -> None:
    """下载站的「========== 第001章 ==========」必须剥成「第001章」。

    实测《书K》197 个章节标题全带这层边框，不剥就一章都认不出。
    纯装饰分隔线、两侧字符不一致的伪边框、正文里提到章节号的行都不许动。
    """
    assert strip_frame("========== 第001章 ==========") == "第001章"
    assert strip_frame("──── 第一章 ────") == "第一章"
    assert strip_frame("★★★ 第三章 ★★★") == "第三章"
    assert strip_frame("=== 序 ===") == "序"
    assert strip_frame("  ====== 番外 第2章 ======  ") == "番外 第2章"
    # 纯装饰线：整行原样保留，仍归「分隔线」家族
    assert strip_frame("==========") == "=========="
    assert strip_frame("----------") == "----------"
    # 两侧不是同一个字符：不算对称边框
    assert strip_frame("=== 第1章 ---") == "=== 第1章 ---"
    # 正文里引用章节号、正常标题：一个字都不动
    assert strip_frame("他说第三章的故事很精彩。") == "他说第三章的故事很精彩。"
    assert strip_frame("第一章 山雨欲来") == "第一章 山雨欲来"


def case_framed_headings_recognized_and_numbered() -> None:
    """体检侧：剥完边框既要认出家族，也要把序号排成递增序列。"""
    assert match_chapter("========== 第001章 ==========") == "第N章类"
    assert match_chapter("==========") == "分隔线"
    numbered = _numbering([
        "========== 第001章 ==========",
        "========== 第002章 ==========",
        "========== 第003章 ==========",
    ])
    assert numbered["numeric_titles"] == 3, numbered
    assert numbered["monotonic"] is True, numbered


def case_star_chapter_heading_is_recognized():
    """**星号 Chapter 家族**（0.3.1）：`　　☆、CH.1` 这种章行要认得出、序号要读对。

    来由：用户样本《超级玩家》全书 216 条章行都是这个形态，行首是
    「全角空格 + ☆ + 顿号」，现有 `第N章类`（行首锚定「第」）与
    `Chapter N`（行首锚定 CHAPTER）两条都挂空 —— 实测 216 行
    `match_chapter()` 全部返回 None，整本被洗成 0 章、17794 段掉进前言。

    字符口径：样本里是 **☆ U+2606（216 处）**，`⭐ U+2B50` 在这份文件里 0 处
    （开发者看到的 emoji 是显示层替换）。★ U+2605 也一并收，但样本里没出现。

    反面同样重要：正文里提到「CH.5」的句子**不许**被当成章行，所以判据必须
    要求行首那颗星 + 顿号，光有 `CH.` 不算。
    """
    # 正例：全角空格 + ☆/★ + 顿号/点号 + CH.<数字>
    for line in ("　　☆、CH.1", "　　★、CH.216", "☆.CH.7", " ☆、CH.42 ",
                 "\u3000\u3000☆、CH.3"):
        got = match_chapter(line)
        assert got == "星号 Chapter", f"{line!r} 没被认成章行：{got!r}"

    # 源文件里的异体写法：`CH1.19` / `CH1.198`（实测《超级玩家》216 行里 2 行这样写）。
    # 不认它就少两章（会从 216 掉到 214），这是真章行，不是噪音。
    for line in ("　　☆、CH1.19", "　　☆、CH1.198"):
        got = match_chapter(line)
        assert got == "星号 Chapter", f"异体写法 {line!r} 没被认出来：{got!r}"

    # 反例：正文里的追述 / 缺星号 / 缺 CH 数字 / 别的符号
    for line in ("顾嘉南后来想起 CH.5 那章", "CH.1", "☆、第一章", "★ 没有顿号 CH.2",
                 "☆、CH.", "这个☆符号在句子中间 CH.3", "　　☆、CH.abc"):
        got = match_chapter(line)
        assert got != "星号 Chapter", f"{line!r} 被误判成章行了：{got!r}"

    # 序号要读得出、且连成递增（体检的「章节结构可信」靠它）
    numbered = _numbering([
        "　　☆、CH.1",
        "　　☆、CH.2",
        "　　☆、CH.3",
    ])
    assert numbered["numeric_titles"] == 3, numbered
    assert numbered["monotonic"] is True, numbered


def case_ad_guards_keep_narrative_wechat() -> None:
    """A09：微信一词本身不是广告，完整叙述句必须保留。"""
    for line in ("微信到账。", "他走了。微信 明天见。"):
        ev = judge_ad_line(line, 1)
        assert ev is not None, line
        assert ev["whole_line"] is False, (line, ev)


def case_comma_after_chapter_unit_is_not_heading() -> None:
    """A10b：第N章后直接接逗号叙述，不是标题。"""
    assert match_chapter("第一章，他走了，") is None
    assert match_chapter("第一章：他走了") == "第N章类"
    assert match_chapter("第一章 他走了") == "第N章类"


def case_numbering_groups_volumes_and_counts_english() -> None:
    """A18：每卷章号各自连续，英文 Chapter N 也进入编号统计。"""
    got = _numbering([
        "第一卷 起", "第一章 甲", "第二章 乙", "第三章 丙",
        "第二卷 承", "第一章 丁", "第二章 戊", "第三章 己",
    ])
    assert got["numeric_titles"] == 6, got
    assert got["monotonic"] is True, got
    assert got["duplicate_numbers"] == 0, got
    assert len(got.get("groups", [])) == 2, got
    en = _numbering(["Chapter 1", "Chapter 2", "Chapter 3"])
    assert en["numeric_titles"] == 3 and en["monotonic"] is True, en


def case_paragraph_shape_uses_full_zero_width_set() -> None:
    """A19：diagnose 与 normalize 必须看同一组不可见字符。"""
    lines = ["正文\u180e隐藏", "正文\u2061不可见"]
    got = paragraph_shape(lines)
    assert got["zero_width_count"] == 2, got


def case_continuation_titles_do_not_inflate_chapter_count() -> None:
    """0.6.0 ①：`第N章(k)` 续篇在体检侧不许计成新章。

    体检（find_chapters）与清洗必须给出同一个章数：清洗把续篇并回第 N 章，
    体检却按行数报 5 章，用户就会看到「报告 5 章、清洗出 2 章」。
    编号统计同理：续篇不是重复章号，`duplicate_numbers` 不许被它抬起来。
    """
    lines = [
        "第1章 起", "正文一。",
        "第1章(2)", "续篇二。",
        "第2章 承", "正文二。",
        "第2章(2)", "续篇三。",
        "第2章(3)", "续篇四。",
    ]
    got = find_chapters(lines)
    assert got["count"] == 2, got["count"]
    numbered = _numbering(lines)
    assert numbered["numeric_titles"] == 2, numbered
    assert numbered["duplicate_numbers"] == 0, numbered


def case_bare_cn_book_gate_requires_a_sequence() -> None:
    """0.6.0 ②：「裸汉字编号」要有书级闸门 —— ≥8 条且编号成串才启用。

    单行判据分不开「按裸汉字分章」和「正文里的枚举行」：h官场合集只有 6 条，
    闸门必须整条挡掉（实测 6 条，按 ≥8 挡）；而编号跳得太散（一、十、二十…）
    也不是一本书的骨架。
    """
    assert match_chapter("一") == "裸汉字编号"
    assert match_chapter("十五）") == "裸汉字编号"
    # 两侧都带括号的由「括号分节」认，闸门也按那个家族的规矩走
    assert match_chapter("（二）") == "括号分节"
    seq = ["一", "二", "三", "四", "五", "六", "七", "八"]
    assert bare_cn_is_structure(seq) is True
    assert bare_cn_is_structure(seq[:6]) is False, "6 条（h官场合集）必须被挡"
    spread = ["一", "十", "二十", "三十", "四十", "五十", "六十", "八十"]
    assert bare_cn_is_structure(spread) is False, "编号跳得太散不算成串"
    # 编号**回头**（每章内部的小节号重数）不算全书骨架 —— 这是基线复核逼出来的：
    # 乱伦秘史 2..7 重数、Mz爱情 3..6 重数、精選沴藏 二..十三 重数、
    # m选集 1..4 重数，照宽松闸门会被切成上百个假章；左阳 1..40 单调才该放行。
    reset = ["一", "二", "三", "四", "一", "二", "三", "四"]
    assert bare_cn_is_structure(reset) is False, "编号回头不算成串"
    assert bare_cn_is_structure([]) is False


def case_square_num_book_gate_requires_consecutive_numbers() -> None:
    """0.6.0 ③：「正文 【NNN】」要有书级闸门 —— ≥20 条且编号连续才启用。

    单行判据挡不住正文里零星的「正文 【001】」式引用；真分章书的编号是连续的
    （《封神夺艳记》000–130 一条不缺），所以条数与连续性一起判。
    """
    assert match_chapter("正文 【012】风起云涌") == "正文方括号"
    consec = [f"正文 【{i:03d}】标题" for i in range(20)]
    assert square_num_is_structure(consec) is True
    assert square_num_is_structure(consec[:19]) is False, "19 条不许触发"
    gap = [f"正文 【{i:03d}】标题" for i in range(0, 40, 2)]
    assert square_num_is_structure(gap) is False, "跳号不算连续"
    assert square_num_is_structure([]) is False

def case_star_short_book_gate_needs_ten_unique_short_titles() -> None:
    """0.6.0 ④：「☆、」短标题要有书级闸门 —— 唯一标题 ≥10 且行长 ≤40。

    单行判据挡不住正文里零星的分隔星标；h官场合集的 5 个「☆☆☆」分隔行
    既不够数、也不是这一族（它归「分隔线」）。长行与重复标题都不计入。
    """
    assert match_chapter("☆、试衣间里的秘密") == "星号短标题"
    assert match_chapter("☆☆☆") == "分隔线"
    short = [f"☆、第{i}个故事" for i in range(1, 11)]
    assert star_short_is_structure(short) is True
    assert star_short_is_structure(short[:9]) is False, "9 条不许触发"
    dup = ["☆、同一个故事"] * 12
    assert star_short_is_structure(dup) is False, "重复标题只算一条"
    long_titles = ["☆、" + "很长的标题正文" * 6 + f"{i}" for i in range(12)]
    assert all(len(t) > 40 for t in long_titles), "造的长行必须都超过 40 字"
    assert star_short_is_structure(long_titles) is False, "长行不算短标题"
    assert star_short_is_structure([]) is False

def case_site_prefixed_heading_lines_still_count() -> None:
    """0.6.0 ①：体检侧也要剥水印前缀，否则报告与清洗的章数对不上。

    《骗子世家》134 个章行里 106 行顶着「正文 」，清洗剥前缀后切出 33 章；
    体检不剥就只数到 5 章（续篇去重之后）—— 用户会看到「报告 5 章、清洗出 33 章」。
    剥前缀的判据必须窄：正文句里提到章号、前缀太长、前缀带句读的，一律不剥。
    """
    prefixed = [
        "正文 第1章 起", "", "正文一。",
        "正文 第1章(2)", "", "续篇。",
        "正文 第2章 承", "", "正文二。",
    ]
    got = find_chapters(prefixed)
    assert got["count"] == 2, got["count"]
    assert got["families"] == {"第N章类": 2}, got["families"]
    plain = ["第1章 起", "", "正文一。", "", "第2章 承", "", "正文二。"]
    assert find_chapters(plain)["count"] == 2
    # 正文句里提到章号 / 前缀太长：都不剥，一条都不算章
    prose = [
        "他说第三章的故事很精彩。",
        "我读到第5章就不看了。",
        "这是一段很长的前缀呀 第6章 标题",
    ]
    assert find_chapters(prose)["count"] == 0, find_chapters(prose)["count"]

def case_strip_frame_long_border_is_linear() -> None:
    """长装饰串无右收尾时 strip_frame 与 clean_text 必须线性完成，不卡回溯。"""
    from huoban.clean import clean_text

    # 先用 800 字装饰串钉耗时（旧正则在此处即超时失败，不必等 2000 字跑完）
    t0 = time.perf_counter()
    got = strip_frame("=" * 800 + "中")
    dt = time.perf_counter() - t0
    assert got == "=" * 800 + "中" and dt < 0.2, f"800 装饰符耗时 {dt:.3f}s，结果长度 {len(got)}"

    t0 = time.perf_counter()
    got2000 = strip_frame("=" * 2000 + "中")
    dt = time.perf_counter() - t0
    assert got2000 == "=" * 2000 + "中" and dt < 0.2, f"2000 单边装饰耗时 {dt:.3f}s"

    # 长对称边框、两侧字符不同、纯装饰线、正常有框标题与普通短行语义不变
    assert strip_frame("=" * 1000 + " 第2章 夜行 " + "=" * 1000) == "第2章 夜行"
    assert strip_frame("=" * 1000 + "第1章" + "-" * 1000) == "=" * 1000 + "第1章" + "-" * 1000
    assert strip_frame("========== 第001章 ==========") == "第001章"
    assert strip_frame("第一章 山雨欲来") == "第一章 山雨欲来"
    assert strip_frame("==========") == "=========="

    # clean_text 遇到 600 个 = 开头的非对称长行也不能卡住；on_step 检查点照常触发
    steps: list[str] = []
    t0 = time.perf_counter()
    res = clean_text(
        "=" * 600 + "中\n正文一段。\n",
        source="x",
        on_step=lambda done, total, stage: steps.append(stage),
    )
    dt = time.perf_counter() - t0
    assert res.report is not None and dt < 2.0, f"clean_text 长装饰行耗时 {dt:.3f}s"
    assert "scan" in steps and "merge" in steps, steps


def case_whole_line_ad_rules_keep_daily_words() -> None:
    """含「手打/校对」的正常叙述句与菜品不许整行删；固定广告搭配仍整行删。"""
    from huoban.clean import clean_text

    normal_cases = [
        ("她手打了 www.x.com 就关上电脑。", "关上电脑"),
        ("他手打了 www.x.com 就下班了。", "下班"),
        ("一杯手打柠檬茶。", "柠檬茶"),
        ("手打牛肉丸", "牛肉丸"),
        ("仔细校对一遍。", "校对一遍"),
        ("这份校对稿", "校对稿"),
    ]
    for line, marker in normal_cases:
        ev = judge_ad_line(line, 1)
        assert ev is not None and ev["whole_line"] is False, (line, ev)
        res = clean_text("第一章 开始\n\n" + line + "\n", source="x")
        body = [p.text for ch in res.book.chapters for p in ch.paragraphs]
        assert res.report["dropped"]["ad"] == 0, (line, res.report["dropped"])
        assert any(marker in t for t in body), (line, body)
        assert any(("手打" in t or "校对" in t) for t in body), (line, body)

    real_ads = [
        "手打更新 www.x.com",
        "手打首发",
        "校对版",
        "校对完成",
        "人工校对",
        "精心校对",
        "更多精彩小说，尽在某某小说网 www.example-novel.com",
    ]
    for line in real_ads:
        ev = judge_ad_line(line, 1)
        assert ev is not None and ev["whole_line"] is True, (line, ev)
        res = clean_text("第一章 开始\n\n" + line + "\n\n正文继续。\n", source="x")
        body = [p.text for ch in res.book.chapters for p in ch.paragraphs]
        assert res.report["dropped"]["ad"] == 1 and "正文继续。" in body, (line, body, res.report["dropped"])


def main() -> int:
    cases = [
        case_whole_line_ad_rules_keep_daily_words,
        case_strip_frame_long_border_is_linear,
        case_ones_and_tens,
        case_hundreds_and_thousands,
        case_wan_splits_sections,
        case_financial_numerals,
        case_arabic_and_fullwidth_digits,
        case_rejects_non_numbers,
        case_positional_form_is_not_supported,
        case_match_chapter_recognizes_financial_heading,
        case_whole_book_in_one_line_needs_a_long_line,
        case_strip_frame_peels_symmetric_borders,
        case_framed_headings_recognized_and_numbered,
        case_star_chapter_heading_is_recognized,
        case_ad_guards_keep_narrative_wechat,
        case_comma_after_chapter_unit_is_not_heading,
        case_numbering_groups_volumes_and_counts_english,
        case_paragraph_shape_uses_full_zero_width_set,
        # 0.6.0 ①：`第N章(k)` 续篇在体检侧不许计成新章
        case_continuation_titles_do_not_inflate_chapter_count,
        # 0.6.0 ②：裸汉字编号的书级闸门
        case_bare_cn_book_gate_requires_a_sequence,
        # 0.6.0 ③：「正文 【NNN】」的书级闸门
        case_square_num_book_gate_requires_consecutive_numbers,
        # 0.6.0 ④：「☆、」短标题的书级闸门
        case_star_short_book_gate_needs_ten_unique_short_titles,
        # 0.6.0 ①：体检与清洗必须都剥水印前缀（否则报告与章节树对不上）
        case_site_prefixed_heading_lines_still_count,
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
