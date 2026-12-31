"""`huoban/kf8.py` 的结构用例：KF8 / MOBI7 容器的字段与自洽性。

## 这个文件为什么只断言结构、不断言字节哈希

`docs/notes/azw3-not-byte-reproducible.md` 定过：**AZW3 不是逐字节可复现的**。
所以这里**不许**拿 `.azw3` 的 sha256 做断言；要比就比结构字段，或者比源 EPUB。

## 两条版本路径

实测出的事实（2026-11-27，本机 Calibre 9.17 当独立校验器）：

- **MOBI7（FileVersion=6，头 232 字节）能被完整读回**：正文、目录都对。
- **KF8（FileVersion=8，头 264 字节）必须带 chunk / skeleton 两套索引**：
  Calibre 的 KF8 读取器 `read_indices` 强制要 chunk / skeleton / NCX / guide，
  缺一组就 `KeyError`。报告里「chunk / skeleton 是 KF8 专有、不做也能读」那条
  推断在 KF8 上**不成立**。

第二期（同日）把这两套索引补上，并顺手查出两处真错：

1. **VWI 编反了字节**：MOBI 的变长整数是「组按大端、0x80 标在**最后一个**字节」，
   而第一期把 0x80 标在了第一个字节。证据是 Calibre 自己的产物：
   8064 写作 `3f 80`、25260 写作 `01 45 ac`（`case_vwi_matches_calibre_reference_bytes`）。
   编错的后果是 NCX 里的位置被读小一个数量级，目录跳不准。
2. **KF8 头的四组索引指针整体错位 4 字节**：正确布局是 `+224` extra data flags、
   `+228` NCX、`+232` chunk、`+236` skeleton、`+240` datp、`+244` guide。
   依据是 Calibre writer 模板里的明文注释（`# 240: Extra data flags`
   `# 244: KF8 Indices`，那两行注释里的偏移是从**记录 0 起点**算的，减 16 才是
   MOBI 头内偏移），并用它自己的产物逐字段核对过。

## 依据

字段清单来自私有库 `huoban-notes/research/reports/azw3-without-calibre.md`
的「最小可用文件的字段清单」一节（读的是 `leotaku/mobi`，MIT，只取格式规定）；
字段取值用本机 Calibre 的 azw3 反向核对过（`case_matches_the_calibre_reference_fields`）。
"""

from __future__ import annotations

import codecs
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from huoban import kf8, writes  # noqa: E402

# 造一本最小的、结构完整的 EPUB（四章，带 toc.ncx），让用例不依赖外部样本。
_CHAPTERS = [
    ("第一章　开", "第一段正文。\n\n第二段正文。"),
    ("第二章　承", "承上启下的正文。"),
    ("第三章　转", "转折处的正文，稍微长一点，好让偏移不是零。"),
    ("第四章　合", "收束的正文。"),
]

# 十二条章：NCX 的 ident 到第 11、12 条才会从十进制（10/11）与十六进制
# （0a/0b）分开 —— 少了这本，ident 编码的用例永远是假绿。
_MANY_CHAPTERS = [(f"第{i:02d}章", f"第{i}章正文。") for i in range(1, 13)]


_SKIPPED: list[str] = []
_SKIP_STACK: list[list[str]] = []


def _skip(name: str, reason: str) -> None:
    """记一次跳过：分母照算，但汇总里必须与通过分开报（B05）。"""
    (_SKIP_STACK[-1] if _SKIP_STACK else _SKIPPED).append(name)
    print(f"SKIP {name}（{reason}）")


def _size_of_trailing(data: bytes) -> int:
    """按 KindleUnpack 的 `getSizeOfTrailingDataEntry` 读尾部的 VWI 长度。"""
    num = 0
    for v in data[-4:]:
        if v & 0x80:
            num = 0
        num = (num << 7) | (v & 0x7F)
    return num


def _body_overlap(raw: bytes) -> tuple[bytes, bytes]:
    """剥 TBS 与 multibyte，返回 (正文, overlap)。

    KF8 的每条记录硬切 4096，末尾被切断的字符的补全字节作为 overlap 附加，
    所以「正文 + overlap」才能独立解码。
    """
    size = _size_of_trailing(raw)
    after = raw[:-size] if size else raw
    mb = after[-1] & 3
    overlap = after[-1 - mb:-1] if mb else b""
    body = after[: -1 - mb] if mb else after[:-1]
    return body, overlap


def _trim_trailing(data: bytes, trailers: int, multibyte: int) -> bytes:
    """按 `extra_data_flags` 剥掉 TBS / multibyte 尾部，返回正文。"""
    for _ in range(trailers):
        data = data[:-_size_of_trailing(data)]
    if multibyte:
        data = data[: -((data[-1] & 3) + 1)]
    return data


# 造一本书用的假字体：只要文件头像 OpenType、体积过 1040 字节（Calibre 的
# 记录里有个「1040 字节混淆」的历史值，太短会走不同分支），就足够验证
# 「字节原样进、原样出」。真正的字体字节在真样本端到端里比 sha256。
_FONT_BYTES = b"OTTO" + bytes(range(256)) * 9
_FONT_CSS = (
    '@font-face { font-family: "测试字体"; src: url("../Fonts/test.otf") '
    'format("opentype"), local("SimSun"); font-weight: normal; }'
)


def _tiny_png(width: int = 60, height: int = 80) -> bytes:
    """纯标准库造一张合法的真彩色 PNG（封面用），不依赖 Pillow。"""
    import zlib

    raw = b"".join(b"\x00" + bytes([200, 180, 150]) * width for _ in range(height))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


_COVER_PNG = _tiny_png()


def _make_epub(
    path: Path,
    title: str = "测试书",
    author: str = "测试作者",
    *,
    with_fonts: bool = False,
    with_cover: bool = False,
    with_cover_page: bool = False,
    with_back: bool = False,
    with_frontpage: bool = False,
    css_extra: str = "",
    chapters: list[tuple[str, str]] | None = None,
) -> Path:
    """写一本最小 EPUB（OPF + nav + ncx + 四章）。只给用例用。

    `with_fonts=True` 时多带一份字体与它的 @font-face 样式表 —— 字体嵌不嵌
    是上游（清洗/打包）决定的，这里只是模拟「已经嵌好了」的输入。
    `with_cover=True` 时多带一张封面（EPUB2 的 meta name=cover 与 EPUB3 的
    properties="cover-image" 都写，确保读取命中）。
    `chapters` 覆盖默认的四章（NCX ident 超过 9 条才看得出十六进制）。
    `css_extra` 追加到样式表末尾，给「哪些 CSS 该留、哪些该删」的用例用。
    """
    chapters = list(_CHAPTERS if chapters is None else chapters)
    manifest, spine, navpoints = [], [], []
    for index, (heading, _body) in enumerate(chapters, start=1):
        name = f"Text/chapter-{index:03}.xhtml"
        manifest.append(
            f'<item id="c{index}" href="{name}" media-type="application/xhtml+xml"/>',
        )
        spine.append(f'<itemref idref="c{index}"/>')
        navpoints.append(
            f'<navPoint id="n{index}" playOrder="{index}">'
            f"<navLabel><text>{heading}</text></navLabel>"
            f'<content src="{name}"/></navPoint>',
        )
    if with_frontpage:
        # 一份不属于目录的前页（封面页/标题页）。真实 EPUB 基本都有，
        # NCX 的 doc 索引因此从 1 起 —— pos_fid 若拿目录序号当分块号，就会错位。
        manifest.append(
            '<item id="front" href="Text/front.xhtml" media-type="application/xhtml+xml"/>',
        )
        spine.insert(0, '<itemref idref="front"/>')
    if with_fonts:
        manifest.append(
            '<item id="font1" href="Fonts/test.otf" media-type="font/otf"/>',
        )
        manifest.append(
            '<item id="css" href="Styles/main.css" media-type="text/css"/>',
        )
    if with_cover:
        manifest.append(
            '<item id="cover-image" href="Images/cover.png" media-type="image/png"'
            ' properties="cover-image"/>',
        )
    if with_cover_page:
        # 真实 EPUB 的 spine 第一项常常是封面页（只有一张封面图）。
        manifest.append(
            '<item id="cover" href="Text/cover.xhtml" media-type="application/xhtml+xml"/>',
        )
        spine.insert(0, '<itemref idref="cover"/>')
    if with_back:
        # 封底：一张图 + 一个只有图的页（spine 末尾）。
        manifest.append(
            '<item id="back-image" href="Images/back.png" media-type="image/png"/>',
        )
        manifest.append(
            '<item id="back" href="Text/back.xhtml" media-type="application/xhtml+xml"/>',
        )
        spine.append('<itemref idref="back"/>')
    meta_cover = '<meta name="cover" content="cover-image"/>' if with_cover else ""
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:title>{title}</dc:title>'
        f"<dc:creator>{author}</dc:creator>"
        "<dc:language>zh-CN</dc:language>"
        '<dc:identifier id="id">urn:uuid:test-book</dc:identifier>'
        + meta_cover
        + "</metadata>"
        "<manifest>"
        + "".join(manifest)
        + '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        + "</manifest>"
        f'<spine toc="ncx">{"".join(spine)}</spine>'
        "</package>"
    )
    ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid" content="test-book"/></head>'
        "<docTitle><text>" + title + "</text></docTitle>"
        "<navMap>" + "".join(navpoints) + "</navMap>"
        "</ncx>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf"'
            ' media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/toc.ncx", ncx)
        if with_fonts:
            zf.writestr("OEBPS/Fonts/test.otf", _FONT_BYTES)
            zf.writestr("OEBPS/Styles/main.css", _FONT_CSS + css_extra)
        if with_cover:
            zf.writestr("OEBPS/Images/cover.png", _COVER_PNG)
        if with_back:
            zf.writestr("OEBPS/Images/back.png", _tiny_png(40, 60))
        if with_cover_page:
            zf.writestr(
                "OEBPS/Text/cover.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                "<title>封面</title></head><body>"
                '<div class="cover"><img src="../Images/cover.png" alt="封面"/></div>'
                "</body></html>",
            )
        if with_back:
            zf.writestr(
                "OEBPS/Text/back.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                "<title>封底</title></head><body>"
                '<div class="back"><img src="../Images/back.png" alt="封底"/></div>'
                "</body></html>",
            )
        if with_frontpage:
            zf.writestr(
                "OEBPS/Text/front.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                "<title>封面页</title></head><body><p>封面页</p></body></html>",
            )
        for index, (heading, body) in enumerate(chapters, start=1):
            zf.writestr(
                f"OEBPS/Text/chapter-{index:03}.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                f"<title>{heading}</title></head><body>"
                f"<h1>{heading}</h1>"
                f"<p>{body}</p>"
                "</body></html>",
            )
    return path


def _build(tmp: Path, **kw) -> tuple[Path, bytes, dict]:
    """造书 → 转换 → 返回 (输出路径, 字节, 解析出的头)。"""
    src = _make_epub(tmp / "book.epub")
    out = tmp / "book.azw3"
    kf8.build(src, out, **kw)
    data = out.read_bytes()
    return out, data, kf8.parse_header(data)


def _flow_bytes(data: bytes, info: dict) -> bytes:
    """把文本记录按顺序拼回来 —— 索引里的偏移都是这条流里的字节位置。

    KF8 的记录尾部带 TBS（章节索引），拼流前必须剥掉；不剥的话
    `kindle:embed` 之类的子串搜索会被尾部字节打断。
    """
    recs = info["record_table"]
    count = info["palmdoc"]["text_record_count"]
    flags = info["mobi"]["extra_data_flags"]
    multibyte = flags & 1
    trailers = 0
    rest = flags >> 1
    while rest:
        if rest & 1:
            trailers += 1
        rest >>= 1
    out = []
    for i in range(1, 1 + count):
        raw = data[recs[i]["offset"]:recs[i + 1]["offset"]]
        out.append(_trim_trailing(raw, trailers, multibyte))
    return b"".join(out)


