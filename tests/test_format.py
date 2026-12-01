"""输出格式三档的用例：偏好 `format` + ④ 页一个勾 → 实际产物。

钉 todo/0.4.0.md 的「口径 3」与甲方案（2026-11-26 开发者定）：

甲方案的一句话：**④ 页那个勾始终只表达一件事——这次要不要额外多出 AZW3。**
它**不承担选格式的职责**；「只出 AZW3」只能靠偏好页设。

五条生效规则（整套一起实现，少一条就会出现「什么都不出」）：

| 偏好 format | ④ 页那个勾 | 实际产物 |
|---|---|---|
| `epub`（默认） | 不勾（默认） | 只有 `.epub` |
| `epub` | 勾上 | `.epub` + `.azw3` |
| `epub+azw3` | 默认勾上 | `.epub` + `.azw3` |
| `epub+azw3` | 取消 | 只有 `.epub` |
| `azw3`（只出 AZW3） | 勾上、不可取消 | 只有 `.azw3` |

另外三条约束：
- 偏好 `azw3` 时那个勾**不可取消**（取消就等于什么都不出）；
- 仅出 AZW3 时产物目录**只有 `.azw3`**、不落 `.epub`；
- 中间那步 EPUB **必须落在 `work\\<书标识>\\` 里**，不许出现在用户看得见的地方。

`gui/ui.html` 这一层不碰：界面表现（「不可取消」长什么样）等设计定稿后一起放行。
所以这里的 `per_book` 只按**契约**构造（键名与 ④ 页现在发的一致），不读 html。

所有用例都把 `HUOBAN_WORK_ROOT` / `HUOBAN_PREFS_PATH` 指到临时目录，
**绝不碰真实 %LOCALAPPDATA%**。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_SANDBOX = Path(tempfile.mkdtemp(prefix="t2e-format-"))
os.environ["HUOBAN_WORK_ROOT"] = str(_SANDBOX / "work")
os.environ["HUOBAN_PREFS_PATH"] = str(_SANDBOX / "prefs" / "prefs.json")

from gui import prefs as prefs_mod  # noqa: E402
from gui.api import Api, Job, Session, _plan_outputs  # noqa: E402
from gui.prefs import resolve as resolve_prefs  # noqa: E402

SAMPLE = (
    "《假书》\n"
    "作者：某人\n"
    "\n"
    "第一章　开\n"
    "\n"
    "正文第一段。\n"
    "\n"
    "第二章　终\n"
    "\n"
    "正文第二段。\n"
)


# ---------------------------------------------------------------------------
# 第一层：纯取值 —— 五条规则
# ---------------------------------------------------------------------------


def _plan(fmt: str, tick: bool | None):
    """按甲方案算一次：返回 (要不要 epub, 要不要 azw3)。"""
    return _plan_outputs(fmt, tick)


def case_rule_epub_without_tick_makes_only_epub():
    """偏好 epub + 不勾 → 只有 .epub。"""
    want_epub, want_azw3 = _plan("epub", False)
    assert want_epub is True, (want_epub, want_azw3)
    assert want_azw3 is False, (want_epub, want_azw3)


def case_rule_epub_with_tick_makes_epub_and_azw3():
    """偏好 epub + 勾上 → .epub + .azw3。"""
    want_epub, want_azw3 = _plan("epub", True)
    assert want_epub is True, (want_epub, want_azw3)
    assert want_azw3 is True, (want_epub, want_azw3)


def case_rule_epub_plus_azw3_defaults_to_ticked():
    """偏好 epub+azw3 + 没表态（界面还没送这个键，默认勾上）→ 两个都有。

    这条最容易漏：④ 页那个勾的默认状态要跟着偏好走。偏好是 epub+azw3
    而界面没送 `azw3` 键时，若默认按 False 算，用户选了「两个都要」却只拿到
    EPUB —— 偏好形同虚设。
    """
    want_epub, want_azw3 = _plan("epub+azw3", None)
    assert want_epub is True, (want_epub, want_azw3)
    assert want_azw3 is True, (want_epub, want_azw3)


def case_rule_epub_plus_azw3_unticked_makes_only_epub():
    """偏好 epub+azw3 + 取消勾 → 只有 .epub。"""
    want_epub, want_azw3 = _plan("epub+azw3", False)
    assert want_epub is True, (want_epub, want_azw3)
    assert want_azw3 is False, (want_epub, want_azw3)


def case_rule_azw3_only_ignores_untick_and_never_makes_epub():
    """偏好 azw3 + 勾被取消（不该发生，但必须防）→ 仍然只有 .azw3。

    「取消就等于什么都不出」，所以这一档的勾是不可取消的：即使界面送 False，
    也必须按「要 AZW3」算；同时**绝不**因为 tick 而多出 .epub。
    """
    for tick in (True, False, None):
        want_epub, want_azw3 = _plan("azw3", tick)
        assert want_epub is False, (tick, want_epub, want_azw3)
        assert want_azw3 is True, (tick, want_epub, want_azw3)


def case_plan_never_produces_nothing():
    """整套规则遍历：任何组合都不许出现「什么都不出」。"""
    for fmt in prefs_mod.FORMATS:
        for tick in (True, False, None):
            want_epub, want_azw3 = _plan(fmt, tick)
            assert want_epub or want_azw3, f"什么都没有：format={fmt} azw3={tick}"


def case_bad_format_falls_back_to_epub():
    """偏好里 format 是坏值 → 当没设，回内置默认 epub（不是回 azw3）。"""
    for bad in ("", "EPUB", "mobi", None, 1, [], {}):
        want_epub, want_azw3 = _plan_outputs(bad, False)
        assert (want_epub, want_azw3) == (True, False), (bad, want_epub, want_azw3)


def case_tick_only_means_extra_azw3_not_format():
    """那个勾只表达「额外多出 AZW3」，不许它把偏好 azw3 顶成 epub。"""
    want_epub, want_azw3 = _plan_outputs("azw3", True)
    assert want_epub is False, "勾上却多出了 EPUB —— 勾被当成了格式开关"
    assert want_azw3 is True


def case_ui_now_sends_the_real_tick_and_prefs_survive_the_trip():
    """界面已接上（2026-11-26 管家放行后重写；**替换掉过渡期那条**）。

    过渡期那条说的是「界面始终送 `azw3:false`，所以偏好 epub+azw3 只拿到 EPUB」——
    那是界面没接上的临时状态。现在界面按 `app_info().azw3_tick.checked` 置初值，
    所以下面这条链要整条成立：

        偏好 epub+azw3 → 后端给 checked=true → 界面勾上 → 送 azw3=true → 两个都出

    仍然保留的语义（与过渡期一致，因为它本来就对）：
    **界面送 `false` 就是用户真的取消**，不许被后端"贴心"地改成按偏好算。
    """
    from gui.prefs import azw3_checkbox, outputs_for

    # 1) 后端给的初值：偏好 epub+azw3 → 勾上、可取消
    tick = azw3_checkbox("epub+azw3")
    assert tick == {"checked": True, "locked": False}, tick
    # 2) 界面按初值勾上 → 送 True → 两个都出
    assert outputs_for("epub+azw3", tick["checked"]) == ("epub", "azw3")
    # 3) 用户真的取消 → 送 False → 只出 EPUB（不许被改回按偏好算）
    assert outputs_for("epub+azw3", False) == ("epub",)
    # 4) 偏好 epub → 初值不勾 → 只出 EPUB
    assert azw3_checkbox("epub")["checked"] is False
    assert outputs_for("epub", False) == ("epub",)
    # 5) 偏好 azw3 → 初值勾上且锁死 → 只出 AZW3（无视勾）
    tick = azw3_checkbox("azw3")
    assert tick == {"checked": True, "locked": True}, tick
    assert outputs_for("azw3", tick["checked"]) == ("azw3",)
    # 6) 「没表态」（None）仍按偏好算 —— 这条留着是因为别的调用方（CLI/脚本）
    #    可能不送这个键，与"界面已接上"不冲突
    assert outputs_for("epub+azw3", None) == ("epub", "azw3")


def case_app_info_ships_the_tick_state_and_never_disables_it():
    """`app_info()` 要把那个勾的 `checked` / `locked` 送出去，界面才做得对。

    设计口径（2026-11-26 UI设计肥鱼 定，写进 docs/gui-design.md）：
      1. 勾照旧（实心墨色，与正常已勾逐像素一致），**不置灰、字色不动**；
      2. 不可改只体现在**不响应**：点了不改状态、不发请求、不弹不闪不给话；
      3. 唯一暗示是鼠标变普通箭头（`cursor:default`）；
      4. **不要用 `disabled`** —— Chromium 原生 disabled 会把勾渲染成灰底白勾，
         最深像素从 `#1B1D1E` 掉到 `#CBC9C5`，看着像**没勾上**，意思正好说反。

    所以后端这一层只给两个布尔：`checked`（置不置勾）与 `locked`（拦不拦点击）。
    **绝不提供**一个"disabled 与否"的布尔 —— 一旦有这个键，界面就会去用它，
    然后就掉进上面第 4 条那个坑。
    """
    from gui import prefs
    from gui.api import Api

    info = Api().app_info()
    tick = info.get("azw3_tick")
    assert isinstance(tick, dict), f"azw3_tick 必须是对象：{tick!r}"
    assert set(tick) == {"checked", "locked"}, (
        f"只许这两个键，多一个都容易被界面误用：{sorted(tick)}")
    assert isinstance(tick["checked"], bool) and isinstance(tick["locked"], bool)
    # 明确不许有 disabled / gray 一类"让界面去禁用"的键
    for bad in ("disabled", "greyed", "grayed", "readonly"):
        assert bad not in tick, f"不许给界面这种键：{bad}"

    # 三档的取值与 prefs.azw3_checkbox() 完全一致（唯一实现）
    for fmt in prefs.FORMATS:
        assert prefs.azw3_checkbox(fmt) == {
            k: prefs.azw3_checkbox(fmt)[k] for k in ("checked", "locked")
        }
    assert prefs.azw3_checkbox("azw3") == {"checked": True, "locked": True}


def case_locked_is_about_settings_not_about_the_machines_ability():
    """`locked` 与 `azw3`（这台机器能不能转）是两件事，谁也别抹掉谁。

    设计定的边界：这台机器没装 Calibre 时（`azw3` 为 False），界面按老办法
    置灰并说明原因 —— 那是「机器没这能力」；而「已定但归偏好页管」是设置层面
    的事实。两者同时出现时以能力缺失为准，**但 `locked` 不许因此被后端抹成 False**，
    否则界面就分不清"能勾但点不动"和"压根不能勾"这两种完全不同的情况。
    """
    import huoban.azw3 as azw3_mod

    real_avail = azw3_mod.available
    azw3_mod.available = lambda: None  # 假装这台机器没装
    try:
        old = os.environ.get("HUOBAN_PREFS_PATH")
        try:
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "prefs.json"
                p.write_text(json.dumps({"version": 1, "format": "azw3"}),
                             encoding="utf-8")
                os.environ["HUOBAN_PREFS_PATH"] = str(p)
                from gui.api import Api
                info = Api().app_info()
                assert info["azw3"] is False, "这台机器确实没这能力"
                assert info["azw3_tick"] == {"checked": True, "locked": True}, (
                    "能力缺失不许把 locked 抹掉：", info["azw3_tick"])
        finally:
            if old is None:
                os.environ.pop("HUOBAN_PREFS_PATH", None)
            else:
                os.environ["HUOBAN_PREFS_PATH"] = old
    finally:
        azw3_mod.available = real_avail


def case_the_rule_lives_in_exactly_one_place():
    """输出格式规则只许在 `gui/prefs.py` 的 `outputs_for()` 里判，api.py 只许调用。

    为什么必须钉：这条规则以前在别处也会被顺手重写一遍（`api._plan_outputs`
    一开始就是自己判的）。两处各判一遍，改一处忘一处，就会出现
    「偏好说只出 AZW3、打包却说两个都要」这种自相矛盾。

    用 **AST** 而不是 `src.index(...)` 字符串切片：函数改名、缩进重排、换个
    参数顺序都不该让这条测试失效（旧写法一改名就 KeyError/ValueError，属于
    死抠细节）。查的是两件真事：api.py 里**有**一次 `outputs_for(...)` 调用；
    那个调用所在的函数里**没有**再拿格式字面量自己判一遍。
    """
    import ast

    api_src = (ROOT / "gui" / "api.py").read_text(encoding="utf-8")
    tree = ast.parse(api_src)

    def calls_outputs_for(node) -> bool:
        return any(
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "outputs_for"
            for sub in ast.walk(node)
        )

    owners = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and calls_outputs_for(node)
    ]
    assert owners, "gui/api.py 里没有任何函数调用 prefs.outputs_for —— 规则被重写了？"

    formats = {"epub", "azw3", "epub+azw3"}
    for func in owners:
        for sub in ast.walk(func):
            if not isinstance(sub, ast.Compare):
                continue
            operands = [sub.left, *sub.comparators]
            # 判等格式字面量 = 在自己判「哪个档要什么」；`"epub" in kinds`
            # 这种把 outputs_for 的返回值翻成布尔是允许的。
            if any(isinstance(op, (ast.Eq, ast.NotEq)) for op in sub.ops):
                for operand in operands:
                    if isinstance(operand, ast.Constant) and operand.value in formats:
                        raise AssertionError(
                            f"{func.name} 里自己拿格式字面量做判定（api.py:{sub.lineno}）",
                        )
            # 遍历 FORMATS 自己算一遍，同样算重复实现。
            for operand in operands:
                if isinstance(operand, ast.Attribute) and operand.attr == "FORMATS":
                    raise AssertionError(
                        f"{func.name} 里自己遍历 FORMATS（api.py:{sub.lineno}）",
                    )

    prefs_tree = ast.parse((ROOT / "gui" / "prefs.py").read_text(encoding="utf-8"))
    assert any(
        isinstance(node, ast.FunctionDef) and node.name == "outputs_for"
        for node in ast.walk(prefs_tree)
    ), "gui/prefs.py 里没有 outputs_for()"


# ---------------------------------------------------------------------------
# 第二层：取值优先级（单本 > 偏好 > 内置默认）在这条链上也要成立
# ---------------------------------------------------------------------------


def case_prefs_azw3_survives_a_book_that_says_nothing_about_format():
    """偏好 azw3 + 单本没提 format → 按 azw3（偏好生效）。"""
    got = resolve_prefs({}, {"format": "azw3"})
    assert got["format"] == "azw3", got


def case_per_book_format_wins_over_prefs():
    """单本 > 偏好：单本给了 epub，就按 epub。"""
    got = resolve_prefs({"format": "epub"}, {"format": "azw3"})
    assert got["format"] == "epub", got


def case_defaults_when_nobody_speaks():
    """两层都没说话 → 内置默认 epub。"""
    got = resolve_prefs({}, {})
    assert got["format"] == "epub", got


# ---------------------------------------------------------------------------
# 第三层：真产物 —— 文件种类与落点
# ---------------------------------------------------------------------------


def _session(tmp: Path, *, with_epub: bool = False) -> Session:
    """造一个「清洗已完成」的会话。不真跑清洗，省时间。"""
    from huoban.clean import clean_text

    result = clean_text(SAMPLE, source="假书.txt")
    outdir = tmp / "假书_gui"
    outdir.mkdir(parents=True, exist_ok=True)
    work = tmp / "work_假书"
    work.mkdir(parents=True, exist_ok=True)
    # 真实链路里 report.json 是导入阶段（`_run_import` / `_run_import_epub`）写的；
    # 手工会话也补一份 —— 否则「中间态复制到产物目录」这类用例量不到它。
    (work / "report.json").write_text('{"ok": true}', encoding="utf-8")
    # 源文件要**真实存在**：0.4.0 的「删去原稿」与撞车保护都拿它做判断，
    # 一个不存在的路径会让「删没删」永远变成「本来就没东西可删」。
    src = tmp / "假书.txt"
    src.write_bytes(SAMPLE.encode("utf-8"))
    return Session(source=src, result=result, outdir=outdir, work=work)


def _run_build_with(tmp: Path, meta: dict, *, fake_azw3: bool = True,
                    azw3_error: bool = False):
    """跑一次 `_run_build`，AZW3 那步用假转换（本机不一定有 Calibre）。

    返回 (job, session, 打桩记录)。打桩记录里会留下「被要求转的那个 epub 路径」，
    用来验证「仅出 AZW3 时中间那步 EPUB 落在哪」。
    `azw3_error=True` 让假转换抛错，用来验「有一步失败就不删原稿」。
    """
    import huoban.azw3 as azw3_mod

    calls: list[Path] = []
    real_convert = azw3_mod.convert
    real_avail = azw3_mod.available

    class _Got:
        def __init__(self, path: Path):
            self.path = path
            self.size_bytes = 1234
            self.seconds = 0.1

    def fake_convert(epub_path, out_path, **kw):
        calls.append(Path(epub_path))
        if azw3_error:
            from huoban.azw3 import Azw3Error
            raise Azw3Error("假失败")
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes("假 azw3".encode())
        return _Got(out)

    azw3_mod.convert = fake_convert
    azw3_mod.available = lambda: "假路径" if fake_azw3 else None
    try:
        session = _session(tmp)
        api = Api()
        job = Job(job_id="fmt")
        api._run_build(job, session, meta)
        assert job.error == "", job.error
        return job, session, calls
    finally:
        azw3_mod.convert = real_convert
        azw3_mod.available = real_avail


def _visible_files(outdir: Path) -> list[str]:
    """产物目录里用户看得见的文件（含子目录名，不含顶层目录自身）。"""
    return sorted(p.name for p in outdir.iterdir())


def case_build_epub_only_leaves_one_epub():
    """偏好 epub + 不勾 → 产物目录只有 `书名.epub`。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "只出EPUB", "plugins": None, "format": "epub", "azw3": False},
        )
        names = _visible_files(session.outdir)
        assert names == ["只出EPUB.epub"], names
        assert calls == [], f"没要 AZW3 却调了转换：{calls}"


