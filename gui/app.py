"""窗口入口：`python -m gui.app`（打包后是 `huoban.exe`）。

这个文件只做四件事，别的都不做：

1. 解析资源路径（开发期与 `sys._MEIPASS` 两种，只此一处）
2. 建窗口、把 `Api()` 挂成 js_api
3. **在 Python 端**注册 drop 监听（docs/gui-design.md 的「三个实现陷阱」一节陷阱 1：HTML 里写 ondrop 拿不到绝对路径）
4. 只 `load_html` 一次（docs/gui-design.md 的「三个实现陷阱」一节陷阱 2：二次加载会清空 DOM 元素表、拖放监听全丢）

界面的一切变化都由 `run_js` 触发，见 `ui.html` 里的 `setView()`。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from .api import Api, JsApi

WINDOW_TITLE = "活板"


def _resource(name: str) -> Path:
    """开发期取 `gui/` 下的文件，打包后取 PyInstaller 解包出来的临时目录。

    只判断 `sys._MEIPASS`，不用 `Path(__file__).parent` —— 后者的相对关系
    在 onedir 里和源码树里是不一样的，这类"两个地方各算一次"的路径 bug 最难查。
    """
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "gui" / name
    return Path(__file__).resolve().parent / name


def main() -> int:
    import webview

    api = Api()
    icon = _resource("assets/huoban.ico")
    # 先 `_read_ui()` 触发读取/报错检测（启动失败留痕，见 test_launcher），
    # 再改用 `url=` 加载文件：页面 base 落到 `gui/` 目录，`@font-face` 的相对
    # `../fonts/NotoSerifCJKsc-Regular.otf` 才能解析；`html=` 页面 base 是
    # about:blank，且 Chromium 拦截从非 file 页面加载 `file://` 字体。
    _read_ui()  # 先验证 ui.html 读得出来、编码正确、抛错可留痕；url= 模式不直接用它的返回。
    ui_url = _read_ui_url()
    window = webview.create_window(
        WINDOW_TITLE,
        url=ui_url,
        js_api=JsApi(api),
        width=1040,
        height=760,
        min_size=(720, 520),
        # 纸色底：先画这块纯色，等界面渲染完再换上来。不加会在标题栏附近
        # 闪一下白（docs/gui-design.md 的「为什么是 pywebview」一节所列的代价 2）。和 ui.html 的 --paper 是同一个值。
        background_color="#F1EFE8",
        text_select=False,
    )
    api._window = window  # pick_file 需要窗口对象，只能在建好之后注入（见 api.py 的注释）

    window.events.loaded += lambda: _register_drop(window, api)
    webview.start(icon=str(icon) if icon.is_file() else None, debug=_debug())
    return 0


def _read_ui() -> str:
    """读界面 HTML。编码固定写死 utf-8：界面里有中文，用默认编码在
    Windows 上会按 cp936 解，直接乱码。
    """
    ui = _resource("ui.html")
    try:
        return ui.read_text(encoding="utf-8")
    except OSError as exc:
        # 走到这里基本等于打包漏了 ui.html，给一句能定位的话，比空窗口好。
        raise SystemExit(f"界面文件读取失败：{ui}（{exc.strerror}）") from exc


def _read_ui_url() -> str:
    """`url=` 模式加载的 `ui.html` 绝对 `file:///` URL。

    页面 base 落到 `gui/` 目录，`@font-face` 的相对 `../fonts/...` 字体才能解析；
    `<meta charset="utf-8">` 保证 Windows 下不乱码。`_MEIPASS` 与源码树两种
    运行方式都指到 `ui.html` 真实位置。
    """
    return _resource("ui.html").resolve().as_uri()


def _drop_listener_count() -> int | None:
    """Pywebview 当前认到的 drop 监听数；读不到返回 None。

    **为什么直接读第三方私有状态**（2026-12-01，0.4.4）：pywebview 6.2.1 的
    `Element.on()` 被 `@_exists` 装饰，`JavascriptException`（含
    `ELEMENT_NOT_FOUND`）会被装饰器吞掉并返回 None —— 调用方看不到异常。
    而计数 `_dnd_state['num_listeners']` 只在函数真正走完时才加一；
    Windows 后端处理 `FilesDropped` 的第一句就是「计数为 0 就 return」。
    所以**计数是唯一能看见的注册证据**，只看"没抛异常"必然把静默失败当成功。

    `_dnd_state` 是私有属性，不是公开 API。**升级 pywebview 时必须复核**：
    字段名是否还叫 `_dnd_state` / `num_listeners`、语义是否仍是"已挂上的
    drop 监听数"、以及平台层是否仍按它丢弃 FilesDropped。
    读不到（属性被改名/移除）时返回 None —— 那时不再据此判失败，
    宁可退回"当作已注册"，也不让升级后的版本因为读不到私有字段就彻底不能拖放。
    """
    try:
        import webview

        state = getattr(webview.dom, "_dnd_state", None)
        if isinstance(state, dict):
            return int(state.get("num_listeners", 0) or 0)
    except Exception:  # noqa: BLE001 - 第三方状态读不到不该把启动弄崩
        pass
    return None


def _register_drop(window, api) -> None:
    """注册拖放。

    `api` 必须显式传进来：`on_drop` 要给这次拖入的路径做授权（渲染器桥只放行
    原生选入/拖入的文件）。它以前在闭包里直接引用了 `main()` 的局部变量，
    运行时是 `NameError` —— 每次真拖放都会在回调里炸掉，路径永远到不了界面。

    **必须用 `DOMEventHandler(..., prevent_default=True)`**：裸回调不会注入
    `e.preventDefault()`（见 gui/ui.html 的 JS 侧兜底）。至于 `num_listeners`
    计数，pywebview 6.2.1 的 `Element.on()` 在 `event == 'drop'` 时不分回调
    类型都会加一，所以**判成功只能看计数本身**，不能靠"用的是 DOMEventHandler"。

    注意这两件事是分开的，别混：
      · **取绝对路径**只能在这里做（`pywebviewFullPath` 只在这一侧存在）；
      · **拦默认动作** JS 侧也要兜一层（见 gui/ui.html 的 drop 监听器）——
        本函数要等活动页加载完、再跑两次 evaluate_js 才生效，之前有一段窗口期。

    `get_element("body")` 可能返回 None（pywebview 的 `dom/dom.py` 是
    `return Element(...) if node_id else None`），直接 `.on()` 会抛
    AttributeError，而这个回调是在 `loaded` 事件里跑的 —— 抛出去就静默丢了。
    所以这里重试几次；**而且每次都要核对 `_drop_listener_count()`**：
    6.2.1 的 `on()` 会静默失败（不抛异常、计数不涨），只看"没抛"就是假成功
    —— 那正是 0.4.3 拖放失效的根因。
    """
    import webview

    def on_drop(event) -> None:
        # 0.4.5：整个回调包一层 —— 这里抛出去的任何异常都会被 pywebview 的
        # 事件线程静默吞掉（0.4.3 那个 `NameError` 就是这样：界面只表现成
        # 「拖了没反应」，日志里一个字节都没有）。所以自己留痕后再吞掉，
        # **不重抛**：拖放失败只是少了一次操作，不该把程序带崩。
        paths: list[str] = []
        try:
            paths = _dropped_paths(event)
            if not paths:
                # 0.4.4 诊断：事件真的带了文件、却一个绝对路径都没取到 —— 这是
                # 「注册成功但 pywebview 没注 pywebviewFullPath」那一段的现场。
                # 拖进来的只是网页文字时 files 为空，不算故障，不写日志。
                transfer = (event or {}).get("dataTransfer") or {}
                if transfer.get("files"):
                    _log_drop_paths_missing(event)
                return
            api._authorize_input(paths[0])
            # 本期只接一个文件（docs/gui-design.md 的「三个实现陷阱」一节陷阱 3）：多个同名 basename 时 pywebview 按
            # unquote 后的文件名匹配并 remove，中途会配错。接第一个是"确定的"。
            window.evaluate_js(
                "window.__onDropPath && window.__onDropPath(%s)" % _js_str(paths[0]),
            )
        except Exception as exc:  # noqa: BLE001 - 事件线程会吞异常，必须自己留痕
            _log_drop_callback_failure(exc, paths=paths)

    handler = webview.dom.DOMEventHandler(on_drop, prevent_default=True)
    # body 理论上一定存在，但 evaluate_js 有往返延迟、loaded 也可能早于解析完，
    # 所以给它几次机会。间隔逐次拉长：第一次没拿到多半只差一两帧。
    last_error: Exception | None = None
    detail = ""
    attempts = 0
    for delay in (0, 0.05, 0.2, 0.5):
        if delay:
            time.sleep(delay)
        # 已经挂上就别再挂：重复注册会让一次拖放触发两次回调。
        # 上轮"静默失败"时计数仍是 0，所以这里不会误判成功。
        already = _drop_listener_count()
        if already is not None and already > 0:
            return
        attempts += 1
        try:
            element = window.dom.get_element("body")
            if element is None:
                last_error = LookupError("document.querySelector('body') 取不到节点")
                detail = "取不到 body 节点"
                continue
            element.on("drop", handler)
        except Exception as exc:  # noqa: BLE001 - 注册失败不许把程序带崩
            last_error = exc
            detail = f"{type(exc).__name__}: {exc}"
            continue
        # 关键判据：没抛异常不等于挂上了。
        count = _drop_listener_count()
        if count is None or count > 0:
            return
        last_error = None
        detail = "on() 没抛异常，但 num_listeners 计数仍为 0（注册被静默吞掉）"
    # 走到这里：拖放这条路没接上。写日志（不 print —— 库代码只返回数据，
    # 日志走入口侧的既有惯例，见 gui/launcher.py 的 huoban-error.log）。
    _log_drop_register_failure(last_error, attempts=attempts, detail=detail)


def _append_error_log(lines: list[str]) -> None:
    """把一段话追加进 `huoban-error.log`；写不进去就吞掉，绝不二次崩。

    位置与 gui/launcher.py 的 excepthook 一致（exe 旁 / 项目根）。
    """
    try:
        from gui.launcher import _log_dir

        target = _log_dir() / "huoban-error.log"
        with open(target, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n" + "-" * 60 + "\n")
    except Exception:  # noqa: BLE001 - 记日志本身不能把程序再弄崩一次
        pass


def _log_drop_paths_missing(event: dict) -> None:
    """拖放事件到了、却取不到绝对路径时留一条诊断日志（0.4.4）。

    为什么要有它：注册判据修好之后还有一种断法抓不到 —— `num_listeners`
    已经是 1，但 pywebview 没把 `pywebviewFullPath` 注进来，界面照样等不到
    `__onDropPath`、750ms 后清态。这条日志把「事件到了、文件名是什么、
    内部状态里有几条路径、监听计数几」一次写全，真机复现时不用猜。

    **只写文件名与计数，不写完整路径**：日志会被贴出来排查，而路径通常带
    用户名与目录名。
    """
    transfer = (event or {}).get("dataTransfer") or {}
    files = transfer.get("files") or []
    names: list[str] = []
    for item in files:
        if isinstance(item, dict):
            names.append(str(item.get("name") or "<无>"))
        else:
            names.append("<无>")
    try:
        import webview

        state = getattr(webview.dom, "_dnd_state", None)
    except Exception:  # noqa: BLE001 - 第三方状态读不到也要留痕
        state = None
    paths_count = 0
    listeners: object = 0
    if isinstance(state, dict):
        paths_count = len(state.get("paths") or [])
        listeners = state.get("num_listeners", 0)
    _append_error_log(
        [
            "拖放事件到了，但取不到 pywebviewFullPath（文件名没对上号）。",
            "文件：" + ("、".join(names) if names else "<无>"),
            f"dnd_state.paths 条数：{paths_count}；num_listeners：{listeners}",
            "",
        ],
    )


def _log_drop_callback_failure(exc: Exception, *, paths: list[str]) -> None:
    """拖放回调里抛出的异常必须留痕（0.4.5）。

    为什么必须自己 try：pywebview 的事件线程把回调异常吞掉、什么都不留 ——
    0.4.3 那个 `NameError` 就是这样，界面上只有「拖了没反应」，日志里一个
    字节都没有，排查只能靠录屏和猜。

    **两种状态必须分清**（按异常发生时路径取到没有，别写反）：
      · 还没取到路径：断在取路径那一步，授权与派发都没走到；
      · 已取到路径但没能交给界面：断在授权或派发，界面永远等不到
        `__onDropPath` —— 这一种从界面上看跟「注册失败」一模一样。
    写反了排查方向会整个错掉，所以这一行是这条日志的重点。

    **不许写完整路径**：文件只写 `Path(...).name` 这一级；异常消息里若带着
    回调自己取到的那几个完整路径（例如 `evaluate_js` 会把整段脚本写进
    JavascriptException），就地换成文件名。日志会被贴出来排查，而路径通常
    带用户名与目录名。
    """
    names = _drop_file_names(paths)
    if paths:
        state = "已取到路径但没能交给界面（界面等不到 __onDropPath）。"
    else:
        state = "还没取到路径（异常发生在取路径之前）。"
    message = _hide_known_paths(f"{type(exc).__name__}: {exc}", paths)
    _append_error_log(
        [
            "拖放回调出错（异常被事件线程吞掉，界面只会表现成「拖了没反应」）。",
            f"异常：{message}",
            f"状态：{state}",
            "文件：" + ("、".join(names) if names else "<无>"),
            "",
        ],
    )


def _drop_file_names(paths: list[str]) -> list[str]:
    """路径们只留文件名（日志会被贴出来，不能带目录）。"""
    names: list[str] = []
    for raw in paths:
        try:
            name = Path(str(raw)).name
        except (TypeError, ValueError, OSError):
            name = ""
        names.append(name or "<无>")
    return names


def _hide_known_paths(text: str, paths: list[str]) -> str:
    """把文本里出现的**已知**完整路径换成文件名。

    只处理回调自己取到的那几个路径 —— 别的路径没法凭空认出来。最常见的一种
    泄露是 `evaluate_js` 失败时把整段脚本写进异常，而脚本里的路径是
    `json.dumps` 转义过的，所以转义形态也一起换。
    """
    import json

    for raw, name in zip(paths, _drop_file_names(paths), strict=False):
        raw = str(raw)
        forms = {raw, json.dumps(raw, ensure_ascii=False)[1:-1]}
        for form in list(forms):
            forms.add(form.replace("/", "\\"))
            forms.add(form.replace("\\", "/"))
        for form in sorted(forms, key=len, reverse=True):
            if form:
                text = text.replace(form, name)
    return text


def _log_drop_register_failure(
    exc: Exception | None, *, attempts: int = 0, detail: str = "",
) -> None:
    """拖放注册失败时写一行可定位的日志。

    为什么必须留痕：失败的表现是"拖文件没反应"，用户没法描述得更具体，
    没有日志就完全查不出是 `body` 取不到、还是 pywebview 改了内部结构、
    还是 `on()` 静默失败（计数仍为 0）。写清尝试次数与最后状态，才不用猜。
    日志位置与 gui/launcher.py 的 excepthook 一致（exe 旁 / 项目根）。
    """
    lines = [
        "拖放注册失败：drop 监听器没能挂到 body 上，拖文件将没有反应。",
        f"注册未生效：num_listeners 计数仍为 0（尝试 {attempts} 次）。",
        f"详情：{detail}" if detail else "详情：未知",
        f"原因：{type(exc).__name__}: {exc}" if exc else "原因：未知",
        "",
    ]
    _append_error_log(lines)


def _dropped_paths(event: dict) -> list[str]:
    """从事件里取绝对路径。

    pywebview 在 `util.py` 的 pywebviewEventHandler 分支里把绝对路径写进
    `dataTransfer.files[i]['pywebviewFullPath']`，这个字段**只在这一侧存在**，
    JS 里的 File 对象上没有。取不到就用空列表，让上层静默忽略 ——
    拖进一段网页文字也会触发 drop，那不是错误。
    """
    transfer = (event or {}).get("dataTransfer") or {}
    files = transfer.get("files") or []
    out: list[str] = []
    for item in files:
        path = (item or {}).get("pywebviewFullPath") or ""
        if path:
            out.append(path)
    return out


def _js_str(value: str) -> str:
    """把 Python 字符串变成能安全塞进 evaluate_js 的字面量。

    文件名里可能有反斜杠、引号、甚至换行。`json.dumps` 输出的转义序列
    正好是合法的 JS 字符串字面量，比手写 replace 可靠。
    """
    import json

    return json.dumps(value, ensure_ascii=False)


def _debug() -> bool:
    """开发期开 Inspector；打包后关掉（用户不该看到调试器入口）。

    顺带记一条平台事实（决定 6）：pywebview 把右键菜单、浏览器快捷键、
    DevTools、状态栏全部绑在同一个 debug 开关上，所以正式包里没有右键。
    这不是界面漏绑，是平台行为，别当 bug 去修。
    """
    return bool(getattr(sys, "_MEIPASS", None) is None and "--debug" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