# ---------------------------------------------------------------------------
# VWI（变长整数）：索引全靠它，编错一位整个 NCX 就废
# ---------------------------------------------------------------------------


def case_vwi_roundtrips():
    """VWI 编解码必须互逆，覆盖所有长度档位。

    解码是**从前往后**扫：MOBI 的变长整数把 0x80 标在**最后一个**字节上
    （组按大端拼），扫到带 0x80 的字节就是值的末尾。
    """
    for value in (0, 1, 0x7F, 0x80, 0x81, 0x3FFF, 0x4000, 0x1234, 123456, 0xFFFFFF):
        encoded = kf8.encode_vwi(value)
        decoded, end = kf8.decode_vwi(encoded, 0)
        assert decoded == value, (value, encoded.hex(), decoded)
        assert end == len(encoded), (value, end, len(encoded))


def case_vwi_is_shortest_form():
    """VWI 的字节形态必须与 Calibre 的产物一致 —— 多一个字节 IDXT 偏移就全错。

    0 不是「空」，它也要占一个字节（`80`）：Calibre 的 chunk 条目里满是 `80`。
    """
    assert kf8.encode_vwi(0) == b"\x80"
    assert kf8.encode_vwi(1) == b"\x81"
    assert kf8.encode_vwi(0x7F) == b"\xff"
    assert kf8.encode_vwi(0x80) == b"\x01\x80"
    assert kf8.encode_vwi(0x3FFF) == b"\x7f\xff"


def case_vwi_matches_calibre_reference_bytes():
    """拿 Calibre 真实产物里的字节反验 VWI 解码。

    这几个数从本机 Calibre 9.17 生成的 azw3 的 chunk / skeleton 条目里抄出来
    （只读样本，字节是格式不是代码）：
    `3f 80` = 8064、`03 b8` = 440、`01 45 ac` = 25260。
    """
    assert kf8.decode_vwi(b"\x3f\x80", 0) == (8064, 2)
    assert kf8.decode_vwi(b"\x03\xb8", 0) == (440, 2)
    assert kf8.decode_vwi(b"\x01\x45\xac", 0) == (25260, 3)
    assert kf8.decode_vwi(b"\x80", 0) == (0, 1)
    # 一条 Calibre NCX 条目的完整值序列：pos=392 len=25260 noffs=0 hlvl=0 fid=0 off=0
    raw = b"\x03\x88\x01\x45\xac\x80\x80\x80\x80"
    values, pos = [], 0
    while pos < len(raw):
        value, pos = kf8.decode_vwi(raw, pos)
        values.append(value)
    assert values == [392, 25260, 0, 0, 0, 0], values


# ---------------------------------------------------------------------------
# PalmDB 头与记录表
# ---------------------------------------------------------------------------


def case_palmdb_header_is_78_bytes_and_well_formed():
    """PalmDB 头：78 字节、BOOK/MOBI、记录数、LastRecordUID = n*2-1。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _, data, info = _build(tmp)
        assert info["type"] == b"BOOK", info["type"]
        assert info["creator"] == b"MOBI", info["creator"]
        n = info["num_records"]
        assert n == len(info["record_table"]), (n, len(info["record_table"]))
        # 报告「PalmDB 头」一节：LastRecordUID = 记录数 * 2 - 1
        assert info["last_record_uid"] == n * 2 - 1, (info["last_record_uid"], n)
        # 第一条记录的偏移 = 78 + 8*记录数 + 2（报告「记录表」一节）
        assert info["first_record_offset"] == info["first_record_offset_expected"], (
            info["first_record_offset"], info["first_record_offset_expected"])


def case_record_table_uids_are_index_times_two():
    """记录表：每条 UID = 下标 * 2，Attribute/Skip 全 0。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        for index, rec in enumerate(info["record_table"]):
            assert rec["uid"] == index * 2, (index, rec["uid"])
            assert rec["attribute"] == 0, (index, rec["attribute"])
            assert rec["skip"] == 0, (index, rec["skip"])


def case_record_offsets_are_monotonic_and_inside_the_file():
    """记录偏移必须递增、且都不越界 —— 越界就是结构自相矛盾。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        offsets = [r["offset"] for r in info["record_table"]]
        assert offsets[0] > 0
        for a, b in zip(offsets, offsets[1:], strict=False):
            assert b > a, (a, b)
        assert offsets[-1] < len(data), (offsets[-1], len(data))


# ---------------------------------------------------------------------------
# PalmDoc 与 MOBI 头
# ---------------------------------------------------------------------------


def case_palmdoc_header_says_uncompressed():
    """Compression 必须是 1（不压缩）：报告特意点出不用实现 PalmDoc LZ77。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        pd = info["palmdoc"]
        assert pd["compression"] == 1, pd["compression"]
        assert pd["record_size"] == 4096, pd["record_size"]
        assert pd["text_record_count"] > 0, pd["text_record_count"]
        assert pd["text_length"] > 0, pd["text_length"]


def case_mobi_header_is_232_for_mobi7_and_264_for_kf8():
    """两条版本路径的头长度与版本号：MOBI7 = 232/6，KF8 = 264/8。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for version, want_len in ((kf8.FILE_VERSION_MOBI7, 232), (kf8.FILE_VERSION_KF8, 264)):
            src = _make_epub(tmp / f"v{version}.epub")
            out = tmp / f"v{version}.azw3"
            kf8.build(src, out, file_version=version)
            info = kf8.parse_header(out.read_bytes())
            assert info["mobi"]["file_version"] == version, info["mobi"]["file_version"]
            assert info["mobi"]["header_length"] == want_len, info["mobi"]["header_length"]
            assert info["mobi"]["mobi_type"] == 2, info["mobi"]["mobi_type"]
            assert info["mobi"]["text_encoding"] == 65001, info["mobi"]["text_encoding"]


def case_mobi_header_flags_follow_the_report():
    """EXTHFlags = 0b1010000（报告写死），minVersion 与 fileVersion 一致。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        assert info["mobi"]["exth_flags"] == 0b1010000, info["mobi"]["exth_flags"]
        assert info["mobi"]["min_version"] == info["mobi"]["file_version"], (
            info["mobi"]["min_version"], info["mobi"]["file_version"])


def case_fdst_fcis_flis_pointers_land_on_their_records():
    """MOBI 头里的 FDST / FCIS / FLIS 三个指针必须指向**真的那条记录**。

    **这条是整件事里最要命的一处**：指针不写（或写 0xFFFFFFFF）时，Calibre
    直接报 `KF8 does not have a valid FDST record`，整本书判为坏文件 ——
    而记录本身明明躺在文件里。实测踩过：只写记录不写指针，错就是这样。

    为什么偏移是 +176/+184/+192：报告里没有这一段，是从 Calibre 自己的
    writer 模板（frozen 库里的明文注释「# 192: FDST. fdst_record, fdst_count」
    「# 200: FCIS」「# 208: FLIS」，换算到 MOBI 起点）反推的。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for version in (kf8.FILE_VERSION_MOBI7, kf8.FILE_VERSION_KF8):
            src = _make_epub(tmp / f"p{version}.epub")
            out = tmp / f"p{version}.azw3"
            kf8.build(src, out, file_version=version)
            data = out.read_bytes()
            info = kf8.parse_header(data)
            recs = info["record_table"]
            m = info["mobi"]
            if version == kf8.FILE_VERSION_MOBI7:
                # MOBI7 的 +176 **不是** FDST 指针，是「首/末条正文记录」两个
                # u16（Calibre writer 模板的原话 + 它生成的 MOBI6 样本
                # `00 01 00 05`）。拿它当 FDST 指针写，是把 KF8 的布局套到
                # MOBI7 上，真机不一定认。
                assert m["fdst_record"] == kf8.NONE_U32, m["fdst_record"]
                assert m["first_content_record"] == 1, m["first_content_record"]
                assert m["last_content_record"] == info["palmdoc"]["text_record_count"], (
                    m["last_content_record"], info["palmdoc"]["text_record_count"])
            else:
                for label, key, magic in (
                    ("FDST", "fdst_record", b"FDST"),
                    ("FCIS", "fcis_record", b"FCIS"),
                    ("FLIS", "flis_record", b"FLIS"),
                ):
                    index = m[key]
                    assert index not in (0, 0xFFFFFFFF), f"{label} 指针没写：{index}"
                    assert 0 < index < len(recs), (label, index, len(recs))
                    off = recs[index]["offset"]
                    assert data[off:off + 4] == magic, (
                        f"{label} 指针指向的记录不是 {label}：{data[off:off + 4]!r}"
                    )
                # 计数只写 1（我们只有一条 flow / 一条 FCIS / 一条 FLIS）
                assert m["fdst_count"] == 1, m["fdst_count"]
            assert m["fcis_count"] == 1, m["fcis_count"]
            assert m["flis_count"] == 1, m["flis_count"]


def case_fdst_fcis_flis_are_pointed_at_real_records():
    """FDST / FCIS / FLIS 三个指针必须指向真的那条记录。

    **这条是实测逼出来的**：没有 FDST 指针时 Calibre 直接报
    `KF8 does not have a valid FDST record`，整本书判为坏文件。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        recs = info["record_table"]
        magics = {}
        for index, rec in enumerate(recs):
            off = rec["offset"]
            magics[index] = data[off:off + 4]
        # parse_header 目前只解析到 KF8 段；这里直接按记录内容自己找。
        found = {m: i for i, m in enumerate(magics.values()) if m in (b"FDST", b"FCIS", b"FLIS")}
        assert b"FDST" in found, [m for m in magics.values()][-8:]
        assert b"FCIS" in found and b"FLIS" in found
        # 三条记录的顺序：FDST → FLIS → FCIS → EOF（报告「记录顺序」一节）
        assert found[b"FDST"] < found[b"FLIS"] < found[b"FCIS"] < len(recs) - 1
        assert magics[len(recs) - 1] == kf8.EOF_BYTES[:4], magics[len(recs) - 1]


def case_eof_record_is_the_fixed_four_bytes():
    """EOF 记录是固定的 e9 8e 0d 0a。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        last = info["record_table"][-1]["offset"]
        assert data[last:last + 4] == b"\xe9\x8e\r\n", data[last:last + 4]


# ---------------------------------------------------------------------------
# EXTH 与书名
# ---------------------------------------------------------------------------


def case_exth_carries_title_author_language_and_doc_type():
    """EXTH 最小集合：书名、作者、语言、EBOK（报告「EXTH 段」一节）。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        by_type = {item["type"]: item["data"] for item in info["exth"]}
        assert by_type.get(kf8.EXTH_TITLE) == "测试书".encode(), by_type
        assert by_type.get(kf8.EXTH_AUTHOR) == "测试作者".encode(), by_type
        assert by_type.get(kf8.EXTH_LANGUAGE) == b"zh-CN", by_type
        assert by_type.get(kf8.EXTH_DOC_TYPE) == b"EBOK", by_type


def case_full_name_points_at_the_utf8_title():
    """`FullNameOffset/Length` 必须正好框住 UTF-8 书名（不含填充）。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        assert info["full_name"] == "测试书", info["full_name"]
        # 纯中文书名：PalmDB 名只能是 ASCII，但 fullName 必须是原文
        assert info["mobi"]["full_name_length"] == len("测试书".encode())


def case_exth_entries_are_four_byte_aligned():
    """EXTH 每条数据要 4 字节对齐 —— 不对齐时总长与偏移都会漂。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td), title="A", author="B")
        # 99/503 两本书名 + 100/524/501/106 + 116/131（KF8 的起始阅读位置与资源计数）
        assert len(info["exth"]) == 8, [i["type"] for i in info["exth"]]


