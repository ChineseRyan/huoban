"""用户偏好的持久化层：读、写、取值优先级。

**这一层只做数据**：没有界面、不碰 azw3，也不 print —— 界面与打包各自来取。

落点与容错口径来自 todo/0.4.0.md 的「实现落点」第 1 条与
docs/notes/prefs-page-plan.md 的「存储与容错」一节：

- 存 `%LOCALAPPDATA%\\huoban\\prefs.json`。**不写程序目录**（安装版在 Program Files
  下没有写权限），也不写产物 `_gui` 目录（那是每本书的，偏好是全局的）。
- **读失败逐项回内置默认**，绝不抛异常、绝不挡启动：文件不存在、JSON 坏了、
  键缺失、类型不对，都按「这一项没设」处理。
- **写失败静默降级**：`save()` 返回 False，本次运行的值仍由调用方持有并生效，
  界面给一句极轻提示即可，**不弹错误页**。
- 文件带 `version`；**不认识的键忽略而不是报错**，而且 `save()` 会**保留**
  别人（更新版本）写进去的键，不把将来的设置抹掉。
- 危险项 `delete_source`：**除了 JSON `true`，一律当「不删」**。危险项永远站
  「不做」那一边。
- 取值优先级只有一处实现：`resolve()` —— **单本 > 偏好 > 内置默认**。
  别处不许自行解释这套优先级。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

import platform_layer
from huoban.writes import WriteConflict, file_lock

# 进程内写锁：偏好的读—改—写必须当成一个整体。两个 JS 调用同时改不同的键时，
# 各读各的旧值再各写整份，后写的那份会把另一个键盖回旧值 —— 两边都回 ok:true，
# 用户下次启动却发现一个选项自己变回去了（R4-02）。
# 用 RLock 而不是 Lock：`patch()` 持锁时会调用 `save()`，将来 save 若也加锁不致命。
_WRITE_LOCK = threading.RLock()

# 偏好文件格式版本。加项/改语义时 +1；读取时不做版本校验（见 _read_raw），
# 老版本读到新文件也只会"忽略不认识的键"，不会崩。
VERSION = 1

# 输出格式的合法取值。三档：只 EPUB / EPUB+AZW3 / 仅 AZW3。
# 「仅出 AZW3」时产物只有 .azw3 一个文件、不出 .epub（todo/0.4.0.md 口径 3）。
FORMATS = ("epub", "epub+azw3", "azw3")

# 主题三档：跟随系统 / 固定浅色 / 固定深色。
THEMES = ("system", "light", "dark")

# 内置默认值。原有五项对应 todo/0.4.0.md；theme 是界面三态。
# delete_source=False：危险项默认不勾（只在产物成功后、按用户明确授权才动原文件）。
# outdir=""：不填就走源文件同目录下的 `<书名>_gui\`（现状）。
# fonts=True：默认内嵌字体；来自偏好页设置；付梓时直接读偏好值传给 build_epub。
# single_file=True：**只留成书**默认开（2026-11-27 开发者定语义）。勾上时中间文件
#   （book.json / report.json / 封面封底 / images）只在 `%LOCALAPPDATA%\huoban\work\`
#   里，产物目录只剩成品；没勾才复制一份到产物目录给用户看着 —— work 那份始终是
#   权威副本，重跑复用 / 归属判断 / 报告复查都读它。
#   **只对没表过态的用户生效**：老用户的 prefs.json 里若已写了 `single_file: false`
#   （他自己点过），读出来仍是 false，绝不被新默认顶开。
DEFAULTS: dict = {
    "delete_source": False,
    "outdir": "",
    "format": "epub",
    "fonts": True,
    "single_file": True,
    "theme": "system",
}


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------


def default_path() -> Path:
    """偏好的默认落点：`%LOCALAPPDATA%\\huoban\\prefs.json`。

    为什么读环境变量而不是用 `Path.home()` 拼：Windows 上 LOCALAPPDATA 才是
    「每用户、可写、不进漫游」的那一个；仓库里 gui/cover.py 找用户字体时也这么取。
    环境变量缺失（非 Windows / 精简环境）时退回 `~/.huoban/prefs.json` ——
    偏好层绝不能因为找不到路径就挡启动。

    `HUOBAN_PREFS_PATH` 可以整份换掉落点，与 gui/workdir.py 的 `HUOBAN_WORK_ROOT`
    同一口径：**给测试隔离用**，顺带留个"便携模式"的口子。测试绝不能往用户真实的
    `%LOCALAPPDATA%\\huoban\\prefs.json` 里写东西。
    """
    override = os.environ.get("HUOBAN_PREFS_PATH")
    if override:
        return Path(override)
    local = platform_layer.local_app_data()
    if local is not None:
        return local / "huoban" / "prefs.json"
    return Path.home() / ".huoban" / "prefs.json"


# ---------------------------------------------------------------------------
# 校验：每个值的"什么算有效"都只定义一次
# ---------------------------------------------------------------------------


def _as_bool(value, default: bool) -> bool:
    """只认真正的布尔。字符串 "yes"/数字 1 一类一律当"没设"（回 default）。

    为什么这么严：`delete_source` 是危险项，`1` 或 `"true"` 被宽松地认成 True
    就可能删掉原稿 —— 宁可当没设。
    """
    return value if isinstance(value, bool) else default


def _as_outdir(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_format(value) -> str:
    return value if isinstance(value, str) and value in FORMATS else DEFAULTS["format"]


def _as_theme(value, default: str) -> str:
    return value if isinstance(value, str) and value in THEMES else default


def _clean(raw: dict, base: dict | None = None) -> dict:
    """把一份原始字典清理成"有效的五项"。

    `base` 是基底（内置默认，或上一层的偏好）：某一项在 raw 里缺失/取值不合法时
    就用 base 里那一项。**逐项处理**，不是整份丢弃 —— 坏了一项不该连累其它项。

    逐项口径（每一条都只在这里定义一次）：
      · 布尔项：只认真正的 `True`/`False`；别的一律算「没表态」→ 用 base。
      · `outdir`：只认非空字符串；空串/别的类型算「没表态」→ 用 base
        （所以单本把目录清空 = 跟偏好走，正是「不填就用上一层」的意思）。
      · `format`：只认 FORMATS 三档之一；别的一律算「没表态」→ 用 base。
    """
    base = dict(DEFAULTS if base is None else base)
    raw_out = raw.get("outdir")
    raw_fmt = raw.get("format")
    out_dir = _as_outdir(raw_out)
    # 非法格式要退回 **base**（上一层），不是退回内置默认 —— 否则单本给了个坏值
    # 就会把用户在偏好里选的 azw3 顶掉。
    fmt = raw_fmt if isinstance(raw_fmt, str) and raw_fmt in FORMATS else base["format"]
    return {
        "delete_source": _as_bool(raw.get("delete_source"), base["delete_source"]),
        "outdir": out_dir or base["outdir"],
        "format": fmt,
        "fonts": _as_bool(raw.get("fonts"), base["fonts"]),
        "single_file": _as_bool(raw.get("single_file"), base["single_file"]),
        "theme": _as_theme(raw.get("theme"), base["theme"]),
    }


# ---------------------------------------------------------------------------
# 读
# ---------------------------------------------------------------------------


def _read_raw(path: Path) -> dict:
    """读成原始字典；任何失败都返回空字典（= 整份当没设）。

    这里**故意不区分**"文件不存在"和"文件坏了"：对调用方来说两者都是
    「没有可用的偏好」，区别只在要不要把坏文件备份/报错 —— 那不属于偏好层，
    而偏好层的第一原则是「配置坏了程序照常能用」。
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def load(path: Path | str | None = None) -> dict:
    """读偏好，返回**完整的五项**（缺的/坏的都回内置默认）。

    绝不抛异常、绝不挡启动。`path` 只是给测试与将来的"便携模式"留的口子，
    正常调用不传，走 `default_path()`。
    """
    p = Path(path) if path is not None else default_path()
    raw = _read_raw(p)
    if not raw:
        return dict(DEFAULTS)
    return _clean(raw, DEFAULTS)