def case_build_epub_plus_azw3_leaves_two_files():
    """偏好 epub+azw3 → 产物目录有 `.epub` 与 `.azw3` 各一个。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "两个都要", "plugins": None, "format": "epub+azw3"},
        )
        names = _visible_files(session.outdir)
        assert names == ["两个都要.azw3", "两个都要.epub"], names
        assert len(calls) == 1, calls


def case_build_azw3_only_leaves_only_azw3():
    """偏好 azw3 → 产物目录**只有 `.azw3`**，不出现 `.epub`。

    这是条目口径 3 与验收第 4 条的硬要求：`仅出 AZW3 时产物只有 .azw3 一个文件、
    不出 .epub`。用户目录里出现 `.epub` 就是「多给了一个他没要的文件」。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "只出AZW3", "plugins": None, "format": "azw3"},
        )
        names = _visible_files(session.outdir)
        assert names == ["只出AZW3.azw3"], f"仅出 AZW3 时产物目录不对：{names}"
        assert len(calls) == 1, calls


def case_build_azw3_only_keeps_the_step_epub_in_work():
    """仅出 AZW3 时，中间那步 EPUB 必须落在 work 区、且转完就撤走。

    「中间那步 EPUB 不许落到用户看得见的地方」是条目「实现落点」第 4 条。
    做法是拿 work 区里的一个过程名当跳板，转完即走回收站 —— 所以要求两件事：
    转的时候它**在 work 区里**，转完之后**不在 work 区里**（也不在产物目录）。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "跳板", "plugins": None, "format": "azw3"},
        )
        assert len(calls) == 1, calls
        bridge = calls[0]
        # 1) 跳板在被要求转换的那一刻位于 work 区里（可以是 work 下的临时子目录，
        #    但绝不能是产物目录或源文件旁边）
        assert session.work.resolve() in bridge.resolve().parents, (
            bridge, session.work)
        # 2) 转完就不再留着（成品已经是 .azw3，EPUB 只是过程）
        assert not bridge.exists(), f"中间那步 EPUB 没撤走：{bridge}"
        # 3) 产物目录里当然也没有
        assert not (session.outdir / "跳板.epub").exists()


def case_build_azw3_only_still_reports_a_name_and_a_path():
    """仅出 AZW3 时 ⑤ 页要能拿到文件名与「打开这本书」的路径。

    以前 `payload["epub"]` 是唯一的成品指针（界面的「打开这本书」「打开所在目录」
    都取它）。只出 AZW3 时若还指着那个已被撤走的 EPUB，用户点下去就是
    「文件不存在」。所以成品指针必须指向真正留下的那个文件。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "指针", "plugins": None, "format": "azw3"},
        )
        p = job.payload
        assert p["name"] == "指针.azw3", p["name"]
        assert p["stem"] == "指针", p["stem"]
        main_file = Path(p["epub"])
        assert main_file.is_file(), f"成品指针指着不存在的文件：{main_file}"
        assert main_file.suffix == ".azw3", main_file
        assert p["azw3"] and not p["azw3"].get("error"), p["azw3"]