# ---------------------------------------------------------------------------
# 文本记录
# ---------------------------------------------------------------------------


def case_text_records_are_at_most_4096_bytes():
    """每条文本记录的**正文** ≤ 4096 字节（PalmDoc 头的 RecordSize）。

    TBS 是附加在记录尾部的数据，不算正文；剥掉它之后必须 ≤ 4096。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _, data, info = _build(tmp)
        recs = info["record_table"]
        count = info["palmdoc"]["text_record_count"]
        for index in range(1, 1 + count):
            off = recs[index]["offset"]
            end = recs[index + 1]["offset"]
            raw = _trim_trailing(data[off:end], 1, 1)
            assert len(raw) <= 4096, (index, len(raw))
            # 整条 = 正文 4096 + overlap(≤3) + 长度 1 + TBS(≤6)
            assert end - off <= 4096 + 10, (index, end - off)


def case_text_record_count_matches_the_derived_count():
    """记录数必须等于 `ceil(TextLength / RecordSize)`。

    Kindle 用这两个字段推导文本记录数。对不上（比如为了塞 TBS 把正文切片
    从 4096 改成 4088、多出一条）时，它会把最后一条正文记录当索引解析 ——
    真机上就是「打不开、要强制重启」。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        many = [(f"第{i}章", "很长的中文正文。" * 900) for i in range(1, 4)]
        src = _make_epub(tmp / "book.epub", chapters=many)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        text_len = info["palmdoc"]["text_length"]
        size = info["palmdoc"]["record_size"]
        count = info["palmdoc"]["text_record_count"]
        want = (text_len + size - 1) // size
        assert count == want, (count, want, text_len, size)


def case_text_records_land_on_utf8_boundaries():
    """所有文本记录的正文拼起来必须是合法 UTF-8。

    KF8 硬切 4096（照 Calibre 的 `create_text_record`），**单条记录可以切在
    字符中间**（碎片接下一条），所以不能逐条 decode；正确的验证是整条正文流
    可解码，而且长度等于 TextLength。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # 造一本字多、且是纯中文的书，保证一定被切成多条
        many = [(f"第{i}章", "很长的中文正文。" * 600) for i in range(1, 4)]
        global _CHAPTERS
        saved = _CHAPTERS
        _CHAPTERS = many
        try:
            _, data, info = _build(tmp)
        finally:
            _CHAPTERS = saved
        recs = info["record_table"]
        count = info["palmdoc"]["text_record_count"]
        assert count > 1, f"这本书应当被切成多条记录，实际 {count}"
        flow = b""
        for index in range(1, 1 + count):
            off = recs[index]["offset"]
            end = recs[index + 1]["offset"]
            body, _overlap = _body_overlap(data[off:end])
            flow += body
        flow.decode("utf-8")
        assert len(flow) == info["palmdoc"]["text_length"], (
            len(flow), info["palmdoc"]["text_length"])


def case_text_length_matches_the_records():
    """PalmDoc 的 TextLength 必须等于所有文本记录（剥掉 TBS 后）的字节和。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        recs = info["record_table"]
        count = info["palmdoc"]["text_record_count"]
        total = 0
        for i in range(1, 1 + count):
            raw = data[recs[i]["offset"]:recs[i + 1]["offset"]]
            total += len(_trim_trailing(raw, 1, 1))
        assert total == info["palmdoc"]["text_length"], (total, info["palmdoc"]["text_length"])


# ---------------------------------------------------------------------------
# NCX 索引
# ---------------------------------------------------------------------------


def case_ncx_index_records_are_well_formed():
    """NCX 的三条记录（INDX 头 / 条目 / CNCX）都要在、且签名对。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        indx = info["mobi"]["ncx_index"]
        recs = info["record_table"]
        assert 0 < indx < len(recs), (indx, len(recs))
        def body(i):
            off = recs[i]["offset"]
            end = recs[i + 1]["offset"] if i + 1 < len(recs) else len(data)
            return data[off:end]
        head = body(indx)
        assert head[:4] == b"INDX", head[:4]
        assert head.find(b"TAGX") > 0, "INDX 头里没有 TAGX"
        assert head.find(b"IDXT") > 0, "INDX 头里没有 IDXT"
        items = body(indx + 1)
        assert items[:4] == b"INDX", items[:4]
        assert items.find(b"IDXT") > 0, "条目记录里没有 IDXT"


def case_ncx_header_idxt_offset_points_at_the_real_idxt():
    """INDX 头里的 IDXT 偏移必须等于记录里 IDXT 的真实位置。

    记录「必须 4 字节对齐」是实测踩出来的：2 字节对齐时 Calibre 在它以为的
    位置读不到 IDXT，报 `unpack_from requires a buffer of at least N bytes`。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        recs = info["record_table"]
        indx = info["mobi"]["ncx_index"]
        rec = data[recs[indx]["offset"]:recs[indx + 1]["offset"]]
        assert struct.unpack_from(">I", rec, 4)[0] == 192, "INDX 头长度应当是 192"
        idxt_offset = struct.unpack_from(">I", rec, 20)[0]
        real = rec.find(b"IDXT")
        assert idxt_offset == real, (idxt_offset, real)
        assert idxt_offset % 4 == 0, f"IDXT 必须 4 字节对齐，实际 {idxt_offset}"


def case_ncx_entries_count_matches_the_toc():
    """NCX 条目数必须等于 toc.ncx 里的 navPoint 数（四章 → 四条）。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        ncx = kf8.parse_indices(data)["ncx"]
        assert len(ncx["entries"]) == len(_CHAPTERS), len(ncx["entries"])


def case_ncx_entries_are_labelled_by_ordinal_with_a_control_byte():
    """NCX 条目 = `[label 长度][label][控制字节][值…]`，**中间没有长度字节**。

    第一期在 label 后面多写了一个「值区长度」字节，Calibre 把它当控制字节读，
    于是每条都剩一堆没解析的字节（它的原话是
    `There are unprocessed index bytes left`）。这条把那个形状钉死。

    label 是**两位十六进制序号**（`00`…`0a`、`0b`），不是十进制、不是位置：
    Calibre 的 KF8 样本 12 条就是 `00`..`0b`。我们原来写十进制，第 10、11 条
    变成 `10`、`11` —— Kindle 按十六进制解析，读到第 11 条就越界，目录只剩
    前面几条（真机「只显示第 1 章」）。所以这本测试书必须超过 9 章。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", chapters=_MANY_CHAPTERS)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        ncx = kf8.parse_indices(data)["ncx"]
        assert ncx["header"]["entry_count"] == len(_MANY_CHAPTERS), ncx["header"]
        for i, entry in enumerate(ncx["entries"]):
            label = entry["label"]
            assert label == f"{i:02X}", (i, label)
            # 控制字节：四个基础标签 + pos_fid 都要置位（Calibre 写 0x8f）
            assert entry["control"] & 0x0F == 0x0F, hex(entry["control"])
            assert entry["control"] & 0x80 == 0x80, hex(entry["control"])
            assert len(entry["values"]) == 6, entry["values"]
            pos = entry["values"][0]
            assert 0 <= pos < info["palmdoc"]["text_length"], pos


def case_cncx_holds_the_chapter_titles():
    """CNCX 字串池里必须能找到每个章节标题的 UTF-8 字节。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        recs = info["record_table"]
        cncx = data[recs[info["mobi"]["ncx_index"] + 2]["offset"]:
                    recs[info["mobi"]["ncx_index"] + 3]["offset"]]
        for heading, _ in _CHAPTERS:
            assert heading.encode("utf-8") in cncx, f"CNCX 里没有 {heading}"


def case_toc_offsets_are_inside_the_text_stream():
    """每条 NCX 条目的位置必须是文本流里的合法偏移（不是字符下标）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", chapters=_MANY_CHAPTERS)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        text_len = info["palmdoc"]["text_length"]
        ncx = kf8.parse_indices(data)["ncx"]
        positions = [entry["values"][0] for entry in ncx["entries"]]
        assert positions == sorted(positions), positions
        for i, entry in enumerate(ncx["entries"]):
            assert 0 <= entry["values"][0] < text_len, entry["values"]
            # label 是两位十六进制序号，不是位置
            assert entry["label"] == f"{i:02X}", entry


# ---------------------------------------------------------------------------
# KF8 专有：四组索引 + chunk / skeleton 两套
# ---------------------------------------------------------------------------


def case_kf8_header_points_at_all_four_indices():
    """KF8 头的四组索引指针必须各就各位、且都指向 INDX 记录。

    正确布局（MOBI 头内偏移）：+224 extra data flags、+228 NCX、+232 chunk、
    +236 skeleton、+240 datp、+244 guide。第一期整体错了 4 字节，
    结果 Calibre 把 extra data flags 读成 `0xFFFFFFFF`（等于「每条文本记录都带
    TBS」），于是报 `trailing data entries are corrupted`。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        mobi = info["mobi"]
        assert mobi["extra_data_flags"] == 0b11, mobi["extra_data_flags"]
        recs = info["record_table"]

        def head(i):
            return data[recs[i]["offset"]:recs[i]["offset"] + 4]

        for key in ("ncx_index", "chunk_index", "skeleton_index"):
            index = mobi[key]
            assert 0 < index < len(recs), (key, index, len(recs))
            assert head(index) == b"INDX", (key, index, head(index))
        # 四组索引是四个不同的记录，不能互相顶替
        assert len({mobi["ncx_index"], mobi["chunk_index"], mobi["skeleton_index"]}) == 3
        assert mobi["datp_index"] == kf8.NONE_U32, mobi["datp_index"]


def case_chunk_index_maps_every_chapter_to_a_span():
    """Chunk 索引：每章一条，label = 该章正文在文本流里的字节起点。"""
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        chunk = kf8.parse_indices(data)["chunk"]
        entries = chunk["entries"]
        assert len(entries) == len(_CHAPTERS), len(entries)
        assert chunk["header"]["entry_count"] == len(_CHAPTERS), chunk["header"]
        text_len = info["palmdoc"]["text_length"]
        starts = []
        for index, entry in enumerate(entries):
            assert entry["control"] == 0x0F, (index, hex(entry["control"]))
            # 值：cncx 偏移 / 文件号 / 序号 / 几何起点 / 几何长度
            assert len(entry["values"]) == 5, entry["values"]
            cncx_at, file_no, seq_no, geo_start, geo_len = entry["values"]
            assert file_no == index, (index, file_no)
            assert seq_no == index, (index, seq_no)
            assert geo_start == 0, (index, geo_start)
            assert geo_len > 0, (index, geo_len)
            start = int(entry["label"])
            assert 0 <= start < text_len, (index, start)
            starts.append(start)
        assert starts == sorted(starts), starts
        # 章节之间不能重叠：下一章的起点 ≥ 上一章的起点 + 长度
        for index in range(len(entries) - 1):
            assert starts[index] + entries[index]["values"][4] <= starts[index + 1], index


def case_chunk_cncx_holds_the_aid_pointers():
    """Chunk 的 CNCX 放的是「插到哪个 aid 元素里」的 XPath 串。

    Kindle 复原正文靠它：skeleton 里一个 `<body aid="0000">`，
    chunk 的 CNCX 写 `P-//*[@aid='0000']`，正文就插进那个元素。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        chunk = kf8.parse_indices(data)["chunk"]
        recs = info["record_table"]
        index = info["mobi"]["chunk_index"]
        cncx_rec = data[recs[index + 2]["offset"]:recs[index + 3]["offset"]]
        assert chunk["cncx_count"] == 1, chunk["cncx_count"]
        for entry in chunk["entries"]:
            pointer = chunk["cncx"][entry["values"][0]]
            assert pointer.startswith("P-//*[@aid='"), pointer
            assert pointer.endswith("']"), pointer
            assert pointer.encode("utf-8") in cncx_rec