# ---------------------------------------------------------------------------
# 写
# ---------------------------------------------------------------------------


def save(prefs: dict, path: Path | str | None = None) -> bool:
    """把偏好写回磁盘。**返回 True=写成功，False=没写成功**（调用方据此提示）。

    三条要点：
    1. **写失败不抛异常**：调用方拿到 False 就够了 —— 本次运行的值还在内存里、
       照常生效，界面只需给一句极轻提示。抛异常会把"存不下"升级成"整次操作失败"，
       那是本末倒置。
    2. **保留不认识的键**：先把现有文件读出来，只覆盖我们认识的五项与 version，
       其余原样留着。否则老版本一改偏好，新版本写过的设置就没了。
    3. **原子落盘**：写同目录临时文件再 `os.replace` 改名。中途崩了也不会留下
       半截 JSON 让下次读到一片默认。
    """
    p = Path(path) if path is not None else default_path()
    # 先读出已有内容，保住不认识的键（坏文件读成 {}，不影响后面写）
    existing = _read_raw(p)
    merged = dict(existing)
    merged.update(_clean(prefs, DEFAULTS))
    merged["version"] = VERSION

    tmp_name = None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".prefs-", suffix=".tmp", dir=str(p.parent),
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(merged, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        # Windows: os.replace fails while a concurrent reader still has prefs.json
        # open. That reader is short-lived (load/app_info), so retry briefly before
        # using the existing silent-degrade path. Persistent failure still returns False.
        for attempt in range(5):
            try:
                os.replace(tmp_name, p)
                return True
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    except (OSError, ValueError, TypeError):
        # 静默降级：调用方拿到 False，本次运行照旧用内存里的值。
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        return False


def patch(changes: dict, path: Path | str | None = None) -> tuple[bool, dict]:
    """只改 `changes` 里给出的键，返回 `(写成功没, 完整五项)`。

    为什么不能沿用「调用方 load → 改一个键 → save 整份」：两次并发 save 各带
    自己读到的旧值，后写的那次会把另一个键盖回去。读—改—写在这里**同一把锁内**
    完成，且只合并 `DEFAULTS` 认识的键（不认识的键由 `save()` 原样保留）。

    返回值是 `(ok, shown)`：`ok=False` 时 shown 是内存里清理过的值（本次运行仍
    生效），调用方不需要再读一次盘 —— 再读一次反而会撞上另一个线程的原子替换。
    """
    p = Path(path) if path is not None else default_path()
    current = load(p)
    try:
        with _WRITE_LOCK, file_lock(p):
            # 锁内以磁盘最新版本为基底，只合并本次明确变化的键。这样两个进程
            # 可以同时完成初次读取，但后提交者不会把先提交者的改动覆盖掉。
            latest = load(p)
            for key in DEFAULTS:
                if key in changes:
                    latest[key] = changes[key]
            ok = save(latest, p)
            return ok, (load(p) if ok else _clean(latest, DEFAULTS))
    except (OSError, WriteConflict):
        return False, _clean(current, DEFAULTS)


# ---------------------------------------------------------------------------
# 取值优先级：单本 > 偏好 > 内置默认
# ---------------------------------------------------------------------------


def resolve(per_book: dict | None = None, prefs: dict | None = None) -> dict:
    """算出这一本书**实际生效**的五项。

    优先级写死在这里，**别处不许再写一遍**：
        单本（per_book，界面传来的本次覆盖）> 偏好（prefs，全局默认）> 内置默认。

    「没表态」的表达方式：
      · 键不出现，或值为 `None` —— 两种情况都算这一层没说话；
      · 给了但类型不合法 —— 也算没说话（不许拿坏值覆盖下一层，尤其危险项）。

    返回的永远是完整五项，调用方不用再判空。
    """
    book = per_book or {}
    base = dict(DEFAULTS)
    if prefs:
        base = _clean(prefs, base)
    # 单本那一层：只把"确实表了态"的键挑出来，再按 base 清理一遍
    spoke = {k: v for k, v in book.items() if k in DEFAULTS and v is not None}
    return _clean(spoke, base)


# ---------------------------------------------------------------------------
# 输出格式：偏好 format × ④ 页那个勾 → 实际产物
# ---------------------------------------------------------------------------


def outputs_for(fmt: str, azw3_checked: bool | None = None) -> tuple[str, ...]:
    """算出这次实际要产哪些文件（开发者 2026-11-26 定，甲方案）。

    分工写死：**④ 页那个勾只表达「这次要不要多出 AZW3」，不承担选格式的职责**；
    「只出 AZW3」只能在偏好页设。所以五档：

        format="epub"      + 不勾 → 只有 epub
        format="epub"      + 勾上 → epub + azw3
        format="epub+azw3" + 勾上 → epub + azw3
        format="epub+azw3" + 取消 → 只有 epub
        format="azw3"      +  ——  → 只有 azw3（勾被锁死，见 azw3_checkbox）

    **`azw3_checked=None` 表示「界面还没表态」**（比如 ④ 页还没按新设计接上），
    这时按偏好算：偏好 `epub+azw3` 就当勾上，偏好 `epub` 就不勾。
    若把 None 当 False，用户明明在偏好里选了「两个都要」，④ 页什么都不动
    却只拿到 EPUB —— 偏好形同虚设。这条是 `tests/test_format.py` 与
    `tests/test_prefs.py` 共同钉住的。

    返回顺序固定（epub 在前），调用方按它依次产出。
    """
    f = _as_format(fmt)
    if f == "azw3":
        # 仅出 AZW3：绝不落 epub（中间那步 EPUB 不落给用户看）。
        # 这一档**无视那个勾**：取消就等于什么都不出，所以界面即使送来 False
        # （还没按新设计禁用那个勾）也必须按"要 AZW3"算。
        return ("azw3",)
    if azw3_checked is None:
        azw3_checked = f == "epub+azw3"
    if azw3_checked:
        return ("epub", "azw3")
    return ("epub",)


def azw3_checkbox(fmt: str) -> dict:
    """④ 页那个 AZW3 勾的初始状态与是否可取消。

    仅出 AZW3 时**必须勾上且不可取消** —— 否则用户一取消就成了「什么都不出」。

    这一层只给两个数据：`{"checked": bool, "locked": bool}`。
    界面怎么表现「不可取消」**由设计定死，不要自创**（docs/gui-design.md 的
    「④ 页控件的「已定、不由这一页改」态」一节，2026-11-26）：

    - **不许用 `disabled`**：Chromium 原生 `disabled` 会把勾画成灰底白勾
      （最深像素 `#1B1D1E` → `#CBC9C5`），看着像**没勾上**，意思正好说反。
      做法是保留 `checked`、不设 `disabled`、吃掉点击、`cursor: default`。
    - 勾与字色逐像素不变；不响应 = 不改状态、不发请求、不弹不闪不给话。
    - 与「这台机器没装 Calibre」同时出现时**以能力缺失为准**（那种仍按老办法
      置灰 + 说明原因）。所以本函数**不返回** `disabled` 这类字段：
      能力是 `app_info()["azw3"]` 那一维的事，两个事实各说各的。

    `locked` 的语义就一句：**已定、但归偏好页管**，不是「不可用」。
    """
    f = _as_format(fmt)
    if f == "azw3":
        return {"checked": True, "locked": True}
    return {"checked": f == "epub+azw3", "locked": False}