def case_build_epub_still_reports_epub_path():
    """只有 EPUB 时，成品指针仍然是那个 `.epub`（别把老契约改坏）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "老契约", "plugins": None, "format": "epub", "azw3": False},
        )
        p = job.payload
        assert p["name"] == "老契约.epub", p["name"]
        assert Path(p["epub"]).is_file(), p["epub"]
        assert p["azw3"] is None, p["azw3"]


def case_build_epub_plus_azw3_points_the_main_file_at_the_epub():
    """EPUB+AZW3 时成品指针指向 `.epub`（AZW3 是附带，另有 azw3 那一块）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, calls = _run_build_with(
            tmp, {"title": "两个都要", "plugins": None, "format": "epub+azw3"},
        )
        p = job.payload
        assert Path(p["epub"]).name == "两个都要.epub", p["epub"]
        assert p["azw3"]["name"] == "两个都要.azw3", p["azw3"]


def case_format_comes_from_prefs_when_the_book_says_nothing():
    """整条链：④ 页没送 format → 读偏好文件里的那一档。

    这里真的写一份偏好文件（指到临时目录），验证「偏好设了 azw3，
    用户什么都不动、直接付梓 → 只出 AZW3」。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        prefs_path = tmp / "prefs.json"
        prefs_path.write_text(
            json.dumps({"version": 1, "format": "azw3"}, ensure_ascii=False),
            encoding="utf-8",
        )
        old = os.environ.get("HUOBAN_PREFS_PATH")
        os.environ["HUOBAN_PREFS_PATH"] = str(prefs_path)
        try:
            job, session, calls = _run_build_with(
                tmp, {"title": "偏好生效", "plugins": None},
            )
            names = _visible_files(session.outdir)
            assert names == ["偏好生效.azw3"], names
        finally:
            if old is None:
                os.environ.pop("HUOBAN_PREFS_PATH", None)
            else:
                os.environ["HUOBAN_PREFS_PATH"] = old


def case_per_book_format_overrides_prefs_in_the_real_build():
    """单本 > 偏好：偏好 azw3，④ 页单本送 epub → 只出 EPUB。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        prefs_path = tmp / "prefs.json"
        prefs_path.write_text(
            json.dumps({"version": 1, "format": "azw3"}, ensure_ascii=False),
            encoding="utf-8",
        )
        old = os.environ.get("HUOBAN_PREFS_PATH")
        os.environ["HUOBAN_PREFS_PATH"] = str(prefs_path)
        try:
            job, session, calls = _run_build_with(
                tmp,
                {"title": "单本优先", "plugins": None, "format": "epub", "azw3": False},
            )
            names = _visible_files(session.outdir)
            assert names == ["单本优先.epub"], names
        finally:
            if old is None:
                os.environ.pop("HUOBAN_PREFS_PATH", None)
            else:
                os.environ["HUOBAN_PREFS_PATH"] = old