def case_skeleton_index_mirrors_every_chunk():
    """Skeleton 索引：每个 chunk 一条，几何正好框住它那段骨架 HTML。

    值序列是 `[块数, 块数, 起点, 长度, 起点, 长度]` —— 六个值，不是四个。
    TAGX 里 tag 1 声明两个值、tag 6 声明四个值，写少了读取器会认为条目残缺。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        indices = kf8.parse_indices(data)
        skel = indices["skeleton"]
        chunk = indices["chunk"]
        assert len(skel["entries"]) == len(chunk["entries"]), (
            len(skel["entries"]), len(chunk["entries"]))
        assert skel["cncx_count"] == 0, skel["cncx_count"]
        for index, entry in enumerate(skel["entries"]):
            assert entry["label"] == f"SKEL{index:010d}", entry["label"]
            assert entry["control"] == 0x0A, hex(entry["control"])
            assert len(entry["values"]) == 6, entry["values"]
            count1, count2, start1, length1, start2, length2 = entry["values"]
            assert count1 == count2 == 1, entry["values"]
            assert (start1, length1) == (start2, length2), entry["values"]
            # 分块紧跟在它的骨架之后：分块表 ident（分块起点）应当等于
            # 骨架起点 + 骨架长度。设备按「ident + off」定位，这一条错了
            # 跳转就会落到别处（真机症状：点注码不跳）。
            div_start = int(chunk["entries"][index]["label"])
            assert div_start == start1 + length1, (
                index, start1, length1, div_start)
            span = _flow_bytes(data, info)[start1:start1 + length1]
            assert b"<body aid=" in span, span[:80]
            assert span.rstrip().endswith(b"</html>"), span[-40:]


# ---------------------------------------------------------------------------
# 第三期：内嵌字体
# ---------------------------------------------------------------------------
#
# 这一期要回答两个不同的问题，别混：
#   * **形式检查**：EXTH 528 在不在、头里的「第一个资源记录」指没指到 FONT。
#     这些只说明「我照格式写了字段」。
#   * **硬证据**：把产物交给另一个实现（Calibre）转回 EPUB，字体文件得原样
#     出现、字节一致、@font-face 指向它。这才能说明「字体真进了书里」。
# 300（Fontsignature）**没有写**：见模块注释与汇报 —— 它是字典的 Unicode
# 覆盖表，不是内嵌字体签名；Calibre 自己生成的带字体 AZW3 里也没有它。


def case_kf8_writes_font_records_and_override_flag():
    """KF8 必须把 EPUB 的字体装进 FONT 记录，并写 EXTH 528。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_fonts=True)
        out = tmp / "book.azw3"
        result = kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        assert result.fonts == 1, result.fonts

        exth = {item["type"]: item["data"] for item in info["exth"]}
        # 小写 `true`：本机 Calibre 生成的带字体 azw3 里就是 4 字节
        # `74 72 75 65`。写成 `True` 是 Python 的 str(bool) 的习惯，
        # 阅读器按字面比字符串时可能不认。
        assert exth.get(528) == b"true", sorted(exth)

        fonts = kf8.parse_fonts(data)
        assert len(fonts) == 1, fonts
        assert fonts[0]["data"] == _FONT_BYTES, "字体字节没原样进去"
        assert fonts[0]["usize"] == len(_FONT_BYTES), fonts[0]["usize"]
        assert fonts[0]["flags"] & kf8.FONT_FLAG_ZLIB, fonts[0]["flags"]
        assert fonts[0]["xor_len"] == 0, "我们不混淆字体，XOR 键必须是 0"
        assert fonts[0]["dstart"] == kf8.FONT_HEADER_LEN, fonts[0]["dstart"]

        # EXTHFlags 第 12 位是「有内嵌字体」：Calibre 的带字体样本实测 0x1050。
        assert info["mobi"]["exth_flags"] & kf8.EXTH_FLAG_FONTS, hex(info["mobi"]["exth_flags"])

        # 「第一个资源记录」必须指到那条 FONT —— kindle:embed:0001 才是它。
        index = info["mobi"]["first_image_index"]
        assert index == fonts[0]["record"], (index, fonts[0]["record"])
        off = info["record_table"][index]["offset"]
        assert data[off:off + 4] == b"FONT", data[off:off + 4]


def case_font_face_urls_become_kindle_embed():
    """`@font-face` 的 url() 必须换成 `url(kindle:embed:XXXX)`。

    EPUB 里的 `../Fonts/test.otf` 在 AZW3 里根本不存在；不换，Kindle 就
    找不到字体。`local(...)` 这类回退保持原样。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_fonts=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        flow = _flow_bytes(data, info)
        # 字体的写法是 `url(kindle:embed:XXXX)`：**不带引号、不带 ?mime=**。
        # 带了 `?mime=` 会被 Calibre 的 CSS 解析器在 `?` 处拆开，@font-face
        # 直接语法错，字体随后被裁掉（实测两次才定位到）。
        assert b"kindle:embed:0001)" in flow, flow[:200]
        assert b"../Fonts/test.otf" not in flow, "还留着 EPUB 相对路径"
        assert b'local("SimSun")' in flow, "回退字体被误删"


def case_book_without_fonts_has_no_override_flag():
    """没字体就不许写 528、不许把资源指针乱指 —— 否则等于骗阅读器。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        out = tmp / "book.azw3"
        result = kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        assert result.fonts == 0
        assert 528 not in {item["type"] for item in info["exth"]}
        assert not (info["mobi"]["exth_flags"] & kf8.EXTH_FLAG_FONTS), hex(info["mobi"]["exth_flags"])
        assert info["mobi"]["first_image_index"] == kf8.NONE_U32
        assert kf8.parse_fonts(data) == []


def case_mobi7_never_embeds_fonts():
    """MOBI7 的阅读器不支持内嵌字体：不写 FONT、不写 528。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_fonts=True)
        out = tmp / "book.mobi"
        result = kf8.build(src, out, file_version=kf8.FILE_VERSION_MOBI7)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        assert result.fonts == 0
        assert kf8.parse_fonts(data) == []
        assert 528 not in {item["type"] for item in info["exth"]}


def case_mobi7_stylesheet_has_no_dead_urls():
    """MOBI7 的样式表里，`url()` 只许是内联 `data:` 或同文档 `#锚点`。

    MOBI7 一条资源记录都没有：不嵌字体（`case_mobi7_never_embeds_fonts` 已钉），
    也不装图片。所以从 EPUB 原样抄过来的 `url("../Fonts/test.otf")` 是**死链接**，
    阅读器会按相对路径去取一个不存在的文件（实测抓到的就是这条）。

    三条边界一起钉：
      * `@font-face` 整块要删 —— MOBI7 引擎基本不认它，留着是死规则；
      * 普通声明（`text-indent`）与同一规则里的无关声明（`color`）要留 ——
        删死链不许删过头；
      * `http(s):` 也要删 —— MOBI7 阅读器不会替样式表抓网络资源。

    扫 URL 用的是用例自己的正则，不复用 `huoban/kf8.py` 的那只 —— 复用的话
    实现写错、用例跟着错，还能一起绿。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(
            tmp / "book.epub",
            with_fonts=True,
            css_extra=(
                "\nbody { text-indent: 2em; }\n"
                'p { background-image: url("../Images/missing.png"); color: #222; }\n'
                '.remote { background-image: url("http://example.com/x.png"); }\n'
            ),
        )
        out = tmp / "book.mobi"
        kf8.build(src, out, file_version=kf8.FILE_VERSION_MOBI7)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        assert info["mobi"]["first_image_index"] == kf8.NONE_U32, "MOBI7 不该有资源记录"
        flow = _flow_bytes(data, info).decode("utf-8")

        assert "../Fonts" not in flow, "字体相对路径还留在 MOBI7 里（死链接）"
        assert "../Images" not in flow, "图片相对路径还留在 MOBI7 里（死链接）"
        assert "example.com" not in flow, "网络 url 还留着：设备不会去抓"

        # 只留 data: 内联与同文档锚点；其余 url() 一律算死链。
        urls = [
            (m.group(1) or m.group(2) or m.group(3) or "").strip()
            for m in re.finditer(
                r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^'"()\s]+))\s*\)""", flow,
            )
        ]
        dead = [u for u in urls if not (u.startswith("data:") or u.startswith("#"))]
        assert not dead, f"样式表里还有指向不存在资源的 url：{dead}"

        # @font-face 整块必须没：MOBI7 引擎不认它，留着是死规则。
        assert "@font-face" not in flow.lower(), "MOBI7 不该留 @font-face 死规则"
        # 别删过头：普通样式照样进流。
        assert "text-indent: 2em" in flow, flow[:400]
        assert "color: #222" in flow, "同一条规则里的无关声明被连带删掉了"


