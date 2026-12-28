"""字体插件/子集化与内嵌的测试（0.7.0；fontTools 临时造字夹具）。

逐个直跑：python tests/test_fonts.py。不依赖仓库 fonts/ 或 available_fonts()。
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from huoban import fonts as fonts_mod  # noqa: E402
from huoban.epub import build_epub  # noqa: E402
from huoban.model import Book, Chapter, Paragraph  # noqa: E402
from huoban.plugins import fonts as plugin_fonts  # noqa: E402

FIXED_MODIFIED = "2026-10-24T00:00:00Z"
SAMPLE_TEXT = "他说：第3章开始了，天色将晚，远处传来钟声。"
EXTB_TEXT = "\U0002000B\U0002000C"
_HAVE_FT = fonts_mod._TTFont is not None


def _all_chars(extra: str = "") -> list[str]:
    chars = set(SAMPLE_TEXT + extra + "\u3000" + "".join(chr(c) for c in range(0x20, 0x7F)))
    return sorted(chars)


def _write_font_stub(path: Path, family: str = "TestFont", *, fs_type: int = 0,
                     chars: str = "", glyph_for_all: bool = True) -> None:
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    if not _HAVE_FT:
        raise RuntimeError("fontTools unavailable")
    char_list = sorted(set(chars) | set(_all_chars())) if chars else _all_chars()
    names = [f"u{ord(ch):04x}" for ch in char_list]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef"] + names)
    fb.setupCharacterMap({ord(ch): name for ch, name in zip(char_list, names, strict=True)})
    glyphs = {}
    for name in [".notdef"] + names:
        pen = TTGlyphPen(None)
        if glyph_for_all or name != ".notdef":
            pen.moveTo((50, 0))
            pen.lineTo((50, 700))
            pen.lineTo((450, 700))
            pen.lineTo((450, 0))
            pen.closePath()
        glyphs[name] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({name: (500, 0) for name in [".notdef"] + names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({
        "familyName": family,
        "styleName": "Regular",
        "uniqueFontIdentifier": family + "-Regular",
        "fullName": family + " Regular",
        "psName": family.replace(" ", "") + "-Regular",
        "version": "Version 1.0",
    })
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200,
                usWinAscent=800, usWinDescent=200, fsType=fs_type)
    fb.setupPost()
    fb.save(path)


class _Fonts:
    def __init__(self):
        self.td = tempfile.TemporaryDirectory(prefix="t2e-font-fixture-")
        self.dir = Path(self.td.name)
        self.body = self.dir / "body.ttf"
        self.head = self.dir / "head.ttf"
        self.kai = self.dir / "kai.ttf"
        self.extb = self.dir / "extb.ttf"
        if _HAVE_FT:
            _write_font_stub(self.body, "BodyFont", chars=SAMPLE_TEXT)
            _write_font_stub(self.head, "HeadFont", fs_type=8, chars=SAMPLE_TEXT)
            _write_font_stub(self.kai, "KaiFont", chars=SAMPLE_TEXT)
            _write_font_stub(self.extb, "ExtBFont", chars=EXTB_TEXT + "ABC")
        self.roles = {
            "body": str(self.body),
            "heading": str(self.head),
            "kai": str(self.kai),
            "extb": str(self.extb),
        }

    def close(self):
        self.td.cleanup()


_FIXTURE = None


def _fixture() -> _Fonts:
    global _FIXTURE
    if _FIXTURE is None:
        _FIXTURE = _Fonts()
    return _FIXTURE


def _chapter(title, paragraphs=None, level=1):
    body = []
    for p in paragraphs or []:
        body.append(p if isinstance(p, Paragraph) else Paragraph(text=p))
    return Chapter(title=title, level=level, paragraphs=body)


def _book(*chapters):
    return Book(title="测试书", author="作者", chapters=list(chapters))


def _build(book, **kwargs):
    kwargs.setdefault("modified", FIXED_MODIFIED)
    return build_epub(book, **kwargs)


def _css_of(result, name="OEBPS/Styles/main.css"):
    with zipfile.ZipFile(io.BytesIO(result.data)) as z:
        return z.read(name).decode("utf-8")


def _font_family_in(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{[^}]*?font-family:\s*([^;]+);", css, re.DOTALL)
    assert m is not None, f"CSS 里找不到 {selector} 的 font-family"
    return m.group(1)


def case_plan_fonts_needs_explicit_roles():
    assert fonts_mod.plan_fonts(set(SAMPLE_TEXT)) is None
    assert fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles={}) is None
    assert fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles={"unknown": "x.ttf"}) is None


def case_plan_roles_and_css_contract():
    fx = _fixture()
    plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles=fx.roles)
    assert plan is not None and plan.fonts
    families = [f.family for f in plan.fonts if f.family != fonts_mod.EXTB_FAMILY]
    assert families == [fonts_mod.BODY_FAMILY, fonts_mod.HEADING_FAMILY, fonts_mod.KAI_FAMILY], families
    for f in plan.fonts:
        assert f.filename.startswith("OEBPS/Fonts/"), f.filename
        assert f.filename.endswith((".ttf", ".otf"))
        assert f.media_type in ("font/ttf", "font/otf")
        href = f.filename[len("OEBPS/"):]
        assert f'url("../{href}")' in plan.css
        assert "local(" not in plan.css, "不应再写死 local() 链"
        assert f.chars > 0
    assert not any("不在内嵌字体里" in w for w in plan.warnings), plan.warnings


def case_same_file_multi_role_one_copy():
    fx = _fixture()
    roles = {"body": str(fx.body), "heading": str(fx.body)}
    plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles=roles)
    assert plan is not None
    assert len(plan.fonts) == 1, [f.filename for f in plan.fonts]
    assert plan.css.count("@font-face") == 2, plan.css
    assert f'font-family: "{fonts_mod.BODY_FAMILY}"' in plan.css
    assert f'font-family: "{fonts_mod.HEADING_FAMILY}"' in plan.css
    result = _build(_book(_chapter("第一章", ["甲。"])), fonts=True, font_selection=roles)
    css = _css_of(result)
    assert _font_family_in(css, "body").strip().startswith('"huoban-serif"'), css[:800]
    assert _font_family_in(css, "h1").strip().startswith('"huoban-sans"'), _font_family_in(css, "h1")


def case_build_empty_selection_matches_no_fonts():
    fx = _fixture()
    book = _book(_chapter("第一章", ["甲。"]))
    plain = _build(book, fonts=False, font_selection=fx.roles)
    empty = _build(book, fonts=True, font_selection={})
    none = _build(book, fonts=True)
    assert plain.data == empty.data == none.data, "空选择必须与 fonts=False 逐字节一致"
    assert not empty.warnings and not none.warnings, (empty.warnings, none.warnings)
    css = _css_of(empty)
    assert "@font-face" not in css and "Fonts/" not in " ".join(empty.files)


def case_build_fonts_structure_and_roles():
    fx = _fixture()
    book = _book(_chapter("第一章", [SAMPLE_TEXT]))
    result = _build(book, fonts=True, font_selection=fx.roles)
    font_names = [n for n in result.files if n.startswith("OEBPS/Fonts/")]
    assert font_names
    css_at = result.files.index("OEBPS/Styles/main.css")
    for i, name in enumerate(font_names):
        assert result.files.index(name) == css_at + 1 + i, result.files
    with zipfile.ZipFile(io.BytesIO(result.data)) as z:
        for name in font_names:
            info = z.getinfo(name)
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.file_size > 1000
        opf = z.read("OEBPS/content.opf").decode("utf-8")
        for name in font_names:
            assert f'href="{name[len("OEBPS/"):]}"' in opf
        css = z.read("OEBPS/Styles/main.css").decode("utf-8")
    assert css.lstrip().startswith("@font-face")
    assert _font_family_in(css, "body").strip().startswith('"huoban-serif"')
    h1_family = _font_family_in(css, "h1")
    assert h1_family.strip().startswith('"huoban-sans"') and '"huoban-kai"' in h1_family, h1_family
    assert _font_family_in(css, "p.verse").strip().startswith('"huoban-kai"')
    # 同参数重复两次逐字节确定
    assert result.data == _build(book, fonts=True, font_selection=fx.roles).data


def case_fs_type_policy_and_single_role_degrade():
    fx = _fixture()
    td = tempfile.TemporaryDirectory(prefix="t2e-font-fstype-")
    try:
        d = Path(td.name)
        free = d / "SimSun.ttf"
        _write_font_stub(free, "SimSun", fs_type=0)
        assert fonts_mod.validate_font(free) is True, "fsType=0 的商业字体应按许可位放行"
        plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles={"body": str(free)})
        assert plan is not None and len(plan.fonts) == 1, plan
        for bit in (0x0002, 0x0100, 0x0200):
            bad = d / f"restricted-{bit}.ttf"
            _write_font_stub(bad, "Restricted", fs_type=bit)
            assert fonts_mod.validate_font(bad) is False, hex(bit)
            assert fonts_mod.font_problem(bad)
        bad = d / "restricted.ttf"
        _write_font_stub(bad, "Restricted", fs_type=0x0002)
        roles = {"body": str(bad), "heading": str(fx.head)}
        plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles=roles)
        assert plan is not None
        assert [f.family for f in plan.fonts] == [fonts_mod.HEADING_FAMILY], plan.fonts
        assert len(plan.warnings) == 1, plan.warnings
        assert "restricted.ttf" in plan.warnings[0] and "body" in plan.warnings[0]
        result = _build(_book(_chapter("第一章", [SAMPLE_TEXT])), fonts=True, font_selection=roles)
        assert result.data.startswith(b"PK")
        assert len([w for w in result.warnings if "restricted.ttf" in w]) == 1, result.warnings
        # 全部失败：合法无字体 EPUB + 告警
        all_bad = _build(_book(_chapter("第一章", ["甲。"])), fonts=True,
                         font_selection={"body": str(bad)})
        assert all_bad.data.startswith(b"PK")
        assert not any(n.startswith("OEBPS/Fonts/") for n in all_bad.files)
        assert any("restricted.ttf" in w for w in all_bad.warnings), all_bad.warnings
    finally:
        td.cleanup()


def case_file_validation_rejects_bad_files():
    td = tempfile.TemporaryDirectory(prefix="t2e-font-bad-")
    try:
        d = Path(td.name)
        empty = d / "empty.ttf"
        empty.write_bytes(b"")
        assert fonts_mod.validate_font(empty) is False
        wrong = d / "a.txt"
        wrong.write_bytes(b"not font")
        assert fonts_mod.validate_font(wrong) is False
        corrupt = d / "corrupt.ttf"
        corrupt.write_bytes(b"not a font at all")
        assert fonts_mod.validate_font(corrupt) is False
        missing = d / "missing.ttf"
        assert fonts_mod.validate_font(missing) is False
        assert "不存在" in (fonts_mod.font_problem(missing) or "")
    finally:
        td.cleanup()


def case_extb_only_when_used_and_uncovered_warns():
    fx = _fixture()
    plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles={"body": str(fx.body), "extb": str(fx.extb)})
    assert plan is not None
    assert fonts_mod.EXTB_FAMILY not in [f.family for f in plan.fonts]
    plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT) | set(EXTB_TEXT), roles=fx.roles)
    assert plan is not None
    extb = [f for f in plan.fonts if f.family == fonts_mod.EXTB_FAMILY]
    assert len(extb) == 1, plan.fonts
    block = plan.css[plan.css.index(f'font-family: "{fonts_mod.EXTB_FAMILY}"'):]
    block = block[:block.index("}")]
    assert "unicode-range: U+20000-2A6DF" in block, block
    assert not any("不在内嵌字体里" in w for w in plan.warnings), plan.warnings
    result = _build(_book(_chapter("第一章", [SAMPLE_TEXT + EXTB_TEXT])),
                    fonts=True, font_selection=fx.roles)
    body_family = _font_family_in(_css_of(result), "body")
    assert body_family.find('"huoban-serif"') < body_family.find(f'"{fonts_mod.EXTB_FAMILY}"')
    # body 不覆盖 ExtB 时产生缺字告警
    plan2 = fonts_mod.plan_fonts(set(SAMPLE_TEXT) | set(EXTB_TEXT), roles={"body": str(fx.body)})
    assert plan2 is not None and any("不在内嵌字体里" in w for w in plan2.warnings), plan2.warnings


def case_fonttools_missing_degrades_with_warning():
    fx = _fixture()
    saved = (fonts_mod._ft_subset, fonts_mod._TTFont, fonts_mod._instancer)
    try:
        fonts_mod._ft_subset = None
        fonts_mod._TTFont = None
        fonts_mod._instancer = None
        plan = fonts_mod.plan_fonts(set(SAMPLE_TEXT), roles=fx.roles)
        assert plan is not None and not plan.fonts
        assert any("fontTools" in w for w in plan.warnings), plan.warnings
        result = _build(_book(_chapter("第一章", ["甲。"])), fonts=True, font_selection=fx.roles)
        assert result.data.startswith(b"PK")
        assert not any(n.startswith("OEBPS/Fonts/") for n in result.files)
        assert any("fontTools" in w for w in result.warnings), result.warnings
    finally:
        fonts_mod._ft_subset, fonts_mod._TTFont, fonts_mod._instancer = saved


def case_missing_chars_explicit_only():
    fx = _fixture()
    miss, name = fonts_mod.missing_chars(set(SAMPLE_TEXT))
    assert (miss, name) == ([], "")
    miss2, name2 = fonts_mod.missing_chars(set(SAMPLE_TEXT) | set(EXTB_TEXT),
                                           roles={"body": str(fx.body)})
    assert name2 == "body.ttf"
    assert all(ch in EXTB_TEXT for ch in miss2), miss2
    miss3, name3 = fonts_mod.missing_chars(set(SAMPLE_TEXT) | set(EXTB_TEXT),
                                           roles={"body": str(fx.head), "extb": str(fx.extb)})
    assert name3 == "head.ttf"
    assert not any(ch in EXTB_TEXT for ch in miss3), miss3


def case_plugin_config_managed_copy_and_degrade():
    fx = _fixture()
    td = tempfile.TemporaryDirectory(prefix="t2e-plugin-fonts-")
    saved_env = os.environ.get("HUOBAN_FONT_PLUGIN_DIR")
    try:
        plugin_dir = Path(td.name) / "plugins"
        os.environ["HUOBAN_FONT_PLUGIN_DIR"] = str(plugin_dir)
        original = Path(td.name) / "original.ttf"
        original.write_bytes(fx.body.read_bytes())
        rec = plugin_fonts.import_font("body", original)
        assert set(rec) == {"name", "sha256", "file"}, rec
        cfg = json.loads((plugin_dir / "config.json").read_text(encoding="utf-8"))
        assert cfg["version"] == 1 and cfg["roles"]["body"]["file"] == rec["file"], cfg
        assert (plugin_dir / "files" / rec["file"]).is_file()
        original.unlink()
        selection, warnings = plugin_fonts.resolve_selection()
        assert "body" in selection and not warnings, (selection, warnings)
        assert Path(selection["body"]).is_file()
        # 哈希不符 → 单角色降级告警
        copy = Path(selection["body"])
        copy.write_bytes(copy.read_bytes() + b"x")
        sel2, warn2 = plugin_fonts.resolve_selection()
        assert not sel2 and any("哈希不符" in w for w in warn2), (sel2, warn2)
        # 副本丢失
        copy.unlink()
        sel3, warn3 = plugin_fonts.resolve_selection()
        assert not sel3 and any("丢失" in w for w in warn3), (sel3, warn3)
        # 配置损坏
        (plugin_dir / "config.json").write_text("{broken", encoding="utf-8")
        sel4, warn4 = plugin_fonts.resolve_selection()
        assert not sel4 and any("损坏" in w for w in warn4), (sel4, warn4)
        # 坏字体导入被拒绝
        bad = Path(td.name) / "bad.ttf"
        bad.write_bytes(b"nope")
        rec_bad, problem = plugin_fonts.try_import_font("body", bad)
        assert rec_bad is None and problem, (rec_bad, problem)
        # 缺配置时为空选择且无告警
        empty_dir = Path(td.name) / "empty"
        sel5, warn5 = plugin_fonts.resolve_selection(empty_dir)
        assert sel5 == {} and warn5 == [], (sel5, warn5)
    finally:
        if saved_env is None:
            os.environ.pop("HUOBAN_FONT_PLUGIN_DIR", None)
        else:
            os.environ["HUOBAN_FONT_PLUGIN_DIR"] = saved_env
        td.cleanup()


def case_plugin_default_dir_and_path_traversal():
    td = tempfile.TemporaryDirectory(prefix="t2e-plugin-traversal-")
    saved_env = os.environ.get("HUOBAN_FONT_PLUGIN_DIR")
    saved_local = os.environ.get("LOCALAPPDATA")
    try:
        root = Path(td.name)
        local = root / "localappdata"
        local.mkdir()
        os.environ.pop("HUOBAN_FONT_PLUGIN_DIR", None)
        os.environ["LOCALAPPDATA"] = str(local)
        assert plugin_fonts.plugin_dir() == local / "huoban" / "plugins" / "fonts"
        os.environ["HUOBAN_FONT_PLUGIN_DIR"] = str(root / "override")
        assert plugin_fonts.plugin_dir() == root / "override"
        # config 里 file 不是受管 basename / sha256 不合法：整份拒绝，绝不读到目录外。
        font_bytes = _fixture().body.read_bytes()
        outside = root / "outside.ttf"
        outside.write_bytes(font_bytes)
        cfg_dir = root / "badcfg"
        (cfg_dir / "files").mkdir(parents=True)
        (cfg_dir / "files" / "escape.ttf").write_bytes(font_bytes)
        (cfg_dir / "config.json").write_text(
            json.dumps({"version": 1, "roles": {"body": {
                "name": "outside.ttf", "sha256": "0" * 64, "file": "../outside.ttf",
            }}}),
            encoding="utf-8",
        )
        sel, warnings = plugin_fonts.resolve_selection(cfg_dir)
        assert sel == {} and warnings and "损坏" in warnings[0], (sel, warnings)
        cfg_dir2 = root / "badcfg2"
        cfg_dir2.mkdir()
        (cfg_dir2 / "config.json").write_text(
            json.dumps({"version": 99, "roles": {}}), encoding="utf-8",
        )
        sel2, warnings2 = plugin_fonts.resolve_selection(cfg_dir2)
        assert sel2 == {} and warnings2 and "损坏" in warnings2[0], (sel2, warnings2)
    finally:
        if saved_env is None:
            os.environ.pop("HUOBAN_FONT_PLUGIN_DIR", None)
        else:
            os.environ["HUOBAN_FONT_PLUGIN_DIR"] = saved_env
        if saved_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = saved_local
        td.cleanup()


def case_all_xml_wellformed_with_fonts():
    fx = _fixture()
    book = _book(_chapter("第一章", ["甲。", Paragraph(text="按语", kind="note")]))
    result = _build(book, fonts=True, font_selection={"body": str(fx.body)})
    with zipfile.ZipFile(io.BytesIO(result.data)) as z:
        for name in z.namelist():
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                ET.fromstring(z.read(name))


_CASES = [
    case_plan_fonts_needs_explicit_roles,
    case_plan_roles_and_css_contract,
    case_same_file_multi_role_one_copy,
    case_build_empty_selection_matches_no_fonts,
    case_build_fonts_structure_and_roles,
    case_fs_type_policy_and_single_role_degrade,
    case_file_validation_rejects_bad_files,
    case_extb_only_when_used_and_uncovered_warns,
    case_fonttools_missing_degrades_with_warning,
    case_missing_chars_explicit_only,
    case_plugin_config_managed_copy_and_degrade,
    case_plugin_default_dir_and_path_traversal,
    case_all_xml_wellformed_with_fonts,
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