def case_azw3_failure_in_azw3_only_mode_is_reported_not_silent():
    """仅出 AZW3 且转换失败 → 必须报出来，不许静默返回一个空目录。

    这一档没有 EPUB 兜底（条目：不设"转换失败保留 EPUB 兜底"这种设计），
    所以失败时产物目录本来就是空的；但**不能悄悄当成成功**。
    走真实的 `_spawn` 路径验（界面看到的就是这条路）。
    """
    import huoban.azw3 as azw3_mod

    real_convert = azw3_mod.convert
    real_avail = azw3_mod.available

    def boom(*a, **kw):
        raise azw3_mod.Azw3Error("假失败")

    azw3_mod.convert = boom
    azw3_mod.available = lambda: "假路径"
    try:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            session = _session(tmp)
            api = Api()
            job = api._new_job("build")
            payload = {"title": "失败", "plugins": None, "format": "azw3"}
            api._spawn(job, lambda: api._run_build(job, session, payload))
            job.thread.join(timeout=120)
            assert job.done, "打包没跑完"
            # 失败必须变成一条人话错误，而不是 payload 里一个空目录
            assert job.error, "仅出 AZW3 转换失败却当成成功了"
            assert "AZW3" in job.error and "假失败" in job.error, job.error
            assert job.error_title == "打包失败", job.error_title
            assert job.payload is None, job.payload
            names = _visible_files(session.outdir)
            assert "失败.epub" not in names, f"失败时不该留下 EPUB：{names}"
            assert "失败.azw3" not in names, f"失败时不该留下半个 AZW3：{names}"
            # 跳板也不许留在 work 区
            assert not (session.work / "step.epub").exists(), "跳板 EPUB 没撤走"
    finally:
        azw3_mod.convert = real_convert
        azw3_mod.available = real_avail