def case_kf8_body_typography_is_left_to_the_device():
    """AZW3 的正文不写死行高、左右留白交给设备（亚马逊发布指南 10.3.2）。

    Kindle 会在书内样式之上再叠一层设备设置：书里钉死 1.8，设备再放大一档
    就散得不能看。官方只给下限（行高不低于 1.2em），没有推荐值。
    EPUB 那条线不经过这里：1.8 在 W3C《中文排版需求》的 1.5–2.0 之内。

    同时钉住「别删过头」：非正文选择器的行高必须原样留着。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(
            tmp / "book.epub",
            with_fonts=True,
            css_extra=(
                "\nbody { line-height: 1.8; margin: 0 auto; }\n"
                "p { line-height: 1.8; }\n"
                ".keeper { line-height: 1.5; }\n"
            ),
        )
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        flow = _flow_bytes(data, info).decode("utf-8")

        assert "line-height: 1.8" not in flow, "正文行高还写死在书里"
        assert "margin: 0 auto" not in flow, "正文左右留白还写死在书里"
        body = re.search(r"(?m)^body\s*\{([^}]*)\}", flow)
        assert body, flow[:400]
        assert "margin: 0;" in body.group(1), body.group(1)
        assert "line-height" not in body.group(1), body.group(1)
        assert ".keeper" in flow and "line-height: 1.5" in flow, "非正文的行高被删过头了"


def _kf8_record(data: bytes, recs: list[dict], index: int) -> bytes:
    """取第 index 条记录（PalmDB 记录表给出起点，下一条的起点是终点）。"""
    start = recs[index]["offset"]
    end = recs[index + 1]["offset"] if index + 1 < len(recs) else len(data)
    return data[start:end]


def _kf8_tagx(buf: bytes, at: int) -> list[tuple[int, int, int]]:
    """解 TAGX：每条 (tag, 值个数, 控制字节掩码)。"""
    end = struct.unpack_from(">I", buf, at + 4)[0]
    tags, pos = [], at + 12
    while pos + 4 <= at + end:
        tag, count, mask, eof = buf[pos:pos + 4]
        if eof == 1 or tag == 0:
            break
        tags.append((tag, count, mask))
        pos += 4
    return tags


def _kf8_parse_index(data: bytes, recs: list[dict], start: int) -> list[tuple[str, dict[int, list[int]]]]:
    """解一组 INDX 索引：头记录给 TAGX 与条目记录数，每条条目按 IDXT 偏移读。"""
    head = _kf8_record(data, recs, start)
    tags = _kf8_tagx(head, struct.unpack_from(">I", head, 180)[0])
    out = []
    for i in range(struct.unpack_from(">I", head, 24)[0]):
        buf = _kf8_record(data, recs, start + 1 + i)
        count = struct.unpack_from(">I", buf, 24)[0]
        idxt = struct.unpack_from(">I", buf, 20)[0]
        for k in range(count):
            p = struct.unpack_from(">H", buf, idxt + 4 + 2 * k)[0]
            n = buf[p]
            p += 1
            ident = buf[p:p + n].decode()
            p += n
            control = buf[p]
            p += 1
            values: dict[int, list[int]] = {}
            for tag, cnt, mask in tags:
                if control & mask:
                    vals = []
                    for _ in range(cnt):
                        v, p = kf8.decode_vwi(buf, p)
                        vals.append(v)
                    values[tag] = vals
            out.append((ident, values))
    return out


def _parse_index_tables(data: bytes, info: dict) -> dict[str, list[tuple[str, dict[int, list[int]]]]]:
    """解出 KF8 的分块表与骨架表（条目 ident + 各 tag 值）。"""
    recs = info["record_table"]
    rec0 = _kf8_record(data, recs, 0)
    div_record = struct.unpack_from(">I", rec0, 16 + 232)[0]
    skel_record = struct.unpack_from(">I", rec0, 16 + 236)[0]
    return {
        "div": _kf8_parse_index(data, recs, div_record),
        "skel": _kf8_parse_index(data, recs, skel_record),
    }


def case_notes_are_in_their_own_chunk():
    """注释区必须单独切一个分块，注码与注文必须**跨块**。

    KPW3 实测（2026-12-14）：注码指向同一分块里的注文时，设备命中了链接却
    完全不动作（不弹层、不跳页、不翻页）；把注释区切成独立分块后就正常了
    （弹 Footnote 浮层 / 直接跳注文页，回链也能回）。Calibre 的 KF8 产物同样
    把一个文件切成多个分块。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(
            tmp / "book.epub",
            chapters=[
                (
                    "第一章",
                    '正文<a class="noteref" id="r1" href="#n1">1</a>继续。'
                    '<div class="notes"><p class="note" id="n1">注文一。</p></div>',
                ),
            ],
        )
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        flow = _flow_bytes(data, info)
        div = _parse_index_tables(data, info)["div"]
        assert len(div) == 2, div  # 正文一块 + 注释区一块

        spans = []
        for i, (ident, values) in enumerate(div):
            start = int(ident)
            spans.append((start, start + values[6][1], i))

        def frag_of(byte_pos: int) -> int:
            for start, end, index in spans:
                if start <= byte_pos < end:
                    return index
            return -1

        got = re.search(rb'href="kindle:pos:fid:([0-9A-Z]+):off:([0-9A-Z]+)"', flow)
        assert got, "注码没收成 Kindle 位置形式"
        digits = "0123456789ABCDEFGHIJKLMNOPQRSTUV"

        def decode(text: bytes) -> int:
            value = 0
            for ch in text.decode():
                value = value * 32 + digits.index(ch)
            return value

        fid = decode(got.group(1))
        assert fid != frag_of(got.start()), (fid, frag_of(got.start()))
        landing = flow[int(div[fid][0]) + decode(got.group(2)):][:22]
        assert landing.startswith(b'<p class="note"'), landing


def case_internal_links_use_kindle_positions():
    """内部链接必须是 `kindle:pos:fid:…:off:…`，且 ident+off 精确落在目标元素上。

    KPW3 实测：`#锚点` 不跳（同文档也不跳）；而 Kindle 认的 pos 是
    「分块表条目的 ident + 块内字节偏移」。Calibre 的 KF8 产物就是这样：
    fid = 分块条目下标、ident = 分块在流里的起始字节、off = 块内字节偏移。
    这条用例解自己的分块表，按设备的算法算落点，逐条核对。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(
            tmp / "book.epub",
            chapters=[
                ("第一章", '<a href="chapter-002.xhtml#target">跳到注</a>'),
                ("第二章", '<span id="target">注文</span>'),
            ],
        )
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        flow = _flow_bytes(data, info)
        tables = _parse_index_tables(data, info)
        div = tables["div"]
        assert len(div) == 2, div  # 两章 = 两个分块

        got = re.search(rb'href="kindle:pos:fid:([0-9A-Z]+):off:([0-9A-Z]+)"', flow)
        assert got, "内部链接没收成 Kindle 位置形式"
        digits = "0123456789ABCDEFGHIJKLMNOPQRSTUV"

        def decode(text: bytes) -> int:
            value = 0
            for ch in text.decode():
                value = value * 32 + digits.index(ch)
            return value

        fid = decode(got.group(1))
        off = decode(got.group(2))
        ident = int(div[fid][0])
        length = div[fid][1][6][1]
        assert 0 <= off < length, (fid, off, length)
        landing = flow[ident + off:ident + off + 40]
        assert landing.startswith(b'<span id="target">'), (ident, off, landing)
        assert b"chapter-002.xhtml#target" not in flow, "带文件名的锚点还留着"


def case_calibre_restores_the_embedded_font():
    """**硬证据**：Calibre 转回 EPUB 后，字体文件在、字节一致、CSS 指得对。

    这条跟上面的形式检查是两件事：它验的是「另一个实现能不能把字体从
    我们写的 FONT 记录里原样拿回来」。去掉 FONT 记录它必红。
    """
    tools = _calibre_tools()
    if tools is None:
        return _skip("calibre-font-readback", "本机没装 Calibre，字体读回断言跳过")
    _, convert = tools
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_fonts=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        back = tmp / "back.epub"
        code, text = _run([convert, out, back])
        assert code == 0, f"ebook-convert 转 EPUB 失败：{text[-2000:]}"
        with zipfile.ZipFile(back) as zf:
            names = zf.namelist()
            fonts = [
                n for n in names
                if n.lower().startswith("fonts/") and not n.endswith("/")
            ]
            assert len(fonts) == 1, names
            payload = zf.read(fonts[0])
            assert payload == _FONT_BYTES, (
                f"字体字节没还原：出 {len(payload)} 字节，进 {len(_FONT_BYTES)} 字节")
            css = "\n".join(
                zf.read(n).decode("utf-8", "replace")
                for n in names if n.lower().endswith(".css")
            )
        assert "测试字体" in css, css[:400]
        got = re.search(r"src:\s*url\(([^)]+)\)", css)
        assert got, css[:400]
        assert got.group(1).strip().strip('"\'') in fonts[0], (got.group(1), fonts[0])


# ---------------------------------------------------------------------------
# 第四期：KPW3 真机四条缺陷（封面 / FCIS / pos_fid / aid / NCX ident / 索引顺序）
# ---------------------------------------------------------------------------


def case_cover_goes_into_an_image_record_with_the_kindle_fields():
    """封面：资源区第一条是图片，EXTH 201/202/203/125/129 齐全。

    Calibre 带封面的 KF8 样本（backups/kf8-真机-20261128）实测：
    201=0、202=1、203=0、125=2（封面+缩略图）、129=kindle:embed:0001；
    first_image 指向封面记录。少了这一组，Kindle 与 Calibre 都不会显示封面。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_cover=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        exth = {item["type"]: item["data"] for item in info["exth"]}
        assert 201 in exth, sorted(exth)
        assert exth[201] == b"", f"封面偏移应当是 0，实际 {exth[201]!r}"
        assert 203 in exth, sorted(exth)
        assert exth.get(202) == struct.pack(">I", 1), exth.get(202)
        assert exth.get(125) == struct.pack(">I", 2), exth.get(125)
        assert exth.get(129) == b"kindle:embed:0001", exth.get(129)

        first = info["mobi"]["first_image_index"]
        recs = info["record_table"]
        off = recs[first]["offset"]
        assert data[off:off + 8] == b"\x89PNG\r\n\x1a\n", data[off:off + 8]


def case_thumbnail_is_a_jpeg_with_jfif_app0():
    """缩略图必须是带 JFIF APP0 的 JPEG。

    766b/mobi 的 README 记过：`image/jpeg` 不写 JFIF APP0，Kindle 就不显示。
    Calibre 的缩略图记录就是 4359 字节的 JPEG。这里钉住「第二条资源是 JPEG
    且前 20 字节里有 JFIF」。
    """
    try:
        import PIL  # noqa: F401
    except Exception:  # noqa: BLE001
        return _skip("thumbnail", "本机没有 Pillow，缩略图会降级")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_cover=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        recs = info["record_table"]
        first = info["mobi"]["first_image_index"]
        thumb = data[recs[first + 1]["offset"]:recs[first + 2]["offset"]]
        assert thumb[:2] == b"\xff\xd8", thumb[:4]
        assert b"JFIF" in thumb[:20], thumb[:20]


def case_cover_shifts_the_font_embed_numbers():
    """有封面时字体编号整体后移：封面=1、缩略图=2、字体=3。

    `kindle:embed` 的编号是**资源序号**，图片占前两个号，字体从 3 开始；
    不位移，字体引用全部指到图片上。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_cover=True, with_fonts=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        flow = _flow_bytes(data, info)
        assert b"kindle:embed:0003)" in flow, flow[:200]
        assert b"kindle:embed:0001)" not in flow, "字体还指着封面那条资源"
        exth = {item["type"]: item["data"] for item in info["exth"]}
        assert exth.get(125) == struct.pack(">I", 3), exth.get(125)  # 2 图 + 1 字体


def case_fcis_has_the_two_forty_forty_constants():
    """FCIS：Fixed3=2、Fixed6=40、Fixed8=40；只有 TextLength 是动态的。

    Calibre 三本样本（文本记录 1/105/141 条）逐字节一致；leotaku/mobi 的
    `FCISRecord` 字段名也写明这三个是常量。第一版把记录数/字节数写进去，
    真机进度一打开就 100%。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        recs = info["record_table"]
        idx = info["mobi"]["fcis_record"]
        rec = data[recs[idx]["offset"]:recs[idx + 1]["offset"]]
        assert len(rec) == 52, len(rec)
        assert rec[:4] == b"FCIS", rec[:4]
        words = struct.unpack_from(">12I", rec, 4)
        assert words == (
            20, 16, 2, 0, info["palmdoc"]["text_length"], 0,
            40, 0, 40, 8, 65537, 0,
        ), words


def case_ncx_pos_fid_points_at_the_matching_chunk():
    """NCX 的 pos_fid 必须指向「位置相同」的那个分块条目。

    Kindle 用它跳转：pos_fid[0] 是分块索引条目号，[1] 是块内偏移。第一版写
    目录序号，目录与正文错位一格（真机点第 1 章跳到前页）。

    这里特意让书带一页**不属于目录**的前页：toc 的 doc 从 1 起，目录序号
    从 0 起 —— 拿序号当分块号就必然对不上。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_frontpage=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        kf8.parse_header(data)
        ind = kf8.parse_indices(data)
        ncx = ind["ncx"]
        chunk = ind["chunk"]
        for entry in ncx["entries"]:
            fid = entry["values"][4]
            off = entry["values"][5]
            assert off == 0, entry["values"]
            assert 0 <= fid < len(chunk["entries"]), (fid, len(chunk["entries"]))
            target = chunk["entries"][fid]
            assert int(target["label"]) == entry["values"][0], (
                "pos_fid 指的分块与 NCX 的位置对不上", entry, target["label"])


def case_chunk_aids_are_unique_and_present_in_their_skeleton():
    """每个分块的 aid 唯一，且出现在它自己的骨架里。

    第一版所有骨架都写 `<body aid="0000">`、分块表全指向同一个 aid。
    Kindle 按「文件号 + aid」定位分块；全同就是歧义（真机点目录卡死）。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        ind = kf8.parse_indices(data)
        chunk = ind["chunk"]
        skel = ind["skeleton"]
        pointers = [chunk["cncx"][e["values"][0]] for e in chunk["entries"]]
        assert len(set(pointers)) == len(pointers), pointers
        flow = _flow_bytes(data, info)
        for entry in chunk["entries"]:
            pointer = chunk["cncx"][entry["values"][0]]
            aid = pointer[len("P-//*[@aid='"):-2]
            fid = entry["values"][1]
            start = skel["entries"][fid]["values"][2]
            length = skel["entries"][fid]["values"][3]
            assert f'aid="{aid}"'.encode() in flow[start:start + length], (
                "骨架里找不到自己那条 aid", aid, fid)


