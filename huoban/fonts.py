"""字体校验、子集化与规划工具（核心库里只按显式角色映射工作）。

0.7.0 起不再随包分发字体，也不再扫描系统字体替用户挑字：调用方（桌面插件
配置、网页 IndexedDB 注入、CLI 参数）给出「角色 → 字体文件路径」的显式映射，
这里只负责校验、子集化、拼 CSS 与降级。fontTools 仍是可选依赖，缺失时整条
插件降级为无字体并留下告警，绝不让打包失败。
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "BODY_FAMILY",
    "BODY_ROLE",
    "EXTB_FAMILY",
    "EXTB_ROLE",
    "HEADING_FAMILY",
    "HEADING_ROLE",
    "KAI_FAMILY",
    "KAI_ROLE",
    "MAX_FONT_BYTES",
    "ROLE_ORDER",
    "EmbeddedFont",
    "FontPlan",
    "font_problem",
    "missing_chars",
    "plan_fonts",
    "validate_font",
]

# fontTools 是可选依赖。除了 ImportError，还把任意异常一起吞掉：某些环境里
# fontTools 装了个半截（依赖缺失、ABI 不匹配）时抛的是别的异常，而这里的
# 语义只有一个 —— "用不了就降级"，不允许在 import 期把整个包带崩。
try:  # pragma: no cover - 取决于运行环境
    from fontTools import subset as _ft_subset
    from fontTools.ttLib import TTFont as _TTFont
    from fontTools.varLib import instancer as _instancer
except Exception:  # noqa: BLE001
    _ft_subset = None
    _TTFont = None
    _instancer = None

BODY_FAMILY = "huoban-serif"
HEADING_FAMILY = "huoban-sans"
EXTB_FAMILY = "huoban-extb"
KAI_FAMILY = "huoban-kai"

BODY_ROLE = "body"
HEADING_ROLE = "heading"
KAI_ROLE = "kai"
EXTB_ROLE = "extb"
ROLE_ORDER = (BODY_ROLE, HEADING_ROLE, KAI_ROLE, EXTB_ROLE)

# 单文件上限：128 MB。中文字库整包一般 10~40 MB，超过这个数多半不是正常字体。
MAX_FONT_BYTES = 128 * 1024 * 1024

# 接受用户显式选择的本地字体格式；.ttc/.otc 按第 0 面读取。
_FONT_EXTS = (".ttf", ".otf", ".ttc", ".otc")

# 补字字体管的码位范围。
_EXTB_LO = 0x20000
_EXTB_HI = 0x2A6DF
_EXTB_UNICODE_RANGE = f"U+{_EXTB_LO:04X}-{_EXTB_HI:04X}"

# fsType：受限许可嵌入、禁止子集化、仅位图嵌入。项目要裁子集，命中任一位都拒。
_FS_TYPE_UNSUITABLE = 0x0002 | 0x0100 | 0x0200

# 角色 → (包内文件名主干, 系统回退链占位符)。
_ROLE_SPEC: dict[str, tuple[str, str]] = {
    BODY_ROLE: ("serif", "__FONTS_BODY__"),
    HEADING_ROLE: ("sans", "__FONTS_HEAD__"),
    KAI_ROLE: ("kai", "__FONTS_KAI__"),
    EXTB_ROLE: ("extb", ""),
}
_ROLE_FAMILY = {
    BODY_ROLE: BODY_FAMILY,
    HEADING_ROLE: HEADING_FAMILY,
    KAI_ROLE: KAI_FAMILY,
    EXTB_ROLE: EXTB_FAMILY,
}

# 字重：正文与标题都实例化到 400。
_EMBED_WEIGHT = 400

# 输出扩展名 → (CSS src 里的 format() 关键字, manifest 的 media-type)。
_MEDIA_BY_EXT = {
    ".ttf": ("truetype", "font/ttf"),
    ".otf": ("opentype", "font/otf"),
}


@dataclass(frozen=True)
class EmbeddedFont:
    """一份要写进包的子集字体。"""

    family: str
    filename: str
    media_type: str
    data: bytes
    chars: int


@dataclass(frozen=True)
class FontPlan:
    """一次字体规划的结论：要嵌哪几份、CSS 头部长什么样、有什么要提醒的。"""

    fonts: list[EmbeddedFont]
    css: str
    warnings: list[str]


# ---------- 字体校验 ----------


def _open_font(path: Path, *, lazy: bool = True):
    """按第 0 面打开字体；fontTools 不可用/坏文件返回 None。"""
    if _TTFont is None:
        return None
    try:
        return _TTFont(str(path), fontNumber=0, recalcTimestamp=False, lazy=lazy)
    except Exception:  # noqa: BLE001 - 坏字体按不可嵌处理
        return None


def _size_problem(p: Path) -> tuple[int | None, str | None]:
    try:
        if not p.exists():
            return None, "文件不存在"
        if not p.is_file():
            return None, "不是普通文件"
        size = p.stat().st_size
    except OSError as exc:
        return None, f"无法读取文件（{exc}）"
    if size <= 0:
        return size, "是空文件"
    if size > MAX_FONT_BYTES:
        return size, f"文件过大（{size / 1024 / 1024:.1f} MB，上限 128 MB）"
    return size, None


def _font_table_problem(font) -> str | None:
    try:
        cmap = font["cmap"]
        tables = getattr(cmap, "tables", None)
    except KeyError:
        return "字体缺少 cmap 表"
    if tables is not None and not tables:
        return "字体的 cmap 表是空的"
    try:
        fs_type = int(font["OS/2"].fsType)
    except (KeyError, AttributeError, TypeError, ValueError):
        return "字体缺少可读的 OS/2.fsType"
    if fs_type & _FS_TYPE_UNSUITABLE:
        return f"字体自身的嵌入许可受限（fsType=0x{fs_type:04X}），不能内嵌或子集化"
    return None


def font_problem(path: str | Path) -> str | None:
    """校验用户字体；可用返回 None，否则返回一条人话原因。"""
    p = Path(path)
    _size, problem = _size_problem(p)
    if problem is not None:
        return problem
    if p.suffix.lower() not in _FONT_EXTS:
        return f"格式不支持（{p.suffix or '无扩展名'}，只支持 .ttf/.otf/.ttc/.otc）"
    if _TTFont is None:
        return "fontTools 不可用，无法读取字体"
    font = _open_font(p)
    if font is None:
        return "字体文件损坏或无法用 fontTools 打开"
    try:
        return _font_table_problem(font)
    finally:
        try:
            font.close()
        except Exception:  # noqa: BLE001
            pass


def validate_font(path: str | Path) -> bool:
    """字体是否可用于内嵌子集化。"""
    return font_problem(path) is None


def _allow_embed(path: str | Path) -> bool:
    """兼容旧内部调用名：等价于 validate_font。"""
    return validate_font(path)


# ---------- 字符集归一 ----------


def _normalize_chars(chars) -> set[str]:
    """归一调用方给的字符集：补 ASCII 可见字符与全角空格，剔掉不可见垃圾。"""
    out: set[str] = set()
    for ch in chars or ():
        if isinstance(ch, str) and len(ch) == 1:
            out.add(ch)
    out |= {chr(c) for c in range(0x20, 0x7F)}
    out.add("\u3000")
    out = {
        ch
        for ch in out
        if (ord(ch) >= 0x20 or ch in "\t\n\r")
        and ord(ch) not in (0x7F, 0xFFFE, 0xFFFF)
        and not (0xD800 <= ord(ch) <= 0xDFFF)
    }
    out.discard("\t")
    out.discard("\n")
    out.discard("\r")
    return out


# ---------- 子集化 ----------


def _sfnt_meta(font) -> tuple[str, str]:
    """按 sfnt 版本给出 (扩展名, media-type)。CFF 字体存成 .otf，别改名叫 .ttf。"""
    try:
        version = font.sfntVersion
    except AttributeError:  # pragma: no cover - 理论上不会发生
        version = "\x00\x01\x00\x00"
    return (".otf", "font/otf") if version == "OTTO" else (".ttf", "font/ttf")


def _cmap_chars(font) -> set[str]:
    """字体 cmap 覆盖的全部字符。"""
    have: set[str] = set()
    try:
        for table in font["cmap"].tables:
            have |= {chr(code) for code in table.cmap}
    except KeyError:
        return set()
    return have


_CMAP_CACHE: dict[tuple[str, int, int], set[str]] = {}


def _cmap_of(path: str) -> set[str]:
    """按路径缓存某个字体文件的 cmap 覆盖集。读不出来就当作"什么都没覆盖"。"""
    p = Path(path)
    try:
        st = p.stat()
        key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return set()
    if key not in _CMAP_CACHE:
        font = _open_font(p, lazy=True)
        try:
            _CMAP_CACHE[key] = _cmap_chars(font) if font is not None else set()
        finally:
            if font is not None:
                try:
                    font.close()
                except Exception:  # noqa: BLE001
                    pass
    return _CMAP_CACHE[key]


def _select_body_extb(
    roles: Mapping[str, object] | None,
    body_font: str | None,
    extb_font: str | None,
) -> tuple[object | None, object | None]:
    selected: dict[str, object] = {}
    if isinstance(roles, Mapping):
        for role in ROLE_ORDER:
            if role in roles and roles[role]:
                selected[role] = roles[role]
    if body_font and BODY_ROLE not in selected:
        selected[BODY_ROLE] = body_font
    if extb_font and EXTB_ROLE not in selected:
        selected[EXTB_ROLE] = extb_font
    return selected.get(BODY_ROLE), selected.get(EXTB_ROLE)


def missing_chars(
    chars: set[str],
    roles: Mapping[str, object] | None = None,
    *,
    body_font: str | None = None,
    extb_font: str | None = None,
    body: str | None = None,
    extb: str | None = None,
    font_dirs: Iterable[Path | str] | None = None,  # noqa: ARG001 - 兼容旧调用，已不扫描
) -> tuple[list[str], str]:
    """只读显式选中的 body + extb 字体覆盖，返回 (缺的字, 正文字体文件名)。"""
    del font_dirs
    if _TTFont is None:
        return [], ""
    body_font = body_font or body
    extb_font = extb_font or extb
    body_path, extb_path = _select_body_extb(roles, body_font, extb_font)
    if not body_path:
        return [], ""
    body = Path(str(body_path))
    if not body.is_file():
        return [], ""
    covered = set(_cmap_of(str(body)))
    if not covered and font_problem(body) is not None:
        return [], ""
    if extb_path and Path(str(extb_path)).is_file():
        covered |= _cmap_of(str(extb_path))
    wanted = _normalize_chars(chars)
    return sorted(wanted - covered), body.name


def _subset_bytes(path: Path, chars: set[str], *, weight: int = _EMBED_WEIGHT):
    """把字体裁成只含 chars 的子集，返回 (字节, 扩展名, media-type, 实际覆盖字符)。"""
    font = _TTFont(str(path), fontNumber=0, recalcTimestamp=False)
    covered = _cmap_chars(font)
    payload = "".join(sorted(chars & covered))

    options = _ft_subset.Options()
    options.drop_tables += ["DSIG", "meta"]
    options.notdef_outline = True
    subsetter = _ft_subset.Subsetter(options=options)
    subsetter.populate(text=payload)
    subsetter.subset(font)

    try:
        axes = {axis.axisTag for axis in font["fvar"].axes}
    except (KeyError, AttributeError):
        axes = set()
    if "wght" in axes and _instancer is not None:
        font = _instancer.instantiateVariableFont(font, {"wght": weight}, inplace=False)

    ext, media = _sfnt_meta(font)
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue(), ext, media, chars & covered


# ---------- CSS / 路径 ----------


def _font_face_css(family: str, url: str, fmt: str, *, unicode_range: str | None = None) -> str:
    """拼一条只写 url() 的 @font-face（不写死任何系统字体 local 名）。"""
    parts = [f'url("{url}") format("{fmt}")']
    range_line = f"    unicode-range: {unicode_range};\n" if unicode_range else ""
    return (
        "@font-face {\n"
        f'    font-family: "{family}";\n'
        "    src: " + ",\n         ".join(parts) + ";\n"
        "    font-weight: normal;\n"
        "    font-style: normal;\n"
        "    font-display: swap;\n"
        + range_line
        + "}\n"
    )


def _pkg_href(filename: str) -> str:
    return filename.removeprefix("OEBPS/")


def _pkg_url(filename: str) -> str:
    return "../" + _pkg_href(filename)


def _normalize_roles(roles: Mapping[str, object] | None) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not isinstance(roles, Mapping):
        return out
    for role in ROLE_ORDER:
        raw = roles.get(role)
        if not raw:
            continue
        if isinstance(raw, Mapping):
            raw = raw.get("path") or raw.get("file") or ""
        text = str(raw).strip() if raw is not None else ""
        if text:
            out[role] = Path(text)
    return out


def _plan_one_role(
    role: str,
    source: Path,
    wanted: set[str],
    *,
    cache: dict[str, tuple[bytes, str, str, set[str]]],
    filenames: dict[str, str],
    warnings: list[str],
):
    """校验并子集化一个角色，失败返回 None 并写告警。"""
    problem = font_problem(source)
    if problem is not None:
        warnings.append(
            f"字体 {source.name} 无法用于 {role}（{problem}）：{role} 退回系统字体回退链",
        )
        return None
    key = str(source.resolve()) if source.exists() else str(source)
    try:
        if key not in cache:
            cache[key] = _subset_bytes(source, wanted)
        data, ext, media, have = cache[key]
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"字体 {source.name} 子集化失败（{exc}）：{role} 退回系统字体")
        return None
    if key not in filenames:
        stem = _ROLE_SPEC[role][0]
        filenames[key] = f"OEBPS/Fonts/{stem}{ext}"
    return filenames[key], data, media, have


def plan_fonts(
    chars: set[str],
    roles: Mapping[str, object] | None = None,
    *,
    body_font: object | None = None,
    heading_font: object | None = None,
    kai_font: object | None = None,
    extb_font: object | None = None,
) -> FontPlan | None:
    """按显式角色映射规划本次要内嵌的字体。

    `roles`: `{role: 字体文件路径}`，role 仅认 body / heading / kai / extb。
    没有任何角色映射时返回 None（与关闭字体同口径，不产生告警）。
    某角色失败只跳过它自己；全部失败或 fontTools 不可用时返回带 warnings 的
    空 FontPlan，由调用方记录告警并照常出无字体 EPUB。
    """
    merged: dict[str, object] = dict(roles) if isinstance(roles, Mapping) else {}
    for role, value in (
        (BODY_ROLE, body_font), (HEADING_ROLE, heading_font),
        (KAI_ROLE, kai_font), (EXTB_ROLE, extb_font),
    ):
        if value and role not in merged:
            merged[role] = value
    selected = _normalize_roles(merged)
    if not selected:
        return None
    if _ft_subset is None or _TTFont is None:
        warnings = []
        for role, source in selected.items():
            try:
                if not source.is_file():
                    warnings.append(f"字体 {source.name} 无法用于 {role}（文件不存在）：{role} 退回系统字体回退链")
                elif source.stat().st_size <= 0:
                    warnings.append(f"字体 {source.name} 无法用于 {role}（是空文件）：{role} 退回系统字体回退链")
            except OSError:
                warnings.append(f"字体 {source.name} 无法用于 {role}（无法读取）：{role} 退回系统字体回退链")
        warnings.append("fontTools 不可用：无法内嵌字体，所有角色退回系统字体回退链")
        return FontPlan(fonts=[], css="", warnings=warnings)

    wanted = _normalize_chars(chars)
    warnings: list[str] = []
    fonts: list[EmbeddedFont] = []
    css_blocks: list[str] = []
    covered_all: set[str] = set()
    cache: dict[str, tuple[bytes, str, str, set[str]]] = {}
    filenames: dict[str, str] = {}

    for role in (BODY_ROLE, HEADING_ROLE, KAI_ROLE):
        source = selected.get(role)
        if source is None:
            continue
        got = _plan_one_role(role, source, wanted, cache=cache, filenames=filenames, warnings=warnings)
        if got is None:
            continue
        filename, data, media, have = got
        family = _ROLE_FAMILY[role]
        if not any(f.filename == filename for f in fonts):
            fonts.append(EmbeddedFont(
                family=family, filename=filename, media_type=media, data=data, chars=len(have),
            ))
        css_blocks.append(
            _font_face_css(family, _pkg_url(filename), _MEDIA_BY_EXT[Path(filename).suffix][0]),
        )
        covered_all |= have

    extb_source = selected.get(EXTB_ROLE)
    extb_wanted = {ch for ch in wanted if _EXTB_LO <= ord(ch) <= _EXTB_HI}
    if extb_source is not None:
        problem = font_problem(extb_source)
        if problem is not None:
            warnings.append(
                f"补字字体 {extb_source.name} 无法用于 {EXTB_ROLE}（{problem}）：{EXTB_ROLE} 退回系统字体回退链",
            )
        elif extb_wanted:
            overlap: set[str] = set()
            font = _open_font(extb_source, lazy=True)
            try:
                overlap = extb_wanted & _cmap_chars(font) if font is not None else set()
            finally:
                if font is not None:
                    try:
                        font.close()
                    except Exception:  # noqa: BLE001
                        pass
            if overlap:
                key = str(extb_source.resolve()) if extb_source.exists() else str(extb_source)
                try:
                    if key not in cache:
                        cache[key] = _subset_bytes(extb_source, overlap)
                    data, ext, media, have = cache[key]
                except Exception as exc:  # noqa: BLE001
                    warnings.append(
                        f"补字字体 {extb_source.name} 子集化失败（{exc}）：缺字会落到系统回退字体",
                    )
                else:
                    if key not in filenames:
                        filenames[key] = f"OEBPS/Fonts/{_ROLE_SPEC[EXTB_ROLE][0]}{ext}"
                    filename = filenames[key]
                    if not any(f.filename == filename for f in fonts):
                        fonts.append(EmbeddedFont(
                            family=EXTB_FAMILY,
                            filename=filename,
                            media_type=media,
                            data=data,
                            chars=len(have),
                        ))
                    css_blocks.append(_font_face_css(
                        EXTB_FAMILY,
                        _pkg_url(filename),
                        _MEDIA_BY_EXT[Path(filename).suffix][0],
                        unicode_range=_EXTB_UNICODE_RANGE,
                    ))
                    covered_all |= have

    if not fonts:
        if warnings:
            return FontPlan(fonts=[], css="", warnings=warnings)
        return None

    missing = sorted(wanted - covered_all)
    if missing:
        sample = "".join(missing[:8])
        warnings.append(
            f"有 {len(missing)} 种字符不在内嵌字体里（如 {sample}）：这些字会落到系统回退字体",
        )

    return FontPlan(fonts=fonts, css="\n".join(css_blocks), warnings=warnings)