# ---------------------------------------------------------------------------
# ④ 页「内嵌字体」：没表态（None）→ 用偏好；碰过（True/False）→ 覆盖这一本
# ---------------------------------------------------------------------------


def _set_fonts(value) -> None:
    """把 `fonts` 写进测试专用偏好文件（其余项缺省 = 走内置默认）。"""
    p = _prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": 1, "fonts": value}), encoding="utf-8")


def _run_build_spying_fonts(tmp: Path, meta: dict) -> bool:
    """跑一次构建，返回 `write_epub` 实际收到的 `fonts` 实参。

    打桩只记录实参、照常调真实现 —— 不依赖本机有没有 OFL 字体（字体装不上时
    包会降级，但「按哪一档做的」这个布尔永远是确定的）。
    """
    import huoban.epub as epub_mod

    seen: list[bool] = []
    real = epub_mod.write_epub

    def spy(book, to, **kw):
        seen.append(bool(kw.get("fonts")))
        return real(book, to, **kw)

    epub_mod.write_epub = spy
    try:
        job, session, _ = _run_build_with(tmp, meta)
    finally:
        epub_mod.write_epub = real
    assert len(seen) == 1, f"write_epub 被调了 {len(seen)} 次"
    return seen[0]


def case_fonts_untouched_uses_prefs_in_the_real_build():
    """④ 页没表态（fonts=None）→ 打包按偏好页那一档（false = 不嵌）。

    这条钉的是「界面没表态」与「明确取消」必须分开：界面把 null 一路送到
    `prefs.resolve()`，坏在中间任何一处把 None 当 False（或反过来当 True），
    偏好页那一项就又白设了。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_fonts(False)
        got = _run_build_spying_fonts(
            tmp, {"title": "不碰", "plugins": None, "format": "epub", "fonts": None},
        )
        assert got is False, f"④ 页没表态却没用偏好（字体被塞进去了）：{got}"


def case_fonts_touched_overrides_prefs_in_the_real_build():
    """④ 页碰过（fonts=True）→ 覆盖偏好页的 false，这一本要嵌。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_fonts(False)
        got = _run_build_spying_fonts(
            tmp, {"title": "碰过", "plugins": None, "format": "epub", "fonts": True},
        )
        assert got is True, f"④ 页碰过却被偏好压住了：{got}"


# ---------------------------------------------------------------------------
# 删去原稿：成品全部落盘之后才动原文件，且只按偏好那一条授权
# ---------------------------------------------------------------------------


def _prefs_path() -> Path:
    return Path(os.environ["HUOBAN_PREFS_PATH"])


def _set_delete_source(value) -> None:
    """把 `delete_source` **原样**写进测试专用偏好文件 —— 坏值也要能写进去。

    `_SANDBOX`（文件头设的 HUOBAN_PREFS_PATH）保证碰不到用户真实的偏好文件。
    """
    p = _prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": 1, "delete_source": value}), encoding="utf-8")


def case_delete_source_checked_moves_the_source_into_the_recycle_bin():
    """偏好勾上删原稿 → 打包成功后原稿不在原处（送进回收站）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_delete_source(True)
        job, session, _ = _run_build_with(
            tmp, {"title": "删原稿", "plugins": None, "format": "epub"},
        )
        assert job.payload.get("source_deleted") is True, job.payload
        assert not session.source.exists(), f"原稿还在原处：{session.source}"
        assert _visible_files(session.outdir) == ["删原稿.epub"]


def case_delete_source_unchecked_leaves_the_source_alone():
    """偏好没勾 → 原稿一动不动。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_delete_source(False)
        job, session, _ = _run_build_with(
            tmp, {"title": "不删", "plugins": None, "format": "epub"},
        )
        assert job.payload.get("source_deleted") is False, job.payload
        assert session.source.exists(), "没授权却把原稿删了"


def case_delete_source_bad_value_means_do_not_delete():
    """坏值（字符串 "true"）一律当「不删」—— 危险项永远站「不做」那一边。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_delete_source("true")
        job, session, _ = _run_build_with(
            tmp, {"title": "坏值", "plugins": None, "format": "epub"},
        )
        assert job.payload.get("source_deleted") is False, job.payload
        assert session.source.exists(), "坏值被当成 True，原稿被删了"


def case_delete_source_waits_until_azw3_also_succeeds():
    """两个都要、AZW3 那步失败 → 原稿必须还在（任何一步失败都不删）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_delete_source(True)
        job, session, _ = _run_build_with(
            tmp,
            {"title": "两步", "plugins": None, "format": "epub+azw3"},
            azw3_error=True,
        )
        assert job.payload["azw3"]["error"], job.payload
        assert job.payload.get("source_deleted") is False, job.payload
        assert session.source.exists(), "AZW3 失败了却把原稿删了"