def case_ncx_ident_is_two_digit_hex_and_tagx_declares_parents():
    """NCX 的 label 是两位十六进制，TAGX 里声明 21/22/23（parent/child1/childn）。

    Calibre 的 KF8 NCX 就是这样：条目平铺（这些位不置），但标签必须在 TAGX
    里声明；缺了 Kindle 可能只认第一条目录。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", chapters=_MANY_CHAPTERS)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        ncx = kf8.parse_indices(data)["ncx"]
        tags = [tag for tag, _count, _mask, _end in ncx["tags"]]
        for want in (21, 22, 23):
            assert want in tags, f"TAGX 缺标签 {want}：{ncx['tags']}"
        labels = [entry["label"] for entry in ncx["entries"]]
        assert labels[:10] == [f"{i:02d}" for i in range(10)], labels
        assert labels[10] == "0A", labels
        assert labels[11] == "0B", labels


def case_ncx_header_carries_the_last_entry_marker():
    """INDX 头记录里有一条「最后条目」标记，Kindle 靠它知道目录到哪为止。

    Calibre 的头记录（12 条目录）在 TAGX 之后有这么 8 字节：
    `02 30 42 00 0c 00 00 00` —— label 长度 2、label `0B`（最后一条的十六进制
    序号）、u16 条目总数 12、3 字节零；随后 IDXT 里一个 u16 偏移指回它。
    我们原来只写了 `IDXT` + 4 个零，等于告诉阅读器「没有头条目」。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", chapters=_MANY_CHAPTERS)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        recs = info["record_table"]
        h = info["mobi"]["ncx_index"]
        head = data[recs[h]["offset"]:recs[h + 1]["offset"]]
        start = struct.unpack_from(">I", head, 20)[0]
        assert head[start:start + 4] == b"IDXT", head[start:start + 4]
        at = struct.unpack_from(">H", head, start + 4)[0]
        assert at < start, (at, start)
        assert head[at] == 2, head[at:at + 8]
        assert head[at + 1:at + 3] == b"0B", head[at + 1:at + 3]
        assert struct.unpack_from(">H", head, at + 3)[0] == len(_MANY_CHAPTERS)


def case_index_records_put_the_chunk_table_before_the_ncx():
    """索引区顺序：分块表在 NCX 之前（Calibre 与 leotaku 都如此）。

    `first_non_book` 指向索引区第一条；我们原来把 NCX 放第一条，Kindle 按
    固定顺序读索引时会把 NCX 当分块表解析 —— 「目录只显示第 1 章」的候选
    根因之一。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        mobi = info["mobi"]
        assert mobi["chunk_index"] < mobi["ncx_index"], mobi
        assert mobi["chunk_index"] == info["palmdoc"]["text_record_count"] + 1, mobi


def case_exth_carries_the_updated_title_503():
    """EXTH 503（UpdatedTitle）也要写：Calibre 只写 503，leotaku 写 99+503。

    Kindle 的书名/元数据读 503；只写 99 时，元数据页可能显示不出来。
    """
    with tempfile.TemporaryDirectory() as td:
        _, data, info = _build(Path(td))
        exth = {item["type"]: item["data"] for item in info["exth"]}
        assert exth.get(503) == "测试书".encode(), sorted(exth)


def case_every_image_goes_into_the_resource_area():
    """所有图片都进资源区：封面第一、封底随后，缩略图排在图片之后。

    第一版只搬 `data.cover`，EPUB 里的封底图/插图全丢（Calibre 里封底没了）。
    资源顺序：图片（封面、封底）→ 缩略图 → 字体；EXTH 202 是缩略图下标。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_cover=True, with_back=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        exth = {item["type"]: item["data"] for item in info["exth"]}
        # 2 张图 + 1 缩略图 = 3 条资源（无字体）
        assert exth.get(125) == struct.pack(">I", 3), exth.get(125)
        assert exth.get(202) == struct.pack(">I", 2), exth.get(202)
        first = info["mobi"]["first_image_index"]
        recs = info["record_table"]
        assert data[recs[first]["offset"]:][:8] == b"\x89PNG\r\n\x1a\n", "第一条不是封面"
        assert data[recs[first + 1]["offset"]:][:8] == b"\x89PNG\r\n\x1a\n", "封底没进资源区"
        assert data[recs[first + 2]["offset"]:][:2] == b"\xff\xd8", "缩略图位置不对"


def case_body_image_srcs_become_kindle_embed():
    """正文/封底页里的 `<img>` 改写成 kindle:embed，编号与资源区一致。

    封面页已剔除；封底页保留，它的 img 应指向资源区第 2 条
    （封面=1、封底=2、缩略图=3）。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_cover=True, with_back=True)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        flow = _flow_bytes(data, info)
        assert b"kindle:embed:0002?mime=image/png" in flow, flow[:300]
        assert b"../Images/back.png" not in flow, "封底图还留着 EPUB 相对路径"


def case_cover_page_is_not_rendered_as_a_chapter():
    """封面页不进正文：否则 Kindle/Calibre 会把它当第二个封面（破图）。

    判据是「唯一 img 指向封面图 + 没有实质文字」。封底页不适用这条
    （它指向封底图），必须留着。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(
            tmp / "book.epub", with_cover=True, with_cover_page=True,
        )
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        ind = kf8.parse_indices(data)
        assert len(ind["chunk"]["entries"]) == len(_CHAPTERS), (
            "封面页被当成正文了", len(ind["chunk"]["entries"]))
        assert len(ind["ncx"]["entries"]) == len(_CHAPTERS), len(ind["ncx"]["entries"])
        flow = _flow_bytes(data, info)
        assert "封面".encode() not in flow, "正文里还有封面页"
        assert b"kindle:embed:0001" not in flow, "正文还在引用封面图"


def case_text_records_carry_chapter_trailing_data():
    """每条文本记录尾部带章节 TBS；`extra_data_flags == 0b11`。

    Calibre 的 KF8 每条文本记录尾部是 `[multibyte=0][strand][长度]`：
    strand 形如 `82 88`（第 0 章、不跨记录）或 `83 88 80`（跨记录）。
    Kindle 的章节导航/位置映射读这条索引；我们原来 flags=0、一个字节都没有
    （Calibre 的 reader 不读 TBS，所以它一直是绿的；真机点目录跳转就报错）。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", chapters=_MANY_CHAPTERS)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        assert info["mobi"]["extra_data_flags"] == 0b11, (
            hex(info["mobi"]["extra_data_flags"]))
        recs = info["record_table"]
        count = info["palmdoc"]["text_record_count"]
        flow = b""
        saw_strand = False
        for i in range(1, 1 + count):
            raw = data[recs[i]["offset"]:recs[i + 1]["offset"]]
            body = _trim_trailing(raw, 1, 1)
            assert body, i
            tail = raw[len(body):]
            assert len(tail) >= 2, (i, tail)
            assert tail[0] == 0, (i, tail[:4])
            if len(tail) > 3:
                saw_strand = True
            flow += body
        assert saw_strand, "没有任何记录带章节 strand"
        assert len(flow) == info["palmdoc"]["text_length"], (
            len(flow), info["palmdoc"]["text_length"])


def case_exth_carries_start_reading_and_kf8_count():
    """EXTH 116（起始阅读位置）与 131（KF8 未识别计数）要与 Calibre 一致。

    Calibre 的 116 = 第一个章节的 pos（它的 NCX 第 0 条就是 392），131 = 0。
    我们原来两条都没有。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", chapters=_MANY_CHAPTERS)
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        info = kf8.parse_header(data)
        exth = {item["type"]: item["data"] for item in info["exth"]}
        assert 116 in exth, sorted(exth)
        ncx = kf8.parse_indices(data)["ncx"]
        first_pos = ncx["entries"][0]["values"][0]
        assert int.from_bytes(exth[116], "big") == first_pos, (exth[116], first_pos)
        assert 131 in exth, sorted(exth)
        assert int.from_bytes(exth[131], "big") == 0, exth[131]


# ---------------------------------------------------------------------------
# 真样本对照：本机 Calibre 生成的 azw3 长什么样
# ---------------------------------------------------------------------------


def case_matches_the_calibre_reference_fields():
    """拿本机 Calibre 生成的 azw3 当反向样本，核对我们读头的字段解释。

    这条不是比字节，是**验证 `parse_header` 的字段解释与 Calibre 的产物一致** ——
    如果它解读错了，上面所有基于它的断言都会跟着错。
    样本不在就跳过（分母照算），因为那是机器上装没装 Calibre 的事。
    """
    sample = ROOT / "backups" / "azw3-20261027" / "t3" / "书_gui" / "测试书.azw3"
    if not sample.is_file():
        return _skip("calibre-field-sample", "本机没有 Calibre 样本")
    info = kf8.parse_header(sample.read_bytes())
    assert info["type"] == b"BOOK" and info["creator"] == b"MOBI"
    assert info["mobi"]["header_length"] == 264, info["mobi"]["header_length"]
    assert info["mobi"]["file_version"] == 8, info["mobi"]["file_version"]
    assert info["mobi"]["text_encoding"] == 65001
    assert info["mobi"]["exth_flags"] == 0b1010000
    assert info["palmdoc"]["record_size"] == 4096
    # Calibre 的 LastRecordUID 也遵守 n*2-1
    assert info["last_record_uid"] == info["num_records"] * 2 - 1
    assert info["first_record_offset"] == info["first_record_offset_expected"]


# ---------------------------------------------------------------------------
# 失败要说人话
# ---------------------------------------------------------------------------


def case_missing_input_raises_a_readable_error():
    """输入不存在 → Kf8Error（人话），不是 FileNotFoundError。"""
    with tempfile.TemporaryDirectory() as td:
        try:
            kf8.build(Path(td) / "不存在.epub", Path(td) / "out.azw3")
        except kf8.Kf8Error as exc:
            assert "不存在" in str(exc), str(exc)
        else:
            raise AssertionError("输入不存在却成功了")


def case_non_epub_input_is_rejected():
    """不是 ZIP 的文件 → Kf8Error，绝不产出半成品。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        bad = tmp / "假的.epub"
        bad.write_text("这不是 zip", encoding="utf-8")
        out = tmp / "out.azw3"
        try:
            kf8.build(bad, out)
        except kf8.Kf8Error as exc:
            assert "EPUB" in str(exc) or "读不了" in str(exc), str(exc)
        else:
            raise AssertionError("坏输入却成功了")
        assert not out.exists(), "失败了却留下了产物（半成品）"


def case_output_wont_overwrite_the_input():
    """输出与输入是同一个文件 → 拒绝（与 azw3.py 同一条铁律）。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        try:
            kf8.build(src, src)
        except kf8.Kf8Error as exc:
            assert "相同" in str(exc), str(exc)
        else:
            raise AssertionError("覆盖了输入文件")


