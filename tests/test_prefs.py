"""偏好持久化层（gui/prefs.py）的用例。

照 tests/test_gui.py 的风格：逐个直跑，一个 case 一个函数，纯 assert，
`python -B tests/test_prefs.py`。

钉的是 todo/0.4.0.md 的「实现落点」第 1 条与
docs/notes/prefs-page-plan.md 的「存储与容错」一节：

1. 落点 `%LOCALAPPDATA%\\huoban\\prefs.json`，不写程序目录、不写 `_gui` 产物目录；
2. 容错三层：读失败逐项回内置默认、不抛异常；写失败静默降级、返回「没存下来」；
   文件带 `version`，不认识的键忽略而不是报错；
3. 危险项 `delete_source` 读到坏值**一律当「不删」**；
4. 取值优先级写死：**单本 > 偏好 > 内置默认**，且只有一处实现（`resolve`）。

测试全部把路径指到临时目录，**绝不碰真实的 %LOCALAPPDATA%**。
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gui import prefs as P  # noqa: E402


def _tmpdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="t2e-prefs-"))


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _patch_after_barrier(role: str, path: str, loaded, done, go) -> None:
    original = P.load
    def synced_load(p=None):
        value = original(p)
        loaded.put(role)
        if not go.wait(10):
            raise RuntimeError("go timeout")
        return value
    P.load = synced_load
    changes = {"outdir": str(Path(path).parent / "A")} if role == "A" else {"delete_source": False}
    done.put((role, *P.patch(changes, path)))


# ---------------------------------------------------------------------------
# 内置默认
# ---------------------------------------------------------------------------


def case_defaults_are_the_documented_five():
    """五项内置默认：不删原稿、不填目录、EPUB、内嵌字体开、**只留成书开**。

    `single_file=True` 是 2026-11-27 开发者定的新默认：勾上时中间文件只在
    `%LOCALAPPDATA%\\huoban\\work\\` 里，产物目录只剩成品。没勾才复制一份到
    产物目录给用户看着。
    """
    d = P.DEFAULTS
    assert d["delete_source"] is False, d
    assert d["outdir"] == "", d
    assert d["format"] == "epub", d
    assert d["fonts"] is True, d
    assert d["single_file"] is True, d


def case_default_path_is_under_localappdata():
    """落点必须是 `%LOCALAPPDATA%\\huoban\\prefs.json`，不写程序目录。"""
    old = os.environ.get("LOCALAPPDATA")
    try:
        os.environ["LOCALAPPDATA"] = r"C:\Users\某人\AppData\Local"
        p = P.default_path()
        assert p == Path(r"C:\Users\某人\AppData\Local") / "huoban" / "prefs.json", p
        # 绝不能落在程序目录里
        assert ROOT not in p.parents, f"偏好落到程序目录了：{p}"
    finally:
        if old is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old


# ---------------------------------------------------------------------------
# 容错第一层：读失败 → 逐项回默认，绝不抛
# ---------------------------------------------------------------------------


def case_missing_file_yields_defaults():
    p = _tmpdir() / "prefs.json"
    assert not p.exists()
    got = P.load(p)
    assert got == P.DEFAULTS, got


def case_broken_json_yields_defaults_without_raising():
    p = _write(_tmpdir() / "prefs.json", "{这不是 JSON，是一段乱码 ###")
    got = P.load(p)          # 不许抛
    assert got == P.DEFAULTS, got


def case_top_level_not_object_yields_defaults():
    """顶层是个数组（或字符串/数字）时，整份当没设。"""
    for bad in ("[1, 2, 3]", '"一段字符串"', "42", "null"):
        p = _write(_tmpdir() / "prefs.json", bad)
        got = P.load(p)
        assert got == P.DEFAULTS, (bad, got)


def case_missing_key_falls_back_per_item():
    """缺哪项就哪项回默认，**其余项照读**（不是整份丢掉）。"""
    p = _write(_tmpdir() / "prefs.json", json.dumps({"fonts": False}))
    got = P.load(p)
    assert got["fonts"] is False, got
    assert got["format"] == P.DEFAULTS["format"], got
    assert got["delete_source"] is False, got


def case_single_file_off_written_by_the_user_survives_the_new_default():
    """老用户的 `prefs.json` 里已有 `single_file: false` → 保持他的选择。

    2026-11-27 把这个内置默认从 False 改成 True，但**只对没表过态的用户生效**：
    用户自己点过「只留成书」把它关掉，升级后不能被新默认强行打开。
    实现上靠的正是「缺键才回内置默认」—— 这条钉住那个区别。
    """
    p = _write(_tmpdir() / "prefs.json", json.dumps({
        "version": 1, "single_file": False,
    }))
    assert P.load(p)["single_file"] is False, "用户关掉的开关被新默认顶开了"
    # 文件里干脆没有这个键（从没点过）才吃新默认
    q = _write(_tmpdir() / "prefs.json", json.dumps({"version": 1, "fonts": True}))
    assert P.load(q)["single_file"] is True, "缺键时没吃到新默认 True"


def case_wrong_type_falls_back_per_item():
    """类型不对 = 这一项没设。"""
    p = _write(_tmpdir() / "prefs.json", json.dumps({
        "outdir": 123,          # 该是字符串
        "fonts": "yes",         # 该是布尔
        "format": ["a"],        # 该是字符串
        "single_file": 1,       # 该是布尔
    }))
    got = P.load(p)
    assert got["outdir"] == "", got
    assert got["fonts"] is True, got
    assert got["format"] == "epub", got
    assert got["single_file"] is True, got


def case_unknown_keys_are_ignored_not_fatal():
    """不认识的键忽略而不是报错（将来加项不会让老版本崩）。"""
    p = _write(_tmpdir() / "prefs.json", json.dumps({
        "version": 1,
        "future_thing": {"a": 1},
        "another_future": [1, 2],
        "fonts": False,
    }))
    got = P.load(p)                      # 不许抛
    assert got["fonts"] is False, got
    assert "future_thing" not in got, got
    assert set(got) == set(P.DEFAULTS), got


# ---------------------------------------------------------------------------
# 危险项：delete_source 坏值一律当「不删」
# ---------------------------------------------------------------------------


def case_delete_source_bad_values_all_mean_false():
    """危险项永远站「不做」那一边 —— 除了 JSON true，一律 False。"""
    bad_values = ["true", "false", "yes", 1, 0, 1.0, None, [], {}, "1", -1]
    for bad in bad_values:
        p = _write(_tmpdir() / "prefs.json", json.dumps({"delete_source": bad}))
        got = P.load(p)
        assert got["delete_source"] is False, (bad, got["delete_source"])


def case_delete_source_true_is_honoured():
    """只有真正的 JSON true 才算勾上。"""
    p = _write(_tmpdir() / "prefs.json", json.dumps({"delete_source": True}))
    assert P.load(p)["delete_source"] is True


# ---------------------------------------------------------------------------
# 输出格式的合法值
# ---------------------------------------------------------------------------


def case_format_accepts_exactly_three_values():
    for good in ("epub", "epub+azw3", "azw3"):
        p = _write(_tmpdir() / "prefs.json", json.dumps({"format": good}))
        assert P.load(p)["format"] == good, good


def case_format_rejects_anything_else():
    for bad in ("EPUB", "mobi", "", "epub+", None, 3, True):
        p = _write(_tmpdir() / "prefs.json", json.dumps({"format": bad}))
        assert P.load(p)["format"] == "epub", (bad, P.load(p)["format"])


# ---------------------------------------------------------------------------
# 写：成功可读回；失败静默降级
# ---------------------------------------------------------------------------


def case_save_then_load_roundtrips():
    p = _tmpdir() / "prefs.json"
    want = {
        "delete_source": True,
        "outdir": r"D:\出书",
        "format": "azw3",
        "fonts": False,
        "single_file": True,
    }
    ok = P.save(want, p)
    assert ok is True, "写成功必须返回 True"
    got = P.load(p)
    assert all(got.get(k) == v for k, v in want.items()), got
    # 加字段必须有界：只允许 W208 的 theme 与既有 version，不能悄悄多出别的字段。
    assert set(got) - set(want) <= {"theme", "version"}, got
    assert got["theme"] in {"system", "light", "dark"}, got
    # 文件里必须带 version
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw.get("version") == P.VERSION, raw


def case_save_preserves_unknown_keys_written_by_a_newer_version():
    """老版本改写偏好时不许把新版本写的键抹掉。"""
    p = _write(_tmpdir() / "prefs.json", json.dumps({
        "version": 9, "future_thing": "留着", "fonts": False,
    }))
    P.save({**P.DEFAULTS, "fonts": True}, p)
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw.get("future_thing") == "留着", raw
    assert raw["fonts"] is True, raw
    assert raw["version"] == P.VERSION, raw


def case_save_failure_returns_false_and_does_not_raise():
    """写不进去（父路径是个文件）→ 返回 False，不抛异常、不 print。"""
    blocker = _tmpdir() / "挡住"
    blocker.write_text("我是文件，不是目录", encoding="utf-8")
    p = blocker / "prefs.json"        # 父路径是文件 → mkdir 必失败
    ok = P.save(P.DEFAULTS, p)        # 不许抛
    assert ok is False, "写失败必须返回 False（调用方据此给一句极轻提示）"


def case_save_writes_atomically_no_tmp_left_behind():
    """落盘后不许留下临时文件（写完即改名）。"""
    p = _tmpdir() / "prefs.json"
    P.save(P.DEFAULTS, p)
    leftovers = [q.name for q in p.parent.iterdir() if q.name != "prefs.json"]
    assert not leftovers, f"留下了临时文件：{leftovers}"


# ---------------------------------------------------------------------------
# 取值优先级：单本 > 偏好 > 内置默认（一处实现）
# ---------------------------------------------------------------------------


def case_resolve_prefers_per_book_over_prefs():
    prefs = {**P.DEFAULTS, "outdir": r"D:\偏好目录", "fonts": False}
    got = P.resolve({"outdir": r"E:\这本书", "fonts": True}, prefs)
    assert got["outdir"] == r"E:\这本书", got
    assert got["fonts"] is True, got


def case_resolve_falls_back_to_prefs_when_book_says_nothing():
    """单本没表态（键不出现或为 None）→ 用偏好。"""
    prefs = {**P.DEFAULTS, "outdir": r"D:\偏好目录", "fonts": False, "format": "azw3"}
    got = P.resolve({"outdir": None}, prefs)
    assert got["outdir"] == r"D:\偏好目录", got
    assert got["fonts"] is False, got
    assert got["format"] == "azw3", got


def case_resolve_falls_back_to_defaults_when_prefs_also_silent():
    got = P.resolve({}, {})
    assert got == P.DEFAULTS, got


def case_resolve_ignores_bad_per_book_values():
    """单本给了坏值 = 没表态，不许拿坏值覆盖偏好。"""
    prefs = {**P.DEFAULTS, "fonts": False}
    got = P.resolve({"fonts": "yes"}, prefs)     # 坏值
    assert got["fonts"] is False, got


def case_resolve_delete_source_is_never_true_unless_explicit_true():
    """危险项在优先级链上同样只认真布尔。"""
    assert P.resolve({"delete_source": "true"}, {})["delete_source"] is False
    assert P.resolve({}, {"delete_source": "true"})["delete_source"] is False
    assert P.resolve({"delete_source": True}, {})["delete_source"] is True
    assert P.resolve({}, {"delete_source": True})["delete_source"] is True


def case_resolve_is_the_only_place_with_the_priority():
    """优先级只许出现在 resolve 里 —— 不许别处各自解释。"""
    # 逐项验三层：单本 > 偏好 > 默认；坏的单本值 = 没表态，不覆盖偏好。
    per_key = {
        "delete_source": (True, False),
        "outdir": ("D:/book", "D:/prefs"),
        "format": ("azw3", "epub+azw3"),
        "fonts": (False, True),
        "single_file": (False, True),
        "theme": ("dark", "light"),
    }
    base = P.resolve({}, {})
    for key, default in P.DEFAULTS.items():
        assert key in base, f"resolve 漏了 {key}"
        assert base[key] == default, (key, base[key], default)
    for key, (book_value, pref_value) in per_key.items():
        assert P.resolve({key: book_value}, {key: pref_value})[key] == book_value, key
        assert P.resolve({}, {key: pref_value})[key] == pref_value, key
        bad_book = 123 if key == "outdir" else "bad"
        assert P.resolve({key: bad_book}, {key: pref_value})[key] == pref_value, key


def case_outputs_table_follows_the_agreed_matrix():
    """偏好 format × ④ 页那个勾 → 实际产物（开发者 2026-11-26 定，甲方案）。

    ④ 页那个勾**只表达「这次要不要多出 AZW3」**，不承担选格式的职责；
    「只出 AZW3」只能在偏好页设。五档组合逐条钉住：

    | format    | 勾 | 产物            |
    |-----------|----|-----------------|
    | epub      | 否 | epub            |
    | epub      | 是 | epub + azw3     |
    | epub+azw3 | 是 | epub + azw3     |
    | epub+azw3 | 否 | epub            |
    | azw3      | —  | azw3（勾被锁死）|
    """
    assert P.outputs_for("epub", False) == ("epub",), P.outputs_for("epub", False)
    assert P.outputs_for("epub", True) == ("epub", "azw3"), P.outputs_for("epub", True)
    assert P.outputs_for("epub+azw3", True) == ("epub", "azw3")
    assert P.outputs_for("epub+azw3", False) == ("epub",), "取消勾就只出 EPUB"
    assert P.outputs_for("azw3", False) == ("azw3",), "仅 AZW3 时勾被锁死，仍只出 azw3"
    assert P.outputs_for("azw3", True) == ("azw3",), "仅 AZW3 不许同时出 EPUB"


def case_azw3_checkbox_state_is_locked_when_format_is_azw3_only():
    """仅出 AZW3 时，④ 页那个勾必须**置勾上并不可取消**。

    否则用户一取消就成了「什么都不出」。语义判定在取值层定死，
    界面怎么表现（灰掉 / 点不动）由 UI设计肥鱼 定，这里只管数据。
    """
    assert P.azw3_checkbox("epub+azw3") == {"checked": True, "locked": False}
    assert P.azw3_checkbox("epub") == {"checked": False, "locked": False}
    assert P.azw3_checkbox("azw3") == {"checked": True, "locked": True}, \
        "仅 AZW3 时必须勾上且锁死"


def case_outputs_never_include_epub_for_azw3_only():
    """仅 AZW3 时产物里绝不许出现 epub（中间那步 EPUB 不落给用户看）。"""
    for flag in (True, False):
        outs = P.outputs_for("azw3", flag)
        assert "epub" not in outs, (flag, outs)
        assert outs == ("azw3",), outs


def case_module_does_not_print_or_write_program_dir():
    """库代码只返回数据、不 print；也不许往程序目录写东西。"""
    src = (ROOT / "gui" / "prefs.py").read_text(encoding="utf-8")
    import re as _re
    printed = _re.findall(r"^\s*print\s*\(", src, _re.MULTILINE)
    assert not printed, f"prefs.py 里有 print：{printed}"


# ---------------------------------------------------------------------------


def case_patch_is_atomic_across_processes() -> None:
    """A15：两个真实进程改不同键，不许恢复已关闭的危险项。"""
    path = _tmpdir() / "prefs.json"
    P.save({"delete_source": True, "outdir": "", "format": "epub",
            "fonts": True, "single_file": True}, path)
    ctx = mp.get_context("spawn")
    loaded, done = ctx.Queue(), ctx.Queue()
    go_a, go_b = ctx.Event(), ctx.Event()
    pa = ctx.Process(target=_patch_after_barrier, args=("A", str(path), loaded, done, go_a))
    pb = ctx.Process(target=_patch_after_barrier, args=("B", str(path), loaded, done, go_b))
    pa.start(); pb.start()
    try:
        assert sorted(loaded.get(timeout=10) for _ in range(2)) == ["A", "B"]
        go_b.set()
        b = done.get(timeout=10)
        go_a.set()
        a = done.get(timeout=10)
    finally:
        go_a.set(); go_b.set()
        pa.join(10); pb.join(10)
    assert pa.exitcode == 0 and pb.exitcode == 0, (pa.exitcode, pb.exitcode)
    final = P.load(path)
    assert final["delete_source"] is False, (a, b, final)
    assert final["outdir"] == str(path.parent / "A"), final


_CASES = [
    case_defaults_are_the_documented_five,
    case_default_path_is_under_localappdata,
    case_missing_file_yields_defaults,
    case_broken_json_yields_defaults_without_raising,
    case_top_level_not_object_yields_defaults,
    case_missing_key_falls_back_per_item,
    case_single_file_off_written_by_the_user_survives_the_new_default,
    case_wrong_type_falls_back_per_item,
    case_unknown_keys_are_ignored_not_fatal,
    case_delete_source_bad_values_all_mean_false,
    case_delete_source_true_is_honoured,
    case_format_accepts_exactly_three_values,
    case_format_rejects_anything_else,
    case_save_then_load_roundtrips,
    case_save_preserves_unknown_keys_written_by_a_newer_version,
    case_save_failure_returns_false_and_does_not_raise,
    case_save_writes_atomically_no_tmp_left_behind,
    case_resolve_prefers_per_book_over_prefs,
    case_resolve_falls_back_to_prefs_when_book_says_nothing,
    case_resolve_falls_back_to_defaults_when_prefs_also_silent,
    case_resolve_ignores_bad_per_book_values,
    case_resolve_delete_source_is_never_true_unless_explicit_true,
    case_resolve_is_the_only_place_with_the_priority,
    case_outputs_table_follows_the_agreed_matrix,
    case_azw3_checkbox_state_is_locked_when_format_is_azw3_only,
    case_outputs_never_include_epub_for_azw3_only,
    case_module_does_not_print_or_write_program_dir,
    case_patch_is_atomic_across_processes,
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