def case_delete_source_never_runs_when_the_epub_write_fails():
    """EPUB 写不出来 → 原稿必须还在（成品都没成）。"""
    import huoban.epub as epub_mod

    real = epub_mod.write_epub

    def boom(*_a, **_kw):
        raise RuntimeError("假写入失败")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_delete_source(True)
        session = _session(tmp)
        api = Api()
        job = Job(job_id="fmt")
        epub_mod.write_epub = boom
        try:
            try:
                api._run_build(
                    job, session,
                    {"title": "写坏", "plugins": None, "format": "epub"},
                )
            except Exception:
                pass
            else:
                raise AssertionError("EPUB 写失败却没抛异常")
        finally:
            epub_mod.write_epub = real
        assert session.source.exists(), "EPUB 都没写出来，原稿却被删了"
    # 危险项别留给后面的用例（它们共用同一份测试偏好文件）。
    _set_delete_source(False)


# ---------------------------------------------------------------------------
# 「只留成书」：勾上 → 中间态只在 work 区；没勾 → 再复制一份到产物目录
# ---------------------------------------------------------------------------


def _set_single_file(value) -> None:
    """把 `single_file` 写进测试专用偏好文件（其余项缺省 = 走内置默认）。

    与 `_set_delete_source` 同一套：整份覆写，每条用例自己负责要验的那一项。
    """
    p = _prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": 1, "single_file": value}), encoding="utf-8")


def case_single_file_on_leaves_only_the_product_in_the_outdir():
    """勾上（2026-11-27 起的新默认）：产物目录只有成品。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_single_file(True)
        job, session, _ = _run_build_with(
            tmp, {"title": "只留成书", "plugins": None, "format": "epub"},
        )
        names = _visible_files(session.outdir)
        assert names == ["只留成书.epub"], f"勾上时产物目录不止成品：{names}"


def case_single_file_on_keeps_the_intermediates_in_work():
    """勾上：中间态仍在 work 区（只是用户看不见，不是丢掉）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_single_file(True)
        job, session, _ = _run_build_with(
            tmp, {"title": "中间态", "plugins": None, "format": "epub"},
        )
        for name in ("book.json", "report.json"):
            assert (session.work / name).is_file(), (
                f"勾上时 work 区少了 {name}：{_visible_files(session.work)}")


def case_single_file_off_publishes_intermediates_to_the_outdir():
    """没勾：产物目录里成品和中间文件都在（用户就是要看着它们）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_single_file(False)
        job, session, _ = _run_build_with(
            tmp, {"title": "没勾", "plugins": None, "format": "epub"},
        )
        names = _visible_files(session.outdir)
        assert names == sorted(["没勾.epub", "book.json", "report.json"]), (
            f"没勾时产物目录里应有三样：{names}")


def case_single_file_off_also_keeps_the_authoritative_copy_in_work():
    """没勾：work 区里也有一份 —— 那份才是权威副本（重跑/归属/报告都读它）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_single_file(False)
        job, session, _ = _run_build_with(
            tmp, {"title": "权威", "plugins": None, "format": "epub"},
        )
        for name in ("book.json", "report.json"):
            assert (session.work / name).is_file(), (
                f"没勾时 work 区少了权威副本 {name}：{_visible_files(session.work)}")


def case_single_file_off_never_clears_old_intermediates_from_the_outdir():
    """没勾：产物目录里原有的中间文件一个都不许被清走。

    这是本批最容易回归的一条 —— 清理段原先无条件执行，改开关时很容易忘了
    加判断，用户一眼看到"我要留的中间文件被程序清了"。除了「还在」，
    还钉住「旧的 cover.png / images 没被回收」与「用户自己的文件没被动」。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_single_file(False)
        session = _session(tmp)
        outdir = session.outdir
        (outdir / "cover.png").write_bytes(b"old-cover")
        (outdir / "images").mkdir(exist_ok=True)
        (outdir / "用户自己的笔记.txt").write_text("别动我", encoding="utf-8")
        api = Api()
        job = Job(job_id="sf-legacy")
        api._run_build(
            job, session, {"title": "没勾旧残留", "plugins": None, "format": "epub"},
        )
        assert job.error == "", job.error
        names = _visible_files(outdir)
        assert "cover.png" in names, f"没勾却清走了旧 cover.png：{names}"
        assert "images" in names, f"没勾却清走了旧 images：{names}"
        assert "用户自己的笔记.txt" in names, f"动了用户自己的文件：{names}"
        assert "book.json" in names and "没勾旧残留.epub" in names, names


def case_single_file_off_ownership_and_report_come_from_the_work_copy():
    """没勾：产物目录那份是复制品，归属判断与报告复查都读 work 那份。

    做法：构建一趟，把产物目录那份 book.json 的 source 改成"别人的书"
    （模拟用户改过），归属判断必须仍认这本 —— 证明它读的是 work 区的
    认领记录，不是产物目录里那份复制品。
    """
    from gui import workdir as wd
    from gui.api import _dir_owner, _samefile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _set_single_file(False)
        job, session, _ = _run_build_with(
            tmp, {"title": "归属", "plugins": None, "format": "epub"},
        )
        outdir = session.outdir
        assert (outdir / "book.json").is_file(), _visible_files(outdir)
        # 手工会话没走导入流程，认领记录要自己补（真实链路里由导入写）。
        assert wd.write_claim(session.source, outdir)
        data = json.loads((outdir / "book.json").read_text(encoding="utf-8"))
        data["source"] = str(tmp / "别人的书.txt")
        (outdir / "book.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
        owner = _dir_owner(outdir)
        # 归属记录是 work 区那份 claim（规范化路径）；用同一套 samefile 判定，
        # 不比字面 —— resolve 出来的长名/短名形式常常不一样。
        assert owner, f"归属判断没认出来：{owner}"
        assert _samefile(Path(owner), session.source), (owner, session.source)
        assert "别人的书" not in owner, f"读了产物目录里那份复制品：{owner}"
        # 报告复查按 payload 给的路径走，那份在 work 区。
        assert Path(job.payload["report_path"]).resolve() == (
            session.work / "report.json").resolve(), job.payload["report_path"]

    # 别把「没勾」留给后面的用例（它们共用同一份测试偏好文件）。
    _set_single_file(True)


# ---------------------------------------------------------------------------
# 同名覆盖：两段式确认（撞原稿 / 撞旧产物）+「先写临时名再换名」
# ---------------------------------------------------------------------------


def _build_once(session: Session, meta: dict) -> Job:
    """跑一趟 `_run_build`，等它自己结束。异常照常往外抛，用例自己接。"""
    api = Api()
    job = Job(job_id="conflict")
    api._run_build(job, session, meta)
    return job


def _same_dir_session(tmp: Path, source_name: str = "同书.epub") -> Session:
    """源文件与产物目录在同一层的会话：让「目标 == 源文件」这种撞法真的能发生。"""
    session = _session(tmp)
    src = tmp / source_name
    src.write_bytes(b"old source bytes")
    session.source = src
    session.outdir = tmp
    return session


def case_conflict_with_source_asks_first_and_writes_nothing():
    """撞原稿：第一趟只回「需要确认」，原稿一个字节都不动、中间态也不写。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _same_dir_session(tmp)
        job = _build_once(session, {"title": "同书", "format": "epub"})
        assert job.payload and job.payload.get("needs_confirm") is True, job.payload
        c = job.payload["conflict"]
        assert c["kind"] == "source", c
        assert c["name"] == "同书.epub", c
        assert session.source.read_bytes() == b"old source bytes", "冲突时动了原稿"
        # 中间态也不许写：book.json / cover.png 都在 work 区
        assert not (session.work / "book.json").exists(), "冲突时写了 book.json"
        assert not list(session.work.glob("cover*.png")), "冲突时画了封面"