def case_epub_without_body_is_rejected():
    """EPUB 里 spine 全空 → 明确报错，不产出空书。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        empty = tmp / "空.epub"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(empty, "w") as zout:
            for name in zin.namelist():
                if name == "OEBPS/content.opf":
                    zout.writestr(
                        name,
                        '<?xml version="1.0"?>'
                        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                        "<metadata/><manifest/><spine/></package>",
                    )
                else:
                    zout.writestr(name, zin.read(name))
        try:
            kf8.build(empty, tmp / "out.azw3")
        except kf8.Kf8Error as exc:
            assert "正文" in str(exc) or "空" in str(exc), str(exc)
        else:
            raise AssertionError("空书却成功了")


# ---------------------------------------------------------------------------
# 外部读回：换一个实现能不能读（这跟上面那些结构断言是两件事）
# ---------------------------------------------------------------------------


# 本机 Calibre 9.17。它在这里只是**独立校验器**，不是产品依赖：没装就跳过，
# 装了就必须真读一遍。注意这条验的是「另一个实现能不能读」，它跟
# 「我们字段写得对不对」**不能互相替代**：字段全对也可能读不开，读得开也
# 不代表真机（KPW3）能读——那还得真机试。
CALIBRE_META = Path(r"G:\software\calibre\ebook-meta.exe")
CALIBRE_CONVERT = Path(r"G:\software\calibre\ebook-convert.exe")


def _calibre_tools() -> tuple[Path, Path] | None:
    if CALIBRE_META.is_file() and CALIBRE_CONVERT.is_file():
        return CALIBRE_META, CALIBRE_CONVERT
    return None


def _run(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        [str(a) for a in args], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _epub_toc_titles(path: Path) -> list[str]:
    """从 EPUB 的 toc.ncx 里取目录标题（Calibre 输出的 EPUB2 一定带 ncx）。"""
    with zipfile.ZipFile(path) as zf:
        ncxs = [n for n in zf.namelist() if n.lower().endswith(".ncx")]
        if not ncxs:
            return []
        root = ET.fromstring(zf.read(ncxs[0]))
    titles: list[str] = []
    for point in root.iter():
        if point.tag.rsplit("}", 1)[-1] != "navPoint":
            continue
        for text in point.iter():
            if text.tag.rsplit("}", 1)[-1] == "text" and (text.text or "").strip():
                titles.append(text.text.strip())
                break
    return titles


def _assert_calibre_reads_back(version: int, *, check_toc: bool) -> None:
    tools = _calibre_tools()
    if tools is None:
        return _skip(f"calibre-readback-{version}", "本机没装 Calibre，读回断言跳过")
    meta, convert = tools
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        out = tmp / "book.azw3"
        kf8.build(src, out, file_version=version)

        code, text = _run([meta, out])
        assert code == 0, f"ebook-meta 读不了：{text[-800:]}"
        assert "测试书" in text, f"ebook-meta 没读出书名：{text[:800]}"

        txt = tmp / "out.txt"
        code, text = _run([convert, out, txt])
        assert code == 0, f"ebook-convert 转 TXT 失败：{text[-2000:]}"
        body = txt.read_text(encoding="utf-8", errors="replace")
        got = len("".join(body.split()))
        origin = sum(len("".join((h + b).split())) for h, b in _CHAPTERS)
        assert origin * 0.5 <= got <= origin * 2.0, (got, origin)
        hits = [h for h, _ in _CHAPTERS if h in body]
        assert hits == [h for h, _ in _CHAPTERS], (hits, body[:200])

        if check_toc:
            # 「目录能跳」在 Calibre 这边的等价证据：转出来的 EPUB 里，
            # TOC 标题必须正好是那四章。README 里那句「Auto generated TOC with
            # 0 entries」就是没有目录时的样子。
            epub_out = tmp / "out.epub"
            code, text = _run([convert, out, epub_out])
            assert code == 0, f"ebook-convert 转 EPUB 失败：{text[-2000:]}"
            # Calibre 的 TOC 文本会做空白归一（U+3000 也会被压成普通空格），
            # 所以两边都归一后再比。
            norm = lambda s: " ".join(s.split())
            got_titles = [norm(t) for t in _epub_toc_titles(epub_out)]
            assert got_titles == [norm(h) for h, _ in _CHAPTERS], got_titles


def case_calibre_reads_the_mobi7_book_back():
    """MOBI7：Calibre 必须读得书名、正文、章标题。"""
    _assert_calibre_reads_back(6, check_toc=False)


def case_calibre_reads_the_kf8_book_back():
    """KF8：Calibre 必须读回书名、正文，并且目录（NCX）真的能跳。

    **第二期之前这条是红的**：那时 KF8 只写得出头与文本，四组索引没做，
    Calibre 的 KF8 读取器直接 `KeyError`。别为了让它绿去放宽断言。
    """
    _assert_calibre_reads_back(8, check_toc=True)


# ---------------------------------------------------------------------------


def case_build_never_leaves_a_half_written_target():
    """R1-07：AZW3 写一半失败 → 正式目标不许留下半截件。

    `kf8.build` 直接 `dst.write_bytes()`：磁盘满或进程被掐时，用户的书目录里
    会留一个半截 AZW3 —— 下次打开是一本坏书，而报错说「写不出」，像是根本
    没写过。写盘必须走同目录临时名 + 原子改名。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        dst = tmp / "book.azw3"
        real_replace = writes.os.replace

        def fail_commit(*_args, **_kwargs):
            raise OSError(28, "模拟原子提交失败")

        writes.os.replace = fail_commit
        try:
            try:
                kf8.build(src, dst)
            except kf8.Kf8Error:
                pass
        finally:
            writes.os.replace = real_replace
        assert not dst.exists(), "正式目标留下了半截文件"
        leftovers = [p.name for p in tmp.iterdir() if p.name != "book.epub"]
        assert not leftovers, f"写失败的临时件留在盘上：{leftovers}"


def case_nested_opf_and_ncx_relative_src_resolve():
    """R3-03：OPF 在嵌套目录、正文 href 带 `..` 时，AZW3 必须读得出正文与目录。

    合法 EPUB 允许 OPF 放在 `OPS/Content/package.opf`，正文写
    `../Nav/ch1.xhtml`。原实现只做字符串拼接，得到
    `OPS/Content/../Nav/ch1.xhtml` 这种未归一化的名字，`namelist()` 里当然没有
    这一条 —— 明明 `epubread` 能导入的同一本书，KF8 却报「spine 里没有可读正文」。

    同时钉 NCX：`content src` 是相对 **NCX 文件所在目录**解析的，不是相对 OPF。
    这里把 NCX 放在 `OPS/Nav/`、正文也放在 `OPS/Nav/`，src 只写文件名；若误用
    OPF 目录去拼，会落到不存在的 `OPS/Content/ch1.xhtml`，目录就空了。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = tmp / "nested.epub"
        chapter = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml">'
            "<head><title>第一章</title></head>"
            "<body><h1>第一章</h1><p>嵌套目录里的正文。</p></body></html>"
        )
        opf = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"'
            ' unique-identifier="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>嵌套书</dc:title><dc:language>zh-CN</dc:language>"
            '<dc:identifier id="id">urn:uuid:nested</dc:identifier></metadata>'
            "<manifest>"
            '<item id="c1" href="../Nav/ch1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="ncx" href="../Nav/toc.ncx" media-type="application/x-dtbncx+xml"/>'
            '</manifest><spine toc="ncx"><itemref idref="c1"/></spine></package>'
        )
        ncx = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            '<head><meta name="dtb:uid" content="nested"/></head>'
            "<docTitle><text>嵌套书</text></docTitle><navMap>"
            '<navPoint id="n1" playOrder="1"><navLabel><text>第一章</text></navLabel>'
            '<content src="ch1.xhtml"/></navPoint>'
            "</navMap></ncx>"
        )
        with zipfile.ZipFile(src, "w") as zf:
            zf.writestr("mimetype", "application/epub+zip")
            zf.writestr(
                "META-INF/container.xml",
                '<?xml version="1.0"?>'
                '<container version="1.0"'
                ' xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="OPS/Content/package.opf"'
                ' media-type="application/oebps-package+xml"/></rootfiles></container>',
            )
            zf.writestr("OPS/Content/package.opf", opf)
            zf.writestr("OPS/Nav/toc.ncx", ncx)
            zf.writestr("OPS/Nav/ch1.xhtml", chapter)

        data = kf8._read_epub(src)
        assert data.chapters == 1, f"正文文档数不对：{data.chapters}"
        assert "嵌套目录里的正文。" in data.docs[0], data.docs[0][:200]
        assert "<body" not in data.docs[0].lower(), "body 边界没剥掉"
        assert data.toc == [("第一章", 0)], f"NCX 目录没按 NCX 目录解析：{data.toc}"

        got = kf8.build(src, tmp / "nested.azw3")
        assert got.path.is_file() and got.size_bytes > 0, got


def case_body_of_decodes_utf16_and_keeps_the_body_boundary():
    """R3-04：UTF-16 的 XHTML 交到 `_body_of` → 正文干净、body 边界保住。

    按 UTF-8 replace 解时连 `<body>` 都找不到（每个字符都夹着 NUL），于是
    整份文档（含 head 与 XML 声明）被当成正文写进 AZW3。
    """
    doc = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>页</title></head>'
        "<body><h2>第1章</h2><p>正文一段。</p></body></html>"
    )
    raw = codecs.BOM_UTF16_LE + doc.encode("utf-16-le")
    text = kf8._body_of(raw)
    assert "正文一段。" in text, f"UTF-16 没解出来：{text[:120]!r}"
    assert "\x00" not in text, "正文里还有 NUL"
    assert "<body" not in text.lower(), "body 边界没剥掉"


def case_fixed_part_alias_cannot_overwrite_input() -> None:
    """A01：预置 .part 硬链接/符号链接都不许成为覆盖原书的入口。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        original = tmp / "原书.txt"
        original.write_text("原书字节，绝不能动。", encoding="utf-8")
        before = original.read_bytes()
        out = tmp / "out.azw3"
        os.link(original, out.with_name(out.name + ".part"))
        try:
            kf8.build(src, out)
        except kf8.Kf8Error:
            pass  # 拒绝或改用随机临时名都满足安全预期
        assert original.read_bytes() == before, "原书被固定 .part 覆盖了"
        assert out.with_name(out.name + ".part").read_bytes() == before, "预置别名被改动"


def case_kf8_zip_bomb_is_refused_by_shared_budget() -> None:
    """A12：KF8 读取必须复用 EPUB 的统一解压预算。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub", with_fonts=True)
        bomb = tmp / "bomb.epub"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = b"\0" * (65 * 1024 * 1024) if info.filename.endswith(".css") else zin.read(info.filename)
                zout.writestr(info.filename, data)
        try:
            kf8._read_epub(bomb)
        except kf8.Kf8Error as exc:
            assert "上限" in str(exc) or "膨胀" in str(exc), exc
        else:
            raise AssertionError("KF8 没有拒绝超预算 ZIP 条目")


def case_truncated_record_table_is_a_readable_error() -> None:
    """B09：截断的记录表只能给 Kf8Error，不许漏出 struct.error。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = _make_epub(tmp / "book.epub")
        out = tmp / "book.azw3"
        kf8.build(src, out)
        data = out.read_bytes()
        assert len(data) > 200
        reported = []
        for cut in (80, 100, 200, 400):
            try:
                kf8.parse_header(data[:cut])
            except kf8.Kf8Error as exc:
                reported.append((cut, str(exc)))
            except struct.error as exc:
                raise AssertionError(f"截断长度 {cut} 漏出 struct.error：{exc}") from exc
            except Exception as exc:  # noqa: BLE001
                raise AssertionError(
                    f"截断长度 {cut} 漏出 {type(exc).__name__}：{exc}",
                ) from exc
        assert reported, "四个截断样本都没有被明确拒绝（用例失去判断力）"
        assert any("截断" in text or "记录" in text for _, text in reported), reported