def case_conflict_with_old_product_uses_the_product_kind():
    """撞旧产物：kind 是 product，文案交给界面按 kind 分支。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _session(tmp)
        old = session.outdir / "旧产物.epub"
        old.write_bytes(b"old product bytes")
        job = _build_once(session, {"title": "旧产物", "format": "epub"})
        assert job.payload.get("needs_confirm") is True, job.payload
        assert job.payload["conflict"]["kind"] == "product", job.payload
        assert old.read_bytes() == b"old product bytes", "问之前动了旧产物"


def case_confirmed_overwrite_replaces_the_old_product():
    """确认后：旧产物进回收站，原名上是新书。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _session(tmp)
        target = session.outdir / "换掉.epub"
        target.write_bytes(b"old product bytes")
        first = _build_once(session, {"title": "换掉", "format": "epub"})
        assert first.payload.get("needs_confirm") is True
        second = _build_once(
            session, {"title": "换掉", "format": "epub", "confirm_overwrite": True},
        )
        assert second.payload.get("needs_confirm") is None, second.payload
        assert target.exists(), "确认后没有产物"
        assert target.read_bytes()[:2] == b"PK", "产物不是 EPUB"
        assert target.read_bytes() != b"old product bytes", "旧产物没被换掉"


def case_failed_write_keeps_the_old_file():
    """**变异要抓的那条**：新文件没写成功，旧文件必须一动不动。

    做法是打桩让 write_epub 写了一半就抛 —— 如果实现是「先回收站再写」，
    旧文件此刻已经没了，这条必红。
    """
    import huoban.epub as epub_mod

    real = epub_mod.write_epub
    called: list[Path] = []

    def boom(book, path, **kw):
        called.append(Path(path))
        Path(path).write_bytes(b"half")
        raise RuntimeError("假写入失败")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _session(tmp)
        old = session.outdir / "会失败.epub"
        old.write_bytes(b"old product bytes")
        epub_mod.write_epub = boom
        try:
            try:
                _build_once(
                    session,
                    {"title": "会失败", "format": "epub", "confirm_overwrite": True},
                )
            except Exception:
                pass
        finally:
            epub_mod.write_epub = real
        assert old.read_bytes() == b"old product bytes", "写失败时旧文件被动了"
        assert called, "没有调 write_epub"
        assert called[0] != old, f"没有先写临时名，直接写了正式名：{called[0]}"
        assert called[0].parent == old.parent, "临时名不在同一目录"
        leftovers = list(session.outdir.glob(".*.part-*"))
        assert not leftovers, f"失败后临时件没清掉：{leftovers}"


def case_confirmed_overwrite_of_source_never_deletes_the_new_book():
    """撞原稿（已授权覆盖）后：原稿进回收站，但新书**不能**被「删去原稿」再删一次。

    2026-11-30 起：偏好勾了「删去原稿」时，撞原稿**不再弹窗**（已授权），
    所以第一趟直接出书；第二趟用 `confirm_overwrite=True` 显式走确认分支，
    验「新书不会再被删稿逻辑回收一次」。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _same_dir_session(tmp)
        _set_delete_source(True)   # 就算偏好也勾了删除，新书也得活着
        try:
            first = _build_once(session, {"title": "同书", "format": "epub"})
            assert first.payload.get("needs_confirm") is None, first.payload
            assert session.source.read_bytes()[:2] == b"PK", "第一趟没出书"
            second = _build_once(
                session, {"title": "同书", "format": "epub", "confirm_overwrite": True},
            )
        finally:
            _set_delete_source(False)
        assert second.error == "", second.error
        assert session.source.exists(), "原稿路径上应该有一本新书"
        assert session.source.read_bytes()[:2] == b"PK", "原稿路径上不是新书（被再删了一次？）"
        assert second.payload.get("source_deleted") is True


def case_part_name_is_beside_the_target_and_never_the_target():
    """临时名的三条硬要求：同目录、不撞正式名、后缀不变。"""
    from gui.api import _part_path

    target = Path(r"D:\书\甲.epub")
    part = _part_path(target)
    assert part.parent == target.parent, part.parent
    assert part != target, part
    assert part.suffix == ".epub", part.suffix
    assert part.name.startswith("."), part.name
    assert _part_path(target) != part, "两次给的临时名一样"


def case_confirm_flag_without_conflict_is_harmless():
    """没有冲突时带 confirm_overwrite 也照常写（用户重复点 / 竞态）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        job, session, _ = _run_build_with(
            tmp, {"title": "无冲突", "format": "epub", "confirm_overwrite": True},
        )
        assert job.payload.get("needs_confirm") is None, job.payload
        assert (session.outdir / "无冲突.epub").exists()


# ---------------------------------------------------------------------------


def case_build_epub_answers_the_conflict_synchronously():
    """撞同名时 `build_epub` 当场回 needs_confirm：不起 worker、一个字节都不写。

    2026-11-29 开发者定：界面点完「付梓」要还留在 ④ 页弹窗，用户确认了才切处理页。
    如果等 worker 起来、轮询拿到 needs_confirm 再弹，背景早就是处理页 —— 那正是
    「先闪一下处理页再弹窗」。所以预检必须在这一层、同步做；`_run_build` 里那道
    闸留着是写盘前的竞态兜底（不归这条用例管）。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        session = _session(tmp)
        old = session.outdir / "当场回.epub"
        old.write_bytes(b"old product bytes")

        api = Api()
        with api._lock:
            api._sessions["s1"] = session

        res = api.build_epub("s1", {"title": "当场回", "format": "epub"})
        assert res.get("needs_confirm") is True, res
        assert (res.get("conflict") or {}).get("kind") == "product", res
        assert not res.get("job_id"), res
        assert old.read_bytes() == b"old product bytes", "问之前动了旧产物"
        assert not [j for j in api._jobs.values() if j.stage == "build"], "撞车还起了 worker"

        # 带 confirm_overwrite 就不再问，直接起 worker。worker 打桩，只验「起了没有」，
        # 不让它在临时目录被清掉之后乱跑。
        spawned: list[str] = []
        api._spawn = lambda job, fn: spawned.append(job.job_id)  # type: ignore[assignment]
        res2 = api.build_epub(
            "s1", {"title": "当场回", "format": "epub", "confirm_overwrite": True},
        )
        assert res2.get("job_id"), res2
        assert spawned == [res2["job_id"]], f"确认之后没起 worker：{spawned}"

        # 没冲突时同样直接回 job_id —— 界面凭它才知道该进忙态。
        # 上面的 `_spawn` 是打桩（没有真 worker 去收尾），R4-01 起 Session 的
        # 阶段由 worker 的 finally 收回 idle；这里手动还原，只继续验 build_epub
        # 的正常路径，不是放行并发第二次 build。
        session.state = "idle"
        api2 = Api()
        with api2._lock:
            api2._sessions["s2"] = session
        spawned2: list[str] = []
        api2._spawn = lambda job, fn: spawned2.append(job.job_id)  # type: ignore[assignment]
        res3 = api2.build_epub("s2", {"title": "没撞", "format": "epub"})
        assert res3.get("job_id"), res3
        assert spawned2 == [res3["job_id"]], f"正常路径没起 worker：{spawned2}"


_CASES = [
    case_rule_epub_without_tick_makes_only_epub,
    case_rule_epub_with_tick_makes_epub_and_azw3,
    case_rule_epub_plus_azw3_defaults_to_ticked,
    case_rule_epub_plus_azw3_unticked_makes_only_epub,
    case_rule_azw3_only_ignores_untick_and_never_makes_epub,
    case_plan_never_produces_nothing,
    case_bad_format_falls_back_to_epub,
    case_tick_only_means_extra_azw3_not_format,
    case_ui_now_sends_the_real_tick_and_prefs_survive_the_trip,
    case_app_info_ships_the_tick_state_and_never_disables_it,
    case_locked_is_about_settings_not_about_the_machines_ability,
    case_the_rule_lives_in_exactly_one_place,
    case_prefs_azw3_survives_a_book_that_says_nothing_about_format,
    case_per_book_format_wins_over_prefs,
    case_defaults_when_nobody_speaks,
    case_build_epub_only_leaves_one_epub,
    case_build_epub_plus_azw3_leaves_two_files,
    case_build_azw3_only_leaves_only_azw3,
    case_build_azw3_only_keeps_the_step_epub_in_work,
    case_build_azw3_only_still_reports_a_name_and_a_path,
    case_build_epub_still_reports_epub_path,
    case_build_epub_plus_azw3_points_the_main_file_at_the_epub,
    case_format_comes_from_prefs_when_the_book_says_nothing,
    case_per_book_format_overrides_prefs_in_the_real_build,
    # ④ 页内嵌字体：None = 没表态（用偏好），True/False = 覆盖这一本
    case_fonts_untouched_uses_prefs_in_the_real_build,
    case_fonts_touched_overrides_prefs_in_the_real_build,
    case_azw3_failure_in_azw3_only_mode_is_reported_not_silent,
    case_delete_source_checked_moves_the_source_into_the_recycle_bin,
    case_delete_source_unchecked_leaves_the_source_alone,
    case_delete_source_bad_value_means_do_not_delete,
    case_delete_source_waits_until_azw3_also_succeeds,
    case_delete_source_never_runs_when_the_epub_write_fails,
    # 「只留成书」：勾上 → 只在 work；没勾 → 再复制一份到产物目录
    case_single_file_on_leaves_only_the_product_in_the_outdir,
    case_single_file_on_keeps_the_intermediates_in_work,
    case_single_file_off_publishes_intermediates_to_the_outdir,
    case_single_file_off_also_keeps_the_authoritative_copy_in_work,
    case_single_file_off_never_clears_old_intermediates_from_the_outdir,
    case_single_file_off_ownership_and_report_come_from_the_work_copy,
    # 第二批：同名覆盖（两段式确认 + 先写临时名）
    case_conflict_with_source_asks_first_and_writes_nothing,
    case_conflict_with_old_product_uses_the_product_kind,
    case_confirmed_overwrite_replaces_the_old_product,
    case_failed_write_keeps_the_old_file,
    case_confirmed_overwrite_of_source_never_deletes_the_new_book,
    case_part_name_is_beside_the_target_and_never_the_target,
    case_confirm_flag_without_conflict_is_harmless,
    # 2026-11-29：撞车要在 build_epub 这一层同步回答（界面不许先闪处理页）
    case_build_epub_answers_the_conflict_synchronously,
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