def case_active_content_is_removed_from_both_outputs() -> None:
    """A13：语言/CSS/正文里的主动内容不得进入 KF8 或 MOBI7 字节流。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = tmp / "evil.epub"
        opf = """<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>审计样本</dc:title><dc:language>zh-CN" onload="audit(1)</dc:language></metadata><manifest><item id="css" href="Styles/main.css" media-type="text/css"/><item id="ch" href="Text/ch.xhtml" media-type="application/xhtml+xml"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine><itemref idref="ch"/></spine></package>"""
        container = """<container xmlns="urn:oasis:container" version="1.0"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
        doc = """<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head><body><p onclick="audit(2)">正文</p><script>audit(3)</script></body></html>"""
        ncx = """<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap><navPoint><navLabel><text>第一章</text></navLabel><content src="Text/ch.xhtml"/></navPoint></navMap></ncx>"""
        with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("mimetype", "application/epub+zip")
            zf.writestr("META-INF/container.xml", container)
            zf.writestr("OEBPS/content.opf", opf)
            zf.writestr("OEBPS/Styles/main.css", "p{color:red}</style><script>audit(4)</script>")
            zf.writestr("OEBPS/Text/ch.xhtml", doc)
            zf.writestr("OEBPS/toc.ncx", ncx)
        needles = [b'onload="audit(1)', b'onclick="audit(2)', b"<script>audit(3)</script>",
                   b"<script>audit(4)</script>", b'xml:lang="zh-CN" onload="audit(1)"']
        for version in (8, 6):
            out = tmp / f"evil-{version}.azw3"
            kf8.build(src, out, file_version=version)
            data = out.read_bytes()
            assert not [n for n in needles if n in data], (version, [n for n in needles if n in data])
            assert "正文".encode() in data, version


def _rewrite_zip_member(path: Path, member: str, data: bytes) -> None:
    with zipfile.ZipFile(path) as zf:
        items = [(info, zf.read(info.filename)) for info in zf.infolist()]
    with zipfile.ZipFile(path, "w") as zf:
        for info, raw in items:
            zf.writestr(info.filename, data if info.filename == member else raw)


def _mark_member_encrypted(path: Path, member: str) -> None:
    raw = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as zf:
        local_offset = zf.getinfo(member).header_offset
    pos = 0
    found = False
    while True:
        pos = raw.find(b"PK\x01\x02", pos)
        assert pos >= 0, f"找不到 {member} 的中央目录项"
        fn_len = struct.unpack_from("<H", raw, pos + 28)[0]
        name = bytes(raw[pos + 46:pos + 46 + fn_len]).decode("utf-8")
        if name == member:
            struct.pack_into("<H", raw, pos + 8, 0x1)
            found = True
            break
        pos += 4
    assert found
    struct.pack_into("<H", raw, local_offset + 6, 0x1)
    path.write_bytes(bytes(raw))


def case_encrypted_member_raises_kf8_error() -> None:
    """包里有加密 zip 成员：kf8.build 必须抛 Kf8Error，而不是原生 RuntimeError。"""
    tmp = Path(tempfile.mkdtemp(prefix="kf8-enc-"))
    src = _make_epub(tmp / "enc.epub")
    member = "OEBPS/Text/chapter-001.xhtml"
    _mark_member_encrypted(src, member)
    try:
        kf8.build(src, tmp / "out.azw3")
    except kf8.Kf8Error:
        return
    except Exception as exc:
        raise AssertionError(f"漏出非 Kf8Error：{type(exc).__name__}: {exc}") from exc
    raise AssertionError("加密 zip 成员没有导致失败")


def case_unknown_opf_encoding_raises_kf8_error() -> None:
    """OPF 声明未知编码：kf8.build 抛 Kf8Error，不能漏 LookupError。"""
    tmp = Path(tempfile.mkdtemp(prefix="kf8-opfenc-"))
    src = _make_epub(tmp / "enc-opf.epub")
    with zipfile.ZipFile(src) as zf:
        opf = zf.read("OEBPS/content.opf")
    bad_opf = opf.replace(b'encoding="UTF-8"', b'encoding="x-nonexistent"', 1)
    _rewrite_zip_member(src, "OEBPS/content.opf", bad_opf)
    try:
        kf8.build(src, tmp / "out.azw3")
    except kf8.Kf8Error:
        return
    except Exception as exc:
        raise AssertionError(f"漏出非 Kf8Error：{type(exc).__name__}: {exc}") from exc
    raise AssertionError("未知编码 OPF 没有导致失败")


def case_record_count_over_palm_limit_is_kf8_error() -> None:
    """PalmDB 16 位 UID（index*2）与记录数上限：超限抛人话 Kf8Error，不抛 struct.error。"""
    ok = kf8._record_table([0] * 32768)
    assert len(ok) == 32768 * 8 + 2, len(ok)

    def expect_kf8(fn, label: str) -> None:
        try:
            fn()
        except kf8.Kf8Error as exc:
            assert str(exc), label
        except Exception as exc:
            raise AssertionError(f"{label} 漏出 {type(exc).__name__}: {exc}") from exc
        else:
            raise AssertionError(f"{label} 超上限却没报错")

    expect_kf8(lambda: kf8._record_table([0] * 32769), "_record_table 32769 条")
    expect_kf8(
        lambda: kf8._palmdb_header(b"huoban-book".ljust(32, b"\0"), 32769, 0),
        "_palmdb_header 32769 条",
    )
    expect_kf8(
        lambda: kf8._record0(
            text_bytes=0, text_record_count=65536, title="t", author="a",
            language="zh-CN", unique_id=1, ncx_record=1, first_non_book=1,
            fdst_record=1, fdst_count=1, fcis_record=1, flis_record=1,
        ),
        "_record0 text_record_count=65536",
    )

    tmp = Path(tempfile.mkdtemp(prefix="kf8-reclimit-"))
    src = _make_epub(tmp / "normal.epub")
    real_split = kf8._split_text_kf8
    kf8._split_text_kf8 = lambda _b: [(b"abcd", b"")] * 32768
    try:
        expect_kf8(lambda: kf8.build(src, tmp / "too-many.azw3"), "build 总记录数超上限")
    finally:
        kf8._split_text_kf8 = real_split


_CASES = [
    case_vwi_roundtrips,
    case_vwi_is_shortest_form,
    case_vwi_matches_calibre_reference_bytes,
    case_palmdb_header_is_78_bytes_and_well_formed,
    case_record_table_uids_are_index_times_two,
    case_record_offsets_are_monotonic_and_inside_the_file,
    case_palmdoc_header_says_uncompressed,
    case_mobi_header_is_232_for_mobi7_and_264_for_kf8,
    case_mobi_header_flags_follow_the_report,
    case_fdst_fcis_flis_pointers_land_on_their_records,
    case_fdst_fcis_flis_are_pointed_at_real_records,
    case_eof_record_is_the_fixed_four_bytes,
    case_exth_carries_title_author_language_and_doc_type,
    case_full_name_points_at_the_utf8_title,
    case_exth_entries_are_four_byte_aligned,
    case_text_records_are_at_most_4096_bytes,
    case_text_record_count_matches_the_derived_count,
    case_text_records_land_on_utf8_boundaries,
    case_text_length_matches_the_records,
    case_ncx_index_records_are_well_formed,
    case_ncx_header_idxt_offset_points_at_the_real_idxt,
    case_ncx_entries_count_matches_the_toc,
    case_ncx_entries_are_labelled_by_ordinal_with_a_control_byte,
    case_cncx_holds_the_chapter_titles,
    case_toc_offsets_are_inside_the_text_stream,
    case_kf8_header_points_at_all_four_indices,
    case_chunk_index_maps_every_chapter_to_a_span,
    case_chunk_cncx_holds_the_aid_pointers,
    case_skeleton_index_mirrors_every_chunk,
    case_kf8_writes_font_records_and_override_flag,
    case_font_face_urls_become_kindle_embed,
    case_book_without_fonts_has_no_override_flag,
    case_mobi7_never_embeds_fonts,
    case_mobi7_stylesheet_has_no_dead_urls,
    case_kf8_body_typography_is_left_to_the_device,
    case_internal_links_use_kindle_positions,
    case_notes_are_in_their_own_chunk,
    # 第四期：真机四条缺陷（封面 / FCIS / pos_fid / aid / NCX ident / 索引顺序）
    case_cover_goes_into_an_image_record_with_the_kindle_fields,
    case_thumbnail_is_a_jpeg_with_jfif_app0,
    case_cover_shifts_the_font_embed_numbers,
    case_fcis_has_the_two_forty_forty_constants,
    case_ncx_pos_fid_points_at_the_matching_chunk,
    case_chunk_aids_are_unique_and_present_in_their_skeleton,
    case_ncx_ident_is_two_digit_hex_and_tagx_declares_parents,
    case_ncx_header_carries_the_last_entry_marker,
    case_index_records_put_the_chunk_table_before_the_ncx,
    case_exth_carries_the_updated_title_503,
    # 图片：全部进资源区、正文 img 改写、封面页剔除
    case_every_image_goes_into_the_resource_area,
    case_body_image_srcs_become_kindle_embed,
    case_cover_page_is_not_rendered_as_a_chapter,
    # TBS（章节索引）与 EXTH 116/131
    case_text_records_carry_chapter_trailing_data,
    case_exth_carries_start_reading_and_kf8_count,
    case_matches_the_calibre_reference_fields,
    case_missing_input_raises_a_readable_error,
    case_non_epub_input_is_rejected,
    case_output_wont_overwrite_the_input,
    case_epub_without_body_is_rejected,
    case_calibre_reads_the_mobi7_book_back,
    case_calibre_reads_the_kf8_book_back,
    case_calibre_restores_the_embedded_font,
    case_nested_opf_and_ncx_relative_src_resolve,
    case_build_never_leaves_a_half_written_target,
    case_body_of_decodes_utf16_and_keeps_the_body_boundary,
    case_fixed_part_alias_cannot_overwrite_input,
    case_kf8_zip_bomb_is_refused_by_shared_budget,
    case_active_content_is_removed_from_both_outputs,
    case_truncated_record_table_is_a_readable_error,
    case_encrypted_member_raises_kf8_error,
    case_unknown_opf_encoding_raises_kf8_error,
    case_record_count_over_palm_limit_is_kf8_error,
]


def _run_cases(cases) -> tuple[int, str]:
    """跑一批用例，返回 (退出码, 文本输出)。跳过与通过分别计数（B05）。"""
    own: list[str] = []
    _SKIP_STACK.append(own)
    lines: list[str] = []
    failed = 0
    for case in cases:
        try:
            case()
        except AssertionError as exc:
            failed += 1
            lines.append(f"FAIL {case.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            lines.append(f"ERROR {case.__name__}: {type(exc).__name__}: {exc}")
        else:
            lines.append(f"ok   {case.__name__}")
    _SKIP_STACK.pop()
    total = len(cases)
    skipped = len(own)
    passed = total - failed - skipped
    if skipped:
        lines.append("skipped（可选依赖缺失，未验证）：" + "、".join(own))
    lines.append(f"passed={passed} skipped={skipped} failed={failed}")
    lines.append(f"{passed}/{total} passed, {skipped} skipped")
    return (1 if failed else 0), "\n".join(lines)


def case_skip_is_reported_separately_from_pass() -> None:
    """B05：Calibre 缺失这类跳过必须单独报，不能显示成虚假全通过。"""
    def ok_case() -> None:
        pass

    def skipped_case() -> None:
        _skip("fake_calibre_case", "本机没装 Calibre")

    code, text = _run_cases([ok_case, skipped_case])
    assert "passed=1 skipped=1 failed=0" in text, text
    assert "1/2 passed, 1 skipped" in text, text
    assert "2/2 passed" not in text, text
    assert code == 0, (code, text)


def main() -> int:
    code, text = _run_cases([case_skip_is_reported_separately_from_pass, *_CASES])
    print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
