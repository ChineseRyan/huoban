# 本文件由编码肥鱼单一会话维护，2026-11-27。
"""KF8（AZW3）写出：把现有 EPUB 转成 Kindle 的 KF8 容器。

**不依赖 Calibre、零新增依赖**：只用标准库（`struct` / `zipfile` / `xml`）。

## 依据（逐段标出处，不靠记忆）

- **结构与字段清单**：私有库 `huoban-notes/research/reports/azw3-without-calibre.md`
  的「最小可用文件的字段清单」一节。该报告读的是 `leotaku/mobi`（MIT，commit
  `bf3c8d0`），只取格式规定（字段顺序、偏移算法、VWI 编码、INDX/TAGX/IDXT 布局），
  不搬它的 Go 命名、注释与模板字符串。
- **字段实际取值**：本机 Calibre 9.17 生成的 azw3 反向解析核对过（`tests/test_kf8.py`
  的 `case_matches_the_calibre_reference_fields` 拿真实样本逐字段比对）。
- **规范**：MobileRead Wiki 的 MOBI / PDB / KF8 三页，以及报告「与 MobileRead
  规范的对应」一节点出的三处来源。

## 许可证

Calibre 是 **GPLv3**：本模块**一行代码都没有来自 Calibre**。只把它的产物当
「Kindle 真的接受过什么」的只读样本，比对字段值（字节格式是规范，不是代码）。
`leotaku/mobi` 是 MIT：只读做法、不整段搬。

## 范围（第一期 + 第二期 + 第三期）

**第一期**：PalmDB 头、记录表、记录 0（PalmDoc + MOBI 264 头 + EXTH + 书名 + 填充）、
文本记录（不压缩）、NCX 索引（INDX / CNCX）、FLIS / FCIS / EOF、总装。

**第二期**：KF8 的四组索引 —— NCX、chunk（分块）、skeleton（骨架）、guide，
加上 `<body aid>` 锚点、FDST 分流、MOBI7 路径。

**第三期（内嵌字体）**：
- FONT 记录（zlib 压缩、不混淆，flags=1，数据从 24 字节处开始）；
- `EXTHOverrideFonts`（528，值 `true`）与 EXTHFlags 第 12 位（`0x1000`，
  「有内嵌字体」；本机 Calibre 带字体样本实测 `0x1050`）；
- 样式表里的 `@font-face` 的 `url(...)` 改写成 `url(kindle:embed:XXXX)`
  （不带引号、**不带** `?mime=`）；
- 样式表走**独立 flow**（flow 1），骨架里只放 `kindle:flow:0001` 链接 ——
  既省掉「每章抄一遍 CSS」的体积，也让 Calibre 能把 `kindle:embed` 换回
  真实字体路径（内联的 @font-face 会被它当「没被引用」裁掉）。

**第四期（KPW3 真机四条缺陷，2026-11-28）**：
- **封面**：读 OPF 的 `cover-image`（EPUB2 的 meta name=cover 与 EPUB3 的
  properties 两条线索），资源区写「封面原图 → 缩略图 JPEG」；EXTH
  201/202/203/125/129；`first_image_index` 指向封面。有封面时字体的
  `kindle:embed` 编号按资源序号整体后移（1/2 是图片，字体从 3 起）。
- **FCIS**：Fixed3/Fixed6/Fixed8 是常量 2/40/40，只有 TextLength 动态。
  第一版把记录数/字节数写进去，真机「一打开进度就 100%」。
- **目录位置**：NCX 的 pos_fid 指向**分块索引条目号**（不是目录序号）；
  每个骨架的 aid 唯一（原来全写 "0000"）；索引区顺序改成
  `分块 → 骨架 → guide → NCX`，`first_non_book` 指向分块表。
- **NCX 标识**：ident 用两位序号（`00`、`01`…），TAGX 声明 21/22/23
  （parent/child1/childn）—— 原来用的是 MOBI7 的「位置十六进制」规则。
- **EXTH 503**（UpdatedTitle）与 99 同写。

**风险提示（没有真机）**：字体能不能在 KPW3 上真的生效，只能靠真机判；
本机所有验证都是「Calibre 能把字体原样读回来」，那是代理指标，不是等价物。

**不做**：`EXTH 300`。它不是「内嵌字体签名」——kindling（MIT）的文档写的是
「Fontsignature，字典用，242 字节 Unicode 覆盖表」，Calibre 生成的带字体
AZW3 里也没有这一条。没有真样本支撑的字段不猜着写（写错反而可能让阅读器
去解一个不存在的字体混淆键）。

**不做（第三期之外）**：复杂 CSS 分块版式保真、多 flow 的图片/SVG 分流。

## MOBI7 的样式表没有 @font-face、也不留死链

MOBI7 一条资源记录都没有：不嵌字体、也不装图片。所以从 EPUB 原样抄过来的
`url("../Fonts/serif.otf")` 是**死链接**（阅读器按相对路径取一个不存在的文件）。
`_strip_dead_urls` 删两样：整个 `@font-face` 块（MOBI7 的阅读引擎基本不认它，
留着只是死规则），以及其余指向包内或网络的 `url()`；剩下的 `url()` 只允许
`data:`（内联）与 `#锚点`（同文档）。KF8 不走这条：那里字体真在 FONT 记录里，
url 要换成 `kindle:embed`。

## 一次实测纠正（写在这里，避免再信报告里的推断）

报告第 127 行推断「只做 MOBI7 时 chunk/skeleton 可以不要」。**在 KF8 上不成立**：
KF8 的读取器要靠 chunk/skeleton 两张表把文本流还原成 N 份 XHTML。第一次报
`KeyError: 6` 时我以为是「四组索引缺一不可」，其实是三处写错：NCX 指针写偏
4 字节、条目漏了控制字节、TAGX 里六个标签共用一个位。真正的硬要求是
**NCX + chunk + skeleton 三张表都要存在且字段对**（guide 可以缺）。

## 不可复现，别拿字节做断言

AZW3 不是逐字节可复现的（`docs/notes/azw3-not-byte-reproducible.md`）：
同一份 EPUB 连转两次体积相同、sha256 不同。所以**回归比对一律比 EPUB 或比结构**，
不许拿 azw3 的字节哈希当断言 —— 本模块的用例只断言结构字段。
"""

from __future__ import annotations

import functools
import html.parser
import io
import posixpath
import re
import struct
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .encoding import decode_markup
from .epubread import EpubReadError, _ZipBudget
from .writes import WriteConflict, atomic_write, ensure_safe_target

__all__ = [
    "Kf8Error",
    "Kf8Result",
    "build",
    "parse_header",
]

# ---------------------------------------------------------------------------
# 常量：全部来自报告「最小可用文件的字段清单」一节
# ---------------------------------------------------------------------------

# PalmDB 头长度。报告「PalmDB 头（78 字节）」。
PALMDB_HEADER_LEN = 78
# 记录表每条长度：Offset(4) + Attribute(1) + Skip(1) + UniqueID(2)。
RECORD_ENTRY_LEN = 8
# 记录表后面还有 2 字节填充（报告引 `pdb/pdb.go:61`、`:88`）。
RECORD_TABLE_PAD = 2
# PalmDB 16 位字段上限：记录表 UniqueID 写「下标 * 2」且字段宽 2 字节，
# 最大下标只能是 32767（UID=65534），因此总记录数最多 32768 条；
# 它同时低于 NumRecords（>H）与 PalmDoc TextRecordCount（>H）的 65535 上限。
MAX_TOTAL_RECORDS = 32768

# PalmDoc 头长度（16 字节）。
PALMDOC_HEADER_LEN = 16
# **Compression = 1 = 不压缩**。报告特意点出这一条：不用实现 PalmDoc LZ77。
COMPRESSION_NONE = 1
# 文本记录的目标大小。Calibre 与参考实现都写 0x1000。
TEXT_RECORD_SIZE = 0x1000

# MOBI 头长度：MOBI7 用 232，**KF8 用 264**。
# 依据：报告「记录 0」一节写明 FileVersion=8 时头从 232 变 264；
# 本机 Calibre 样本实测 headerLength=264、fileVersion=8（见 `parse_header`）。
MOBI_HEADER_LEN = 264
MOBI_HEADER_LEN_MOBI7 = 232
MOBI_MAGIC = b"MOBI"
MOBI_TYPE_BOOK = 2
TEXT_ENCODING_UTF8 = 65001
FILE_VERSION_KF8 = 8
MIN_VERSION_KF8 = 8
# MOBI7（KF7）的版本号。**为什么要有这条路**：KF8 的读取器要靠 NCX / chunk /
# skeleton 三张表把文本流还原成多份 XHTML（guide 可缺），而报告说 MOBI7 的头
# 里根本没有 chunk/skeleton 字段 —— 也就是说「能打开的最小文件」在 MOBI7
# 上是成立的，在 KF8 上不成立（KF8 那套索引现已做掉，见开头「范围」一节）。
FILE_VERSION_MOBI7 = 6
MIN_VERSION_MOBI7 = 6

# `0xFFFFFFFF` 在 MOBI 头里统一表示「没有这个索引/段」。
NONE_U32 = 0xFFFFFFFF

# EXTHFlags：报告写 `0b1010000`（= 0x50），本机 Calibre 样本实测 80，一致。
# **第 12 位（0x1000）表示「有内嵌字体」**：Calibre 的 writer 原话是
# 「Bit 12 being set indicates the presence of embedded fonts」，它生成的
# 带字体 azw3 实测就是 0x1050；没有字体时不置这一位。
EXTH_FLAGS = 0b1010000
EXTH_FLAG_FONTS = 0b1000000000000

# `ExtraRecordDataFlags`：MOBI7 不写 TBS 时为 0；KF8 必须带章节索引 TBS。
# 报告提到参考实现写 `0b11`、Calibre 样本写 3 —— 两位分别是 multibyte 与 TBS。
# 2026-11-28 真机：没有 TBS 时目录能出、点跳转报错；TBS 的 strand 就是章节索引。
EXTRA_RECORD_DATA_FLAGS = 0
EXTRA_RECORD_DATA_FLAGS_KF8 = 0b11

# 记录 0 末尾的零填充长度。报告引 `records/null.go:11`、`:59`：8192 字节。
NULL_FILL = 8192

# FLIS 记录：36 字节固定值。字段含义见报告「记录顺序」一节（FLIS 4 字节固定值）
# 与本机 Calibre 样本实测（`parse_header` 的用例钉住这一串）。
# 布局：`FLIS` + len(8) + 0x00410000 + 0 + NONE + 0x00010003 + 3 + 1 + NONE。
FLIS_BYTES = (
    b"FLIS"
    + struct.pack(">I", 8)
    + b"\x00\x41\x00\x00"
    + struct.pack(">I", 0)
    + struct.pack(">I", NONE_U32)
    + b"\x00\x01\x00\x03"
    + struct.pack(">I", 3)
    + struct.pack(">I", 1)
    + struct.pack(">I", NONE_U32)
)

# EOF 记录：固定 4 字节。报告「记录顺序」一节的最后一行。
EOF_BYTES = b"\xe9\x8e\r\n"

# FDST 记录的固定头长度。本机 Calibre 样本实测：`FDST` + 12 + 条数 + 每条 8 字节。
FDST_HEADER_LEN = 12

# EXTH 类型号。报告「EXTH 段」一节：最小集合是 99 书名、100 作者、113 ASIN、
# 501 文档类型 EBOK、524 语言；本机 Calibre 样本实际用 **503**（新版书名键）
# 而不是 99，两个都写最稳（老阅读器认 99，新的认 503）。
EXTH_TITLE = 99
EXTH_AUTHOR = 100
EXTH_TITLE_ALT = 503
EXTH_ASIN = 113
EXTH_LANGUAGE = 524
EXTH_DOC_TYPE = 501
EXTH_DATE = 106
# `EXTHOverrideFonts`：值是 ASCII `true`（**小写**，4 字节 `74 72 75 65`）。本机
# Calibre 9.17 生成的带字体 azw3 实测就是这么写的。它告诉阅读器「用书里带的
# 字体，别用系统字体」—— 有内嵌字体才写。
EXTH_OVERRIDE_FONTS = 528

# 封面相关（Calibre 带封面的 KF8 样本实测；leotaku/mobi 的 `createNullRecord`
# 与 `Realize` 是同一套写法）：
#   201 = 封面在**资源区**里的 0-based 下标（相对 first_image_index，不是记录号）
#   202 = 缩略图下标（= 201 + 1）
#   203 = 无假封面（固定 0）
#   125 = 资源总数（图片 + 字体；Calibre 的 4 = 2 图 + 2 字体）
#   129 = KF8 封面 URI：`kindle:embed:` + 1-based base32 编号
EXTH_KF8_COUNT_RESOURCES = 125
EXTH_KF8_COVER_URI = 129
EXTH_COVER_OFFSET = 201
EXTH_THUMB_OFFSET = 202
EXTH_FAKE_COVER = 203
# 116 = 起始阅读位置（Calibre 的 KF8 样本 = 第一个章节的 pos）。
# 131 = KF8 未识别资源计数（Calibre 写 0）。
EXTH_START_READING = 116
EXTH_KF8_UNIDENTIFIED_COUNT = 131

# FONT 记录（`huoban/kf8.py` 写入侧）：
#   `FONT` + 原始长度 + flags + 数据起点 + XOR 键长度 + XOR 键起点 + 压缩数据
# 依据两条：Calibre 的 `read_font_record`（只读参考）逐字段写明；
# kindling（MIT）的 `build_font_record` 注明 kindlegen 是「压缩但不混淆」
# —— flags 只置 zlib 位（0b1），XOR 键长度为 0，数据从 24 字节处开始。
FONT_FLAG_ZLIB = 0b1
FONT_HEADER_LEN = 24
FONT_MEDIA_OTF = "application/vnd.ms-opentype"
FONT_MEDIA_TTF = "application/x-font-ttf"

# Palm 时间戳的纪元：1904-01-01 00:00:00 UTC（PalmOS 的 epoc），不是 Unix 的 1970。
PALM_EPOCH_OFFSET = 2082844800  # 1904-01-01 到 1970-01-01 的秒数

# ZIP 里 EPUB 的入口。`huoban/epub.py` 的 CONTAINER_PATH 就是 OEBPS/content.opf，
# 但这里按规范从 META-INF/container.xml 里找，不写死路径（别的工具做的 EPUB 也能读）。
CONTAINER_XML = "META-INF/container.xml"


class Kf8Error(RuntimeError):
    """转换真的失败了：EPUB 读不出来、结构不自洽、写盘失败。

    与 `huoban/azw3.py` 的 `Azw3Error` 同义（那是 Calibre 那条路的失败）。
    """


@dataclass
class Kf8Result:
    """一次成功的转换。`seconds` 是墙钟时间，写进摘要给人看。"""

    path: Path
    size_bytes: int
    seconds: float
    record_count: int
    text_records: int
    chapters: int
    fonts: int = 0


# ---------------------------------------------------------------------------
# 变长整数（VWI）
# ---------------------------------------------------------------------------


def encode_vwi(value: int) -> bytes:
    """MOBI 的变长整数（索引条目与 CNCX 用的那一种）：**最高位那个字节在最后、
    且带 0x80 结束标记**，每字节 7 位、高位组在前。

    依据（两条实测）：
      * 本机 Calibre 生成的 azw3 样本里 `pos=2149` 编成 `10 e5`、`0` 编成
        `80`、`2` 编成 `82` —— 结束标记在**最后**一个字节上，连 0 都要带。
      * Calibre 的 `encint`/`decint` 文档（`ebooks/mobi/utils.py`，只读参考）：
        VWI 是「大端、每字节 7 位」；`decint(forward=True)` 读到带 0x80 的
        字节就停 —— 索引与 CNCX 都是这么读的。

    第一版把标记放在**首**字节（`0x80` → `81 00`），自己解自己能对上，但
    Calibre 读到 `81` 就以为值结束了：CNCX 字串长度被当成 1、tag 值全错位，
    它报 `CNCX entry at offset 0 has unknown format`。这条是实测纠正的。

    例：0 → `80`；3 → `83`；0x80 → `01 80`；0x4000 → `01 00 80`。
    """
    if value < 0:
        raise ValueError(f"VWI 不接受负数：{value}")
    groups = [value & 0x7F]
    value >>= 7
    while value:
        groups.append(value & 0x7F)
        value >>= 7
    groups.reverse()
    groups[-1] |= 0x80
    return bytes(groups)


def decode_vwi(data: bytes, pos: int = 0) -> tuple[int, int]:
    """从 `pos` 往后读一个 VWI，返回 `(值, 读完后的位置)`。

    结束标记（0x80）在**最后**一个字节上，所以往前扫、扫到带 0x80 的字节
    就是值的末尾；这与 Calibre 的 `decint(forward=True)` 一致。
    """
    value = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if byte & 0x80:
            return value, pos
    raise Kf8Error(f"VWI 读到末尾还没结束（起点 {pos}，长度 {len(data)}）")


# ---------------------------------------------------------------------------
# PalmDB 头与记录表
# ---------------------------------------------------------------------------


def _palm_timestamp(moment: datetime | None = None) -> int:
    """PalmOS 时间戳：自 1904-01-01 UTC 起的秒数。"""
    now = moment or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return int(now.timestamp()) + PALM_EPOCH_OFFSET


def _palm_name(title: str) -> bytes:
    """PalmDB 的 32 字节名字段。

    规范要求 ASCII（Calibre 做的是拼音转写 `Ce_Shi_Shu`）。我们不做转写：
    能塞进 ASCII 的就用，塞不进就用一个稳定的替代名 —— 这个名字**不影响阅读**，
    真正的书名在 EXTH 与 fullName 里（UTF-8）。所以这里宁可简单也不引依赖。
    """
    ascii_only = title.encode("ascii", "ignore").strip()
    if ascii_only:
        return ascii_only[:31].ljust(32, b"\0")
    # 全中文书名：用一个固定占位，保证 32 字节且可打印。
    return b"huoban-book"[:31].ljust(32, b"\0")


def _palmdb_header(name: bytes, num_records: int, stamp: int) -> bytes:
    """78 字节的 PalmDB 头。字段顺序照报告「PalmDB 头」一节的表。"""
    if len(name) != 32:
        raise Kf8Error(f"PalmDB 名字必须是 32 字节，实际 {len(name)}")
    if num_records > MAX_TOTAL_RECORDS:
        raise Kf8Error(
            f"总记录数 {num_records} 超出 PalmDB 上限（最多 {MAX_TOTAL_RECORDS} 条），这本书太大了",
        )
    return (
        name                                   # Name[32]
        + struct.pack(">H", 0)                 # FileAttributes
        + struct.pack(">H", 0)                 # Version
        + struct.pack(">I", stamp)             # CreationTime
        + struct.pack(">I", stamp)             # ModificationTime
        + struct.pack(">I", 0)                 # BackupTime
        + struct.pack(">I", 0)                 # ModificationNumber
        + struct.pack(">I", 0)                 # AppInfoID
        + struct.pack(">I", 0)                 # SortInfoID
        + b"BOOK"                              # Type
        + b"MOBI"                              # Creator
        + struct.pack(">I", num_records * 2 - 1)   # LastRecordUID
        + struct.pack(">I", 0)                 # NextRecordListID
        + struct.pack(">H", num_records)       # NumRecords
    )


def _record_table(offsets: list[int]) -> bytes:
    """记录表：每条 8 字节，末尾 2 字节填充。

    `Attribute` / `Skip` 一律 0，`UniqueID` 写「下标 * 2」——
    两者都是报告「记录表」一节明确的做法（跟随 Calibre）。
    """
    if len(offsets) > MAX_TOTAL_RECORDS:
        raise Kf8Error(
            f"记录表共 {len(offsets)} 条，超出 PalmDB 上限 {MAX_TOTAL_RECORDS} 条"
            "（UniqueID = 下标 × 2 会超出 16 位字段）",
        )
    out = bytearray()
    for index, offset in enumerate(offsets):
        out += struct.pack(">I", offset)
        out += bytes([0, 0])
        out += struct.pack(">H", index * 2)
    out += b"\0\0"
    return bytes(out)


# ---------------------------------------------------------------------------
# EXTH
# ---------------------------------------------------------------------------


def _exth_block(items: list[tuple[int, bytes]]) -> bytes:
    """EXTH 段：`EXTH` + 总长 + 条目数 + 每条 (type u32, len u32, data)。

    依据：报告「EXTH 段」一节。每条 len 含 8 字节头。
    """
    body = bytearray()
    for kind, payload in items:
        # 每条的数据按 4 字节对齐（Calibre 样本里 "true" 后面跟 4 字节 0 就是这样）。
        padded = payload + b"\0" * ((4 - len(payload) % 4) % 4)
        body += struct.pack(">I", kind)
        body += struct.pack(">I", 8 + len(padded))
        body += padded
    total = 12 + len(body)
    return b"EXTH" + struct.pack(">I", total) + struct.pack(">I", len(items)) + bytes(body)


# ---------------------------------------------------------------------------
# 记录 0
# ---------------------------------------------------------------------------


def _record0(
    *,
    text_bytes: int,
    text_record_count: int,
    title: str,
    author: str,
    language: str,
    unique_id: int,
    ncx_record: int,
    first_non_book: int,
    fdst_record: int,
    fdst_count: int,
    fcis_record: int,
    flis_record: int,
    first_image_index: int = NONE_U32,
    has_fonts: bool = False,
    div_record: int = NONE_U32,
    skel_record: int = NONE_U32,
    guide_record: int = NONE_U32,
    resource_count: int = 0,
    cover_offset: int | None = None,
    thumb_offset: int | None = None,
    extra_flags: int = 0,
    start_reading: int | None = None,
    file_version: int = FILE_VERSION_KF8,
) -> bytes:
    """记录 0：PalmDoc 头 + MOBI 头 + EXTH + 书名 + 零填充。

    依据：报告「记录 0：PalmDoc 头 + MOBI 头 + EXTH + 书名 + 填充」一节。
    """
    if text_record_count > 0xFFFF:
        raise Kf8Error(f"文本记录数 {text_record_count} 超出 16 位字段上限（65535）")
    title_bytes = title.encode("utf-8") if title else b""
    is_kf8 = file_version == FILE_VERSION_KF8
    header_len = MOBI_HEADER_LEN if is_kf8 else MOBI_HEADER_LEN_MOBI7
    exth = _exth_block(
        [
            (EXTH_TITLE, title_bytes),
            # 503（UpdatedTitle）与 99 两个都写：Calibre 只写 503、leotaku/mobi
            # 写 99+503；老阅读器认 99，新的认 503。只写 99 时元数据页可能空。
            (EXTH_TITLE_ALT, title_bytes),
            (EXTH_AUTHOR, author.encode("utf-8")),
            (EXTH_LANGUAGE, _safe_language(language).encode("ascii")),
            (EXTH_DOC_TYPE, b"EBOK"),
            (EXTH_DATE, _iso_date()),
        ]
        # 有内嵌字体才写 `EXTHOverrideFonts`：它让阅读器用书里的字体，
        # 而不是把书的 font-family 让给系统字体。没有字体还写它，等于逼
        # 阅读器丢掉用户选的字体却拿不出替代。
        + ([(EXTH_OVERRIDE_FONTS, b"true")] if has_fonts else [])
        # 125 = 资源总数（图片 + 字体）。Calibre 的带封面+字体样本是 4。
        + (
            [(EXTH_KF8_COUNT_RESOURCES, struct.pack(">I", resource_count))]
            if resource_count
            else []
        )
        # 封面三件套：201 偏移（相对 first_image_index）、203 无假封面、
        # 129 KF8 封面 URI（1-based base32）。缩略图有才写 202。
        + (
            [
                (EXTH_COVER_OFFSET, struct.pack(">I", cover_offset)),
                (EXTH_FAKE_COVER, struct.pack(">I", 0)),
                (
                    EXTH_KF8_COVER_URI,
                    f"kindle:embed:{_embed_code(cover_offset + 1)}".encode("ascii"),
                ),
            ]
            if cover_offset is not None
            else []
        )
        + (
            [(EXTH_THUMB_OFFSET, struct.pack(">I", thumb_offset))]
            if thumb_offset is not None
            else []
        )
        # 116 = 起始阅读位置（第一个章节的 pos）；131 = KF8 未识别资源计数。
        + (
            [(EXTH_START_READING, struct.pack(">I", start_reading))]
            if start_reading is not None
            else []
        )
        + (
            [(EXTH_KF8_UNIDENTIFIED_COUNT, struct.pack(">I", 0))]
            if is_kf8
            else []
        ),
    )
    full_name_offset = PALMDOC_HEADER_LEN + header_len + len(exth)
    full_name_length = len(title_bytes)

    # ---- PalmDoc 头（16 字节）----
    # 布局：compression(2) + unused(2) + textLength(4) + recordCount(2)
    #       + recordSize(2) + encryption(2) + unknown(2)。
    # 报告「PalmDoc 头（16 字节）」一节列了 5 个字段，但**实际是 16 字节**：
    # compression 后面还有一个 2 字节的 unused，不写它整个 MOBI 头会前移 2 字节。
    palm_doc = (
        struct.pack(">H", COMPRESSION_NONE)      # +0  Compression = 1 不压缩
        + struct.pack(">H", 0)                   # +2  unused
        + struct.pack(">I", text_bytes)          # +4  TextLength
        + struct.pack(">H", text_record_count)   # +8  TextRecordCount
        + struct.pack(">H", TEXT_RECORD_SIZE)    # +10 RecordSize
        + struct.pack(">H", 0)                   # +12 Encryption
        + struct.pack(">H", 0)                   # +14 Unknown
    )
    if len(palm_doc) != PALMDOC_HEADER_LEN:
        raise Kf8Error(f"PalmDoc 头拼出来是 {len(palm_doc)} 字节")

    # ---- MOBI 头（264 字节，KF8）----
    # 字段顺序照报告「MOBI 头」一节的清单；「没有」的索引一律 NONE_U32。
    # **偏移逐条与本机 Calibre 样本核对过**（见 `parse_header` 的字段表）：
    # +24 起是十个索引（4 个通名 + 6 个 extra），+64 才是 firstNonBookIndex。
    mobi = bytearray()
    mobi += MOBI_MAGIC
    mobi += struct.pack(">I", header_len)             # +4  header length
    mobi += struct.pack(">I", MOBI_TYPE_BOOK)         # +8  mobi type
    mobi += struct.pack(">I", TEXT_ENCODING_UTF8)     # +12 text encoding
    mobi += struct.pack(">I", unique_id)              # +16 unique id
    mobi += struct.pack(">I", file_version)           # +20 file version
    for _ in range(10):                               # +24..+64 十个索引
        mobi += struct.pack(">I", NONE_U32)
    mobi += struct.pack(">I", first_non_book)         # +64 first non text record
    mobi += struct.pack(">I", full_name_offset)       # +68 title offset
    mobi += struct.pack(">I", full_name_length)       # +72 title length
    mobi += struct.pack(">I", 0)                      # +76 language code
    mobi += struct.pack(">I", 0)                      # +80 in_lang
    mobi += struct.pack(">I", 0)                      # +84 out_lang
    mobi += struct.pack(">I", MIN_VERSION_KF8 if is_kf8 else MIN_VERSION_MOBI7)  # +88 min version
    # +92 是「第一个资源记录」：图片和字体的起始记录号。没有资源写 NONE。
    # 有字体时必须指向第一条 FONT —— Calibre 的 `extract_resources` 从这里
    # 开始数资源，`kindle:embed` 的 1 号就是它（本机 Calibre 的带字体样本
    # 里这个字段就是第一条 FONT 的记录号，哪怕全书没有图片）。
    mobi += struct.pack(">I", first_image_index)      # +92 first resource record
    mobi += struct.pack(">I", 0)                      # +96 huff first record
    mobi += struct.pack(">I", 0)                      # +100 huff count
    mobi += struct.pack(">I", 0)                      # +104 huff table offset
    mobi += struct.pack(">I", 0)                      # +108 huff table length
    mobi += struct.pack(">I", EXTH_FLAGS | (EXTH_FLAG_FONTS if has_fonts else 0))  # +112 EXTH flags
    mobi += b"\0" * 32                                # +116 unknown
    mobi += struct.pack(">I", NONE_U32)               # +148 unknown_index
    mobi += struct.pack(">I", NONE_U32)               # +152 DRM offset
    mobi += struct.pack(">I", NONE_U32)               # +156 DRM count
    mobi += struct.pack(">I", 0)                      # +160 DRM size
    mobi += struct.pack(">I", 0)                      # +164 DRM flags
    mobi += b"\0" * 8                                 # +168 unknown2
    # +176 FDST / +184 FCIS / +192 FLIS 三组指针。
    # **依据是 Calibre 自己的 writer 模板**（在它的 frozen 库里有明文，2026-11-27
    # 只读核对）：「# 192: FDST. fdst_record, fdst_count」「# 200: FCIS」
    # 「# 208: FLIS」，换算到 MOBI 起点就是 +176/+184/+192。模板里还有一句
    # 关键注释：「In MOBI 6 the fdst record is instead two two byte fields
    # storing the index of the first and last content records」—— 也就是说
    # KF8 的这里**不是** first/last content record，而是 FDST 指针。
    # 报告没给这一段，是我按 Calibre 的反向样本 + 它的 writer 模板补出来的。
    # MOBI7 走另一条：这里写「首/末条正文记录」两个 u16（Calibre 生成的 MOBI6
    # 样本实测是 `00 01 00 05`，即 1..5）。
    if is_kf8:
        mobi += struct.pack(">II", fdst_record, fdst_count)  # +176 FDST 记录 / +180 条数
    else:
        # 本机 Calibre 生成的 MOBI6 样本 +176 起是 `00 01 00 05 | 00 00 00 01`
        # 即「首/末正文记录」两个 u16 + 一个 u32 的 1（含义未知，照抄）。
        mobi += struct.pack(">HHI", 1, max(1, text_record_count), 1)  # +176
    mobi += struct.pack(">II", fcis_record, 1)        # +184 FCIS / +188 条数
    mobi += struct.pack(">II", flis_record, 1)        # +192 FLIS / +196 条数
    mobi += b"\0" * 8                                 # +200 unknown3
    mobi += struct.pack(">I", NONE_U32)               # +208 SRCS record
    mobi += struct.pack(">I", 0)                      # +212 SRCS count
    mobi += b"\0" * 8                                 # +216 unknown4
    # +226 是 **u16** 的 ExtraRecordDataFlags（不是 u32！）。写错位置会让
    # Calibre 报「The trailing data entries in this MOBI file are corrupted」：
    # 它按 u16 读 +226，若那里是 0xFFFF（上一版把 +224 写成 NONE 的高半字），
    # 它就以为每条正文记录都带 TBS。
    mobi += struct.pack(">H", 0)                      # +224 unknown
    mobi += struct.pack(">H", extra_flags)          # +226 extra data flags
    # +228 是 **NCX 索引**（两个版本都在这里）。第一版把 KF8 的写到 +232，
    # 结果 Calibre 在 +228 读到 0xFFFFFFFF，NCX 直接读空。
    mobi += struct.pack(">I", ncx_record)             # +228 NCX 索引
    if is_kf8:
        # 依据：Calibre 的 `reader/headers.py`（只读参考）——
        # `dividx, skelidx, datpidx, othidx = struct.unpack_from('>4L', raw, 0xF8)`
        # 换算到 MOBI 起点是 +232/+236/+240/+244；同一套编号在本机 Calibre
        # 生成的 azw3 样本上逐条核对过（分块 4、骨架 7、guide 9、NCX 12）。
        mobi += struct.pack(">I", div_record)         # +232 分块（div）索引
        mobi += struct.pack(">I", skel_record)        # +236 骨架索引
        mobi += struct.pack(">I", NONE_U32)           # +240 datp（本期没有）
        mobi += struct.pack(">I", guide_record)       # +244 guide 索引
        mobi += b"\0" * (MOBI_HEADER_LEN - len(mobi))  # +248..+264 未知

    if len(mobi) != header_len:
        raise Kf8Error(f"MOBI 头拼出来是 {len(mobi)} 字节，应当是 {header_len}")

    # 书名紧接 EXTH，末尾补 8192 个零。
    head = palm_doc + bytes(mobi) + exth + title_bytes
    return head + b"\0" * NULL_FILL


# ---------------------------------------------------------------------------
# 文本记录
# ---------------------------------------------------------------------------


def _split_text(html_bytes: bytes, limit: int | None = None) -> list[bytes]:
    """把 HTML 串流按 ≤ `limit`（默认 `TEXT_RECORD_SIZE`）切片。

    依据：报告「文本记录」一节 —— 因为 Compression=1，切片即可、不需要压缩。
    **必须按 UTF-8 字符边界切**：从中间切断一个汉字，Kindle 会显示成乱码。

    **正文切片必须是 4096**：Kindle 用 `TextLength / RecordSize` 推导记录数，
    切片改成 4088 会让实际条数与推导不一致（真机卡死）。TBS 是附加在记录
    尾部的数据，不占正文切片。
    """
    size = TEXT_RECORD_SIZE if limit is None else limit
    if not html_bytes:
        return [b""]
    records: list[bytes] = []
    pos = 0
    total = len(html_bytes)
    while pos < total:
        end = min(pos + size, total)
        if end < total:
            # 往后找下一个字符边界：UTF-8 的续字节形如 10xxxxxx。
            while end < total and (html_bytes[end] & 0xC0) == 0x80:
                end -= 1
            if end <= pos:
                # 极端情况（单个字符比一条记录还大）：只能硬切，保证不前移死循环。
                end = min(pos + size, total)
        records.append(html_bytes[pos:end])
        pos = end
    return records


# ---------------------------------------------------------------------------
# 索引（INDX / TAGX / IDXT / CNCX）
# ---------------------------------------------------------------------------
#
# 格式依据两条（都只读核对过，没有搬一行代码）：
#   1. 私有库报告「索引」一节：INDX 头 192 字节、TAGX 标签表、IDXT 偏移表、
#      CNCX 字串池。
#   2. 本机 Calibre 9.17 自己生成的 azw3/mobi 反向样本
#      （`backups/azw3-20261027/...`、`backups/_calibre_mobi7.mobi`）：
#      头字段、TAGX 标签元组、条目字节逐个对过。读取侧的规则在
#      calibre/ebooks/mobi/reader/{index,ncx,mobi8}.py（GPLv3，**只读参考**）。
#
# 这一层第一版写错了三处，全是实测撞出来的，别再犯：
#   * **条目里少了一个控制字节**。条目 = ident(长度字节 + 字节) + 控制字节
#     + 按 TAGX 顺序排的 VWI；漏掉控制字节会让读取器把第一个 VWI 当控制字节，
#     整条解错。
#   * **所有标签共用一个位**。控制字节是「按位表态」的，每个标签的 bitmask
#     必须是不同的位；共用 0x01 时六个标签只读出一个值，Calibre 报
#     `KeyError: 6`（它要 tag 6 却拿不到）。
#   * **条目记录的 count 写死**。它必须等于本记录里的条目数，写死 4 时
#     多于四条的目录会被截断。
#
# TAGX 的长度字段 = 12 + 4×(标签数+1)（**含末尾的 (0,0,0,1) 结束标记**），
# 控制字节数写 1。真样本里 IDXT 与 TAGX 之间还有若干字节空隙，读取器不看，
# 我们只保证 IDXT 4 字节对齐。

INDX_HEADER_LEN = 192
# 结束标记：标签号 0、0 个值、掩码 0、eof=1。
TAGX_END = (0x00, 0x00, 0x00, 0x01)
# 一个条目记录最多装多少字节：IDXT 用 u16 存偏移，必须 < 65536。
MAX_ENTRY_RECORD = 0xF000

# 标签定义：`(标签号, 值的个数, 位掩码)`。标签号含义见 Calibre 的
# `reader/ncx.py`（NCX）与 `reader/mobi8.py`（骨架/分块/guide）：
#   1 = pos（位置）        2 = len（长度）      3 = noffs（CNCX 偏移）
#   4 = hlvl（层级）        6 = pos_fid（[分块下标, 块内偏移]）
# MOBI7 的 NCX 只有 1..4（Calibre 自己生成的 MOBI6 样本如此）；
# KF8 的 NCX 与 div（分块）索引都是 2/3/4/6，骨架与 guide 是 1/6。
NCX_TAGS_MOBI7 = (
    (0x01, 1, 0x01),
    (0x02, 1, 0x02),
    (0x03, 1, 0x04),
    (0x04, 1, 0x08),
)
NCX_TAGS_KF8 = (
    (0x01, 1, 0x01),
    (0x02, 1, 0x02),
    (0x03, 1, 0x04),
    (0x04, 1, 0x08),
    # 21/22/23 = parent / child1 / childn。Calibre 的 KF8 NCX 一定声明这三个
    # 标签（掩码 0x10/0x20/0x40），但条目控制字节 0x8F 不置这些位 —— 也就是
    # 「声明了、实际平铺」。缺了这三行，Kindle 可能只认第一条目录（真机症状：
    # 目录只显示第 1 章）。
    (0x15, 1, 0x10),
    (0x16, 1, 0x20),
    (0x17, 1, 0x40),
    # pos_fid 的掩码在真样本里是 0x80（中间的 0x10/0x20/0x40 留给
    # parent/child1/childn 这三个层级标签），控制字节因此是 0x8F。
    (0x06, 2, 0x80),
)
# NCX 条目实际置位的控制字节：四个基础标签 + pos_fid，层级三位不置。
NCX_CONTROL_KF8 = 0x8F
DIV_TAGS = (
    (0x02, 1, 0x01),
    (0x03, 1, 0x02),
    (0x04, 1, 0x04),
    (0x06, 2, 0x08),
)
# 骨架条目的标签是「两套几何」：tag 1 两个值、tag 6 四个值，控制字节 0x0A
# （掩码 0x03 的值 2 = 两套）。真样本的条目值就是
# `[1, 1, 起点, 长度, 起点, 长度]`，写少了读取器认为条目残缺。
SKEL_TAGS = (
    (0x01, 1, 0x03),
    (0x06, 2, 0x0C),
)
SKEL_CONTROL = 0x0A
GUIDE_TAGS = (
    (0x01, 1, 0x01),
    (0x06, 2, 0x02),
)


def _trailing_data(
    from_off: int, to_off: int, chapters: list[tuple[int, int]], multibyte: int = 0,
) -> bytes:
    """一条文本记录的 multibyte 字节 + 章节 strand + 长度 VWI。

    依据两条（2026-11-28 真机定位后补）：
      * Calibre 的 `writer2/main.py`：`data += overlap; data += pack('>B',
        len(overlap))`，之后 `encode_trailing_data(tbs)`；`utils.py` 的
        `get_trailing_data` 先剥 TBS（`sz` 含长度字节），再按
        `(最后一字节 & 3) + 1` 剥 overlap + 长度字节。
      * `leotaku/mobi` 的 `records/tbs.go` + `util.go`（MIT）：同一套 strand
        编码，但它的长度不含自身；Calibre 的长度**含长度字节自身**，两者
        在 multibyte 恰为 1 字节时字节级等价。

    strand 的 value 位：bit0 = 跨记录、bit1 = 有 TBS（值 8）、bit2 = 多个兄弟章。
    Kindle 的章节导航（点目录跳转）读这条索引；Calibre 的 reader 完全不读。
    """
    strand: tuple[int, bool] | None = None
    siblings = 0
    for index, (start, length) in enumerate(chapters):
        end = start + length
        if start <= from_off and end >= to_off:
            exact = start == from_off or end == to_off
            strand = (index, not exact)
            break
        if from_off <= start <= to_off or from_off <= end <= to_off:
            if strand is None:
                strand = (index, False)
            siblings += 1
    data = bytes((multibyte & 0x03,))
    if strand is not None:
        index, does_span = strand
        value = (index << 3) | 0b0010
        if does_span:
            value |= 0b0001
        if siblings > 1:
            value |= 0b0100
        data += encode_vwi(value)
        data += encode_vwi(8)
        if siblings > 1:
            data += bytes((siblings,))
        if does_span:
            data += encode_vwi(0)
    return data + encode_vwi(len(data))


def _overlap_of(data: bytes, rest: bytes) -> bytes:
    """`data` 末尾被切断的 UTF-8 字符还缺几个字节（从 `rest` 取）。

    做法参考 Calibre 的 `create_text_record`（GPL，只读思路，未复制代码）：
    Calibre 的文本记录**硬切 4096**，末尾可能切断一个多字节字符；缺的字节
    从后续文本里取，作为 `overlap` 附在本条记录尾部。这样「每条正文正好
    4096 字节」成立，Kindle 用 `(记录号-1) * 4096` 算正文偏移才准。
    """
    i = len(data) - 1
    while i >= 0 and (data[i] & 0xC0) == 0x80:
        i -= 1
    if i < 0:
        return b""
    lead = data[i]
    if lead < 0x80:
        need = 1
    elif lead >> 5 == 0b110:
        need = 2
    elif lead >> 4 == 0b1110:
        need = 3
    elif lead >> 3 == 0b11110:
        need = 4
    else:
        return b""
    have = len(data) - i
    if have >= need:
        return b""
    return rest[: need - have]


def _split_text_kf8(html_bytes: bytes) -> list[tuple[bytes, bytes]]:
    """KF8 的文本记录：硬切 4096，返回 [(正文, overlap)]。

    **不能按 UTF-8 字符边界切**：按边界切会让每条短 1–3 字节，而 Kindle 用
    `TextLength / RecordSize` 与「记录号 × 4096」定位，累计偏移漂移后跳转
    就会落到错处（真机表现为跳转报错）。Calibre 用的是「硬切 + overlap」。
    """
    total = len(html_bytes)
    pieces: list[tuple[bytes, bytes]] = []
    pos = 0
    while pos < total:
        data = html_bytes[pos:pos + TEXT_RECORD_SIZE]
        pos += len(data)
        # overlap 最多取 3 个后续字节（UTF-8 最长 4 字节减去本段末尾已有的 1 字节），
        # 只切 4 字节窗口，不再每次复制 pos 之后的全文（否则长书是 O(N²) 内存搬运）。
        pieces.append((data, _overlap_of(data, html_bytes[pos:pos + 4])))
    return pieces


def _assemble_records(
    pieces: list[tuple[bytes, bytes]],
    chapters: list[tuple[int, int]],
) -> list[bytes]:
    """把 (正文, overlap) 拼成完整文本记录。

    顺序照 Calibre 的 writer2/main.py（GPL，只读思路，未复制代码）：

        [正文 4096][overlap][1 字节 overlap 长度][TBS][TBS 长度]

    overlap 与它自己的长度字节也参与「multibyte」剥法：剥 TBS 之后，
    `(最后一字节 & 3) + 1` 就是要切的字节数（overlap + 长度字节）。
    """
    out: list[bytes] = []
    cursor = 0
    for data, overlap in pieces:
        start = cursor
        end = cursor + len(data)
        out.append(
            data
            + overlap
            + _trailing_data(start, end, chapters, len(overlap)),
        )
        cursor = end
    return out


def _add_trailing(
    records: list[bytes], chapters: list[tuple[int, int]],
) -> list[bytes]:
    """给每条文本记录追加 TBS；`chapters` 是 [(pos, len)]（与 NCX 同源）。"""
    out: list[bytes] = []
    cursor = 0
    for record in records:
        start = cursor
        end = cursor + len(record)
        out.append(record + _trailing_data(start, end, chapters))
        cursor = end
    return out


def _tagx_block(tags: tuple[tuple[int, int, int], ...]) -> bytes:
    """TAGX：`TAGX` + 标签表结束偏移 + 控制字节数 + 标签表 + 结束标记。"""
    body = b"".join(bytes((tag, count, mask, 0x00)) for tag, count, mask in tags)
    body += bytes(TAGX_END)
    return b"TAGX" + struct.pack(">II", 12 + len(body), 1) + body


def _entry(ident: str, control: int, values: list[int]) -> bytes:
    """一条索引条目：ident + 控制字节 + VWI。

    控制字节按位表态：某个标签的掩码位为 1 就表示这条带了它的值。我们的条目
    每条都把全部标签写满，所以控制字节 = 所有掩码按位或。
    ident 的长度是**一个原始字节**（Calibre 的 `decode_string` 就这么读），
    不是 VWI；ident 超过 255 字节得改设计，这里直接报错不写坏文件。
    """
    raw = ident.encode("utf-8")
    if len(raw) > 255:
        raise Kf8Error(f"索引条目的 ident 太长（{len(raw)} 字节）：{ident[:20]!r}")
    return bytes((len(raw),)) + raw + bytes((control,)) + b"".join(
        encode_vwi(v) for v in values
    )


def _index_header_record(
    tagx: bytes,
    *,
    entry_records: int,
    entry_count: int,
    cncx_count: int,
    last_ident: str,
) -> bytes:
    """索引的第一条记录：INDX 头 + TAGX + 「最后条目」标记 + IDXT。

    Calibre 的四组索引在 TAGX 之后都有一条标记条目（字节级实测）：
    `[label 长度][label][u16 条目总数]`，再补零到 4 字节对齐。label 是
    **最后一条的 ident**（NCX `0B`、分块 `0000042502`、骨架 `SKEL…13`、guide `toc`）。
    IDXT 里的 1 个 u16 偏移指回它。

    Kindle 靠这条知道「这张表到哪为止」；只写 `IDXT + 4 个零` 等于告诉它
    没有头条目 —— 真机目录只出第 1 章、点跳转报错就是这一层（Calibre 的
    reader 按 IDXT 顺序读，不依赖这条，所以它一直是绿的）。

    字段值照 Calibre 样本：type=0、gen=2、code=65001、lng=NONE、
    total=条目总数、ncncx=后面跟的 CNCX 记录数。
    """
    head = bytearray()
    head += b"INDX"
    head += struct.pack(">I", INDX_HEADER_LEN)      # +4  len
    head += struct.pack(">I", 0)                    # +8  nul1
    head += struct.pack(">I", 0)                    # +12 type：0 = 表头
    head += struct.pack(">I", 2)                    # +16 gen
    head += struct.pack(">I", 0)                    # +20 start（IDXT，稍后回填）
    head += struct.pack(">I", entry_records)        # +24 count：后面几条条目记录
    head += struct.pack(">I", TEXT_ENCODING_UTF8)   # +28 code
    head += struct.pack(">I", NONE_U32)             # +32 lng
    head += struct.pack(">I", entry_count)          # +36 total
    head += struct.pack(">I", 0)                    # +40 ordt
    head += struct.pack(">I", 0)                    # +44 ligt
    head += struct.pack(">I", 0)                    # +48 nligt
    head += struct.pack(">I", cncx_count)           # +52 ncncx
    head += b"\0" * (180 - len(head))               # +56..+180 未知
    head += struct.pack(">I", INDX_HEADER_LEN)      # +180 TAGX 起点
    head += b"\0" * (INDX_HEADER_LEN - len(head))
    if len(head) != INDX_HEADER_LEN:
        raise Kf8Error(f"INDX 头拼出来是 {len(head)} 字节")

    body = bytearray(head) + tagx
    while len(body) % 4:
        body += b"\0"
    # 头记录的「最后条目」标记：label = 最后一条的 ident（Calibre 用大写十六进制）。
    label = (last_ident or "00").encode("ascii")
    if len(label) > 255:
        raise Kf8Error(f"头记录的 ident 太长：{last_ident[:20]!r}")
    marker_at = len(body)
    body += bytes((len(label),)) + label + struct.pack(
        ">H", min(entry_count, 0xFFFF),
    )
    while len(body) % 4:
        body += b"\0"
    start = len(body)
    struct.pack_into(">I", body, 20, start)
    body += b"IDXT" + struct.pack(">H", marker_at) + b"\0\0"
    while len(body) % 4:
        body += b"\0"
    return bytes(body)


def _entry_records(entries: list[bytes]) -> list[bytes]:
    """把条目装进若干条记录：INDX 头(192) + 条目区 + IDXT。

    条目多到一条记录放不下时（IDXT 的 u16 偏移装不下），自动分多条；
    头记录的 `count` 会跟着写成条数，所以分片是安全的。
    """
    groups: list[list[bytes]] = []
    current: list[bytes] = []
    size = INDX_HEADER_LEN
    for entry in entries:
        if current and size + len(entry) > MAX_ENTRY_RECORD:
            groups.append(current)
            current, size = [], INDX_HEADER_LEN
        current.append(entry)
        size += len(entry)
    groups.append(current)

    records: list[bytes] = []
    for group in groups:
        head = bytearray()
        head += b"INDX"
        head += struct.pack(">I", INDX_HEADER_LEN)     # +4  len
        head += struct.pack(">I", 0)                   # +8  nul1
        head += struct.pack(">I", 1)                   # +12 type：1 = 条目记录
        head += struct.pack(">I", 0)                   # +16 gen
        head += struct.pack(">I", 0)                   # +20 start（IDXT，稍后回填）
        head += struct.pack(">I", len(group))          # +24 count：本记录条目数
        head += struct.pack(">I", NONE_U32)            # +28 code
        head += struct.pack(">I", NONE_U32)            # +32 lng
        head += struct.pack(">I", 0)                   # +36 total
        head += b"\0" * (INDX_HEADER_LEN - len(head))
        if len(head) != INDX_HEADER_LEN:
            raise Kf8Error(f"INDX 条目头拼出来是 {len(head)} 字节")

        body = bytearray(head)
        offsets: list[int] = []
        for entry in group:
            if len(body) > 0xFFFF:
                raise Kf8Error("索引条目记录超过 65535 字节，IDXT 存不下偏移")
            offsets.append(len(body))
            body += entry
        # IDXT 必须**4 字节对齐**（实测：2 字节对齐时 Calibre 在它以为的
        # 位置读不到 IDXT，报 `unpack_from requires a buffer of at least N`）。
        while len(body) % 4:
            body += b"\0"
        struct.pack_into(">I", body, 20, len(body))
        body += b"IDXT"
        for offset in offsets:
            body += struct.pack(">H", offset)
        while len(body) % 4:
            body += b"\0"
        records.append(bytes(body))
    return records


def _index_group(
    items: list[tuple[str, list[int]]],
    tags: tuple[tuple[int, int, int], ...],
    cncx_texts: list[str] | None = None,
    *,
    control: int | None = None,
) -> list[bytes]:
    """生成一整套索引记录：表头 + 条目记录 +（可选的）CNCX。

    `control` 不给就取「所有掩码按位或」（= 每个标签各一份值）；骨架索引用
    的是「两套几何」，得显式给 0x0A。
    """
    ctl = _control_bits(tags) if control is None else control
    entries = [_entry(ident, ctl, values) for ident, values in items]
    records = _entry_records(entries)
    cncx = _cncx_record(cncx_texts) if cncx_texts is not None else None
    header = _index_header_record(
        _tagx_block(tags),
        entry_records=len(records),
        entry_count=len(items),
        cncx_count=1 if cncx is not None else 0,
        # 头记录的「最后条目」标记：label 就是最后一条的 ident。
        last_ident=items[-1][0] if items else "00",
    )
    return [header, *records] + ([cncx] if cncx is not None else [])


def _cncx_record(labels: list[str]) -> bytes:
    """CNCX：字串池。每条是「VWI 长度 + UTF-8 字节」。

    依据：报告「索引」一节的「CNCX 记录」那一条；偏移按**字节**累加，
    与 `_cncx_offsets` 一致。
    """
    out = bytearray()
    for text in labels:
        data = text.encode("utf-8")
        out += encode_vwi(len(data))
        out += data
    return bytes(out)


def _cncx_offsets(labels: list[str]) -> list[int]:
    """每条字串在 CNCX 里的字节偏移（跟 `_cncx_record` 的写法必须一致）。"""
    offsets: list[int] = []
    cursor = 0
    for text in labels:
        offsets.append(cursor)
        data = text.encode("utf-8")
        cursor += len(encode_vwi(len(data))) + len(data)
    return offsets


def _control_bits(tags: tuple[tuple[int, int, int], ...]) -> int:
    """所有标签都在时控制字节该是多少（掩码按位或）。"""
    value = 0
    for _, _, mask in tags:
        value |= mask
    return value



# ---------------------------------------------------------------------------
# FCIS
# ---------------------------------------------------------------------------


def _fdst_record(flows: list[tuple[int, int]]) -> bytes:
    """FDST：分流的起点/长度表。

    **这一条是实测逼出来的，不是从报告抄的**：报告「记录顺序」一节把 FDST 列在
    KF8 的清单里，但没说要它才能打开；而本机 Calibre 9.17 的 KF8 读取器在
    没有 FDST 时直接报 `KF8 does not have a valid FDST record` —— 也就是说
    **FDST 不是可选项，缺了整本书判为坏文件**。

    布局照本机 Calibre 样本：`FDST` + 固定头长(12) + 段数 + 每段 (start, end)。
    flow 0 是正文，flow 1 是样式表（`kindle:flow:0001` 指的就是它）。
    """
    if not flows:
        raise Kf8Error("FDST 至少要有正文这一段")
    body = b"".join(struct.pack(">II", start, end) for start, end in flows)
    return (
        b"FDST"
        + struct.pack(">I", FDST_HEADER_LEN)
        + struct.pack(">I", len(flows))
        + body
    )


def _fcis_record(text_bytes: int) -> bytes:
    """FCIS：52 字节。**只有 TextLength 是动态的**，其余全是常量。

    依据两条（2026-11-28 定案）：
      1. Calibre 9.17 的三本 KF8 样本（文本记录 1 / 105 / 141 条）逐字节相同：
         +0x0c=2、+0x1c=40、+0x24=40，只有 +0x14 是各自的文本长度。
      2. `leotaku/mobi`（MIT，commit bf3c8d0）的 `types/fixed.go` 里
         `FCISRecord` 字段名就是 Fixed3=2、Fixed6=40、Fixed8=40，
         `NewFCISRecord(TextLength)` 只把正文字节数填进 TextLength。

    第一版把文本记录数写进 +0x0c、把文本字节数写进 +0x1c/+0x24（注释还写着
    「与 Calibre 同口径」）。KPW3 真机上表现为「一打开进度就 100%」——
    FCIS 是 Kindle 的位置映射表，Calibre 的 reader 根本不读它，所以以前
    一直被 Calibre 验收放过去。
    """
    return (
        b"FCIS"
        + struct.pack(">I", 0x14)
        + struct.pack(">I", 0x10)
        + struct.pack(">I", 2)            # +0x0c Fixed3：常量 2
        + struct.pack(">I", 0)
        + struct.pack(">I", text_bytes)   # +0x14 TextLength：唯一的动态字段
        + struct.pack(">I", 0)
        + struct.pack(">I", 40)           # +0x1c Fixed6：常量 40
        + struct.pack(">I", 0)
        + struct.pack(">I", 40)           # +0x24 Fixed8：常量 40
        + struct.pack(">I", 8)
        + b"\x00\x01\x00\x01"
        + struct.pack(">I", 0)
    )


def _iso_date() -> bytes:
    """EXTH 106（出版日期），ISO 8601。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ").encode("ascii")


# ---------------------------------------------------------------------------
# 读 EPUB
# ---------------------------------------------------------------------------


@dataclass
class _Font:
    """EPUB 里的一份内嵌字体（原样字节，绝不改动）。"""

    href: str          # OPF 里写的 href（只用于排查）
    path: str          # ZIP 内路径（CSS 的 url() 要按它对）
    media_type: str    # `kindle:embed` 查询串里用的 MIME
    data: bytes        # 原始字体字节


@dataclass
class _CssFile:
    """一份样式表：除了文本还要记住它在包里的路径 —— `@font-face` 的
    `url("../Fonts/serif.otf")` 是相对这份 CSS 的，路径丢了就对不上字体。
    """

    path: str
    text: str


@dataclass
class _Image:
    """EPUB 里的一张图（封面 / 封底 / 章节插图）。

    **所有**图片都进资源区，不只封面： Kindle 的正文靠 `kindle:embed` 取图，
    资源区没有的那张就是死链（Calibre 里显示成破图，Kindle 上和丢图一样）。
    """

    href: str          # OPF 里写的 href（只用于排查）
    path: str          # ZIP 内路径（正文 img 的 src 要按它对）
    media_type: str    # `image/png` 之类，供 `kindle:embed` 的 ?mime= 查询串
    data: bytes        # 原始图片字节（不重新编码）
    is_cover: bool = False


@dataclass
class _EpubData:
    title: str
    author: str
    language: str
    # 每份 spine 文档的 body 内容（原样，未拼接）。
    docs: list[str]
    # 每份 spine 文档的 ZIP 内目录（改写正文 img 的 src 时按它对）。
    doc_bases: list[str]
    # 包里所有 CSS（带路径）。
    css: list[_CssFile]
    # 包里所有可内嵌的字体（按 manifest 顺序，结果稳定）。
    fonts: list[_Font]
    # 包里**所有**图片（按 manifest 顺序，封面排第一）。空的 = 没有图片。
    images: list[_Image]
    # 跳过的字体（WOFF 之类 Kindle 不支持）与其它提示，交调用方决定怎么报。
    warnings: list[str]
    chapters: int
    # 每个目录条目：(标题, 它在 spine 里是第几份文档)。
    toc: list[tuple[str, int]]


@dataclass
class _Kf8Part:
    """KF8 文本流里的一份「骨架 + 分块」切分。

    一份文件可以有**多个分块**（注释区单独一块）：KPW3 实测，注码指向同一
    分块里的注文时设备不动作；指向另一个分块才解析。Calibre 也是把每个文件
    切成多个 ~8KB 的分块。
    """

    title: str
    skel_pos: int      # 骨架在文本流里的字节偏移
    skel_len: int      # 骨架长度
    insert_pos: int    # 分块插入点（绝对流偏移，落在骨架内部）
    div_start: int     # 第一个分块在流里的起始偏移（= 骨架末尾）
    div_len: int       # 第一个分块长度
    aid: str           # 分块第一个标签上的 id（NCX 跳转锚点）
    chunks: list[tuple[int, int]] = field(default_factory=list)   # [(起点, 长度)]
    chunk_offsets: list[int] = field(default_factory=list)        # 每块在文件正文里的偏移


def _ns(tag: str) -> str:
    """把 `{namespace}tag` 拆成 `tag`，好按本地名比较（OPF/NCX 的命名空间不止一种写法）。"""
    return tag.rsplit("}", 1)[-1]


def _text_of(elem) -> str:
    return (elem.text or "").strip() if elem is not None else ""


def _image_kind(data: bytes) -> str:
    """按魔数认图片格式：`png` / `jpg` / `gif`；认不出返回空串。

    只收 Kindle 认的三种。WebP/AVIF 这类宁可跳过并记一条提示，也不塞进资源区
    让阅读器去猜（猜不出来就是一页空白，比没有封面更糟）。
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    return ""


def _make_thumb(cover: bytes) -> bytes:
    """把封面压成 Kindle 书架用的 JPEG 缩略图（失败返回空字节，不阻断出书）。

    为什么要重新编码成 JPEG：Kindle 的缩略图只认 JPEG；而且 766b/mobi 的
    README 记过「JPEG 不写 JFIF APP0，Kindle 显示不出来」的坑 —— Pillow 存
    JPEG 默认就带 APP0，比自己拼一个可靠。

    Pillow 不在（或图打不开）时返回空：只写封面记录、不写 202，书照常能读，
    只是书架上的缩略图退化成默认封面。
    """
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001 - 没有 Pillow 只影响缩略图
        return b""
    try:
        with Image.open(io.BytesIO(cover)) as img:
            img = img.convert("RGB")
            img.thumbnail((600, 800))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
            return out.getvalue()
    except Exception:  # noqa: BLE001 - 缩略图失败不该挡住出书
        return b""


_IMG_SRC_RE = re.compile(
    r'(<img\b[^>]*?\bsrc\s*=\s*)(["\'])([^"\']*)\2', re.IGNORECASE | re.DOTALL,
)


def _is_image_only_page(body: str, image_path: str, base: str) -> bool:
    """这一页是不是「只有一张封面图」的封面页。

    判据缺一不可：唯一那张 img 指向封面图；去掉标签后没有实质文字。
    这样的页收进正文会变成**第二个封面**（第一个是 EXTH 201 那个），而且它
    的 `<img>` 在 AZW3 里没有可用的相对路径 —— Calibre 与 Kindle 都显示破图。
    封底页不走这条（它指向的是封底图，不是封面图），必须留着。
    """
    match = _IMG_SRC_RE.search(body)
    if not match:
        return False
    if _resolve_href(base, match.group(3)) != image_path:
        return False
    text = re.sub(r"<[^>]*>", "", body)
    text = re.sub(r"\s+", "", text)
    return len(text) <= 20


def _rewrite_image_srcs(
    html: str, base: str, image_map: dict[str, tuple[int, str]],
) -> str:
    """把正文 `<img src="...">` 换成 `kindle:embed:<资源编号>?mime=<mime>`。

    资源编号与资源区顺序一致（1-based）；找不到已收图片的引用原样保留（那是
    死链，但至少不会把正常引用改坏）。`?mime=` 是图片才有的查询串 —— 字体
    的 `kindle:embed` 不带它（带了会被 Calibre 在 `?` 处拆开）。
    """
    if not image_map:
        return html

    def replace(match: re.Match) -> str:
        target = _resolve_href(base, match.group(3))
        hit = image_map.get(target)
        if hit is None:
            return match.group(0)
        index, mime = hit
        return (
            f"{match.group(1)}{match.group(2)}"
            f"kindle:embed:{_embed_code(index)}?mime={mime}"
            f"{match.group(2)}"
        )

    return _IMG_SRC_RE.sub(replace, html)


def _read_epub(path: Path) -> _EpubData:
    """`_read_epub_raw` 的稳定外壳：包内条目的坏 CRC / 坏压缩流一律转 `Kf8Error`。

    `zipfile` 在**打开**时不校验成员，读到坏条目才抛 `BadZipFile`；`zlib.error`
    则来自解压流本身。两者若不在这里收掉，会一路漏出 `convert()`，违背
    「失败一律 `Azw3Error`」的契约（界面拿到一个不认识的类名只能报通用错误）。
    """
    try:
        return _read_epub_raw(path)
    except Kf8Error:
        raise
    except EpubReadError as exc:
        raise Kf8Error(str(exc)) from exc
    except (zipfile.BadZipFile, zlib.error) as exc:
        raise Kf8Error(
            f"这个 EPUB 的压缩数据坏了（{exc.__class__.__name__}）：{path.name}",
        ) from exc


def _read_epub_raw(path: Path) -> _EpubData:
    """从 EPUB 里取出 KF8 需要的东西：元数据 + 一份 HTML 串流。"""
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise Kf8Error(f"读不了这个 EPUB（{exc.__class__.__name__}）：{path}") from exc
    with zf:
        budget = _ZipBudget(zf, path)
        names = set(budget.namelist())
        if CONTAINER_XML not in names:
            raise Kf8Error(f"这个 EPUB 里没有 {CONTAINER_XML}，不是标准的 EPUB")

        # ---- container.xml → OPF 路径 ----
        try:
            container = ET.fromstring(budget.read(CONTAINER_XML))
        except ET.ParseError as exc:
            raise Kf8Error(f"{CONTAINER_XML} 不是合法 XML：{exc}") from exc
        opf_path = ""
        for elem in container.iter():
            if _ns(elem.tag) == "rootfile":
                opf_path = elem.get("full-path") or ""
                if opf_path:
                    break
        if not opf_path or opf_path not in names:
            raise Kf8Error(f"container.xml 指的 OPF 不存在：{opf_path!r}")

        # ---- OPF：元数据 + spine + manifest ----
        try:
            opf = ET.fromstring(budget.read(opf_path))
        except ET.ParseError as exc:
            raise Kf8Error(f"{opf_path} 不是合法 XML：{exc}") from exc

        title = author = language = ""
        for elem in opf.iter():
            local = _ns(elem.tag)
            if local == "title" and not title:
                title = _text_of(elem)
            elif local == "creator" and not author:
                author = _text_of(elem)
            elif local == "language" and not language:
                language = _text_of(elem)

        manifest: dict[str, str] = {}
        media_types: dict[str, str] = {}
        for elem in opf.iter():
            if _ns(elem.tag) == "item":
                item_id = elem.get("id") or ""
                href = elem.get("href") or ""
                if item_id and href:
                    manifest[item_id] = href
                    media_types[item_id] = (elem.get("media-type") or "").lower()
        spine_ids = [
            elem.get("idref") or ""
            for elem in opf.iter()
            if _ns(elem.tag) == "itemref"
        ]

        base_dir = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""

        # ---- 封面路径（先定下来，读 spine 时要跳过封面页）----
        # 两条线索：EPUB2 的 `<meta name="cover" content="id">`、EPUB3 的
        # `properties="cover-image"`。
        cover_href = ""
        cover_id = ""
        for elem in opf.iter():
            if _ns(elem.tag) == "meta" and (elem.get("name") or "").strip().lower() == "cover":
                cover_id = (elem.get("content") or "").strip()
                break
        if cover_id:
            cover_href = manifest.get(cover_id, "")
        if not cover_href:
            for elem in opf.iter():
                if _ns(elem.tag) != "item":
                    continue
                if "cover-image" in (elem.get("properties") or "").split():
                    cover_href = elem.get("href") or ""
                    break
        cover_path = _zip_path(base_dir, cover_href) if cover_href else ""

        # ---- 每份 spine 文档 ----
        docs: list[str] = []
        doc_bases: list[str] = []
        doc_offsets: dict[str, int] = {}
        for item_id in spine_ids:
            href = manifest.get(item_id, "")
            if not href:
                continue
            inner = _zip_path(base_dir, href)
            if inner not in names:
                continue
            raw = budget.read(inner)
            body = _body_of(raw)
            base = posixpath.dirname(inner)
            # **封面页不进正文**：Kindle 的封面由 EXTH 201 提供，正文里再来一页
            # 就是「两个封面」；而那一页里的 `<img>` 在 AZW3 里没有相对路径，
            # Calibre 实测显示成破图（KPW3 同样不认）。
            if cover_path and _is_image_only_page(body, cover_path, base):
                continue
            # 记住这份文档在串流里的位置 —— NCX 要按「流内字节偏移」定位。
            doc_offsets[inner] = len(docs)
            docs.append(body)
            doc_bases.append(base)
        if not docs:
            raise Kf8Error("这本 EPUB 的 spine 里没有可读的正文（书是空的？）")

        # ---- CSS（可选）：把包里的样式表并进串流，保住基本的居中/缩进 ----
        # 记住每份 CSS 的 ZIP 路径：`@font-face` 的 url() 是相对它的，
        # 拆开存放会找不到字体。
        css_files: list[_CssFile] = []
        for _item_id, href in manifest.items():
            if not href.lower().endswith(".css"):
                continue
            inner = _zip_path(base_dir, href)
            if inner in names:
                try:
                    css_files.append(
                        _CssFile(path=inner, text=budget.read(inner).decode("utf-8", "replace")),
                    )
                except OSError:
                    continue

        # ---- 字体（可选）：已经由清洗/打包那一步决定嵌不嵌，这里只搬运 ----
        # 判定口径：manifest 里声明成字体、或者后缀是 .otf/.ttf/.ttc；
        # WOFF/WOFF2 跳过并记一条提示（Kindle 渲染器不支持，硬塞进去等于坏文件）。
        fonts: list[_Font] = []
        warnings: list[str] = []
        for item_id, href in manifest.items():
            lower = href.lower()
            media = media_types.get(item_id, "")
            inner = _zip_path(base_dir, href)
            if inner not in names:
                continue
            is_font = (
                lower.endswith((".otf", ".ttf", ".ttc"))
                or media.startswith("font/")
                or media in {
                    "application/vnd.ms-opentype",
                    "application/x-font-ttf",
                    "application/x-font-otf",
                    "application/x-font-truetype",
                    "application/font-sfnt",
                }
            )
            if not is_font:
                continue
            if lower.endswith((".woff", ".woff2")) or media in {
                "font/woff", "font/woff2", "application/font-woff",
            }:
                warnings.append(f"跳过 WOFF 字体（Kindle 不支持）：{href}")
                continue
            try:
                payload = budget.read(inner)
            except OSError:
                warnings.append(f"字体读不出来，已跳过：{href}")
                continue
            if not payload:
                warnings.append(f"字体是空文件，已跳过：{href}")
                continue
            fonts.append(
                _Font(
                    href=href,
                    path=inner,
                    media_type=_font_media_type(payload),
                    data=payload,
                ),
            )

        # ---- 图片（可选）：**所有**图片都进资源区，不只封面 ----
        # 封面排第一（EXTH 201 指向它），其余按 manifest 顺序；正文里的 <img>
        # 随后由 `_rewrite_image_srcs` 统一改写成 `kindle:embed:<资源编号>`。
        # 只收 Kindle 认的 PNG/JPEG/GIF；WebP/SVG 记一条提示跳过（硬塞进去
        # 阅读器解不出来，正文那一页就是空白）。
        images: list[_Image] = []
        cover_image: _Image | None = None
        for item_id, href in manifest.items():
            inner = _zip_path(base_dir, href)
            if inner not in names:
                continue
            media = media_types.get(item_id, "")
            lower = href.lower()
            looks_image = (
                media.startswith("image/")
                or lower.endswith((".png", ".jpg", ".jpeg", ".gif"))
            )
            if not looks_image:
                continue
            try:
                payload = budget.read(inner)
            except OSError:
                warnings.append(f"图片读不出来，已跳过：{href}")
                continue
            kind = _image_kind(payload)
            if not kind:
                if payload:
                    warnings.append(f"图片格式 Kindle 不认，已跳过：{href}")
                continue
            image = _Image(
                href=href,
                path=inner,
                media_type={"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif"}[kind],
                data=payload,
            )
            if cover_path and inner == cover_path:
                image.is_cover = True
                cover_image = image
            else:
                images.append(image)
        if cover_image is not None:
            images.insert(0, cover_image)

        # ---- 目录：从 toc.ncx 取（nav.xhtml 是 EPUB3 的，老阅读器不认） ----
        toc = _read_toc(budget, names, manifest, base_dir, doc_offsets)
        return _EpubData(
            title=title or path.stem,
            author=author,
            language=language or "zh-CN",
            docs=docs,
            doc_bases=doc_bases,
            css=css_files,
            fonts=fonts,
            images=images,
            warnings=warnings,
            chapters=len(docs),
            toc=toc,
        )


def _read_toc(
    budget,
    names: set[str],
    manifest: dict[str, str],
    base_dir: str,
    doc_offsets: dict[str, int],
) -> list[tuple[str, int]]:
    """从 toc.ncx 读目录：返回 [(标题, spine 里的第几份文档)]。

    为什么读 toc.ncx 而不是 nav.xhtml：KF8 的 NCX 就是照着 EPUB2 的 ncx 做的，
    playOrder 与层级语义一一对应；nav.xhtml 是 EPUB3 的，结构不同，还要再解一层。
    两者都没有就返回空（调用方会退化成一条「正文」）。
    """
    ncx_path = ""
    for href in manifest.values():
        if href.lower().endswith(".ncx"):
            ncx_path = _zip_path(base_dir, href)
            break
    if not ncx_path or ncx_path not in names:
        return []
    try:
        root = ET.fromstring(budget.read(ncx_path))
    except (ET.ParseError, KeyError, LookupError):
        return []

    out: list[tuple[str, int]] = []
    # NCX 的 content src 是**相对 NCX 文件所在目录**的，不是相对 OPF。
    # 两者通常在同一层（结果相同），但 NCX 放进子目录时用错基准就找不到条目，
    # 目录会静默退化成一条「正文」。
    ncx_dir = posixpath.dirname(ncx_path)
    ncx_base = f"{ncx_dir}/" if ncx_dir else ""
    for point in root.iter():
        if _ns(point.tag) != "navPoint":
            continue
        label = ""
        src = ""
        for child in point:
            if _ns(child.tag) == "navLabel":
                for text in child.iter():
                    if _ns(text.tag) == "text":
                        label = _text_of(text)
                        break
            elif _ns(child.tag) == "content":
                src = child.get("src") or ""
        if not label or not src:
            continue
        target = _zip_path(ncx_base, src)
        index = doc_offsets.get(target)
        if index is None:
            continue
        out.append((label, index))
    return out


def _char_to_byte_offsets(html: str, char_offsets: list[int]) -> list[int]:
    """把「字符串里的字符下标」换算成「UTF-8 字节偏移」。

    为什么要换算：NCX 存的是字节偏移；中文一个字在 UTF-8 里是 3 字节，
    拿字符下标当字节偏移会让目录整体前移（跳到的位置不对）。
    """
    out: list[int] = []
    last_char = 0
    last_byte = 0
    for char_pos in char_offsets:
        char_pos = max(char_pos, last_char)
        last_byte += len(html[last_char:char_pos].encode("utf-8"))
        last_char = char_pos
        out.append(last_byte)
    return out


def _zip_path(base_dir: str, href: str) -> str:
    """把 manifest 里的相对 href 拼成 ZIP 内的路径（去掉锚点与查询串）。

    拼完必须 `posixpath.normpath`：合法 EPUB 在 OPF 嵌套时会把正文写成
    `../Text/ch1.xhtml`，只做字符串拼接会得到 `OPS/Content/../Text/ch1.xhtml`
    —— `namelist()` 里没有这种名字，于是同一本 `epubread` 能导入的书，KF8
    却报「spine 里没有可读的正文」。
    """
    href = unquote(href.split("#", 1)[0].split("?", 1)[0])
    if not href:
        return ""
    if href.startswith("/"):
        joined = href
    elif base_dir and not href.startswith(base_dir):
        joined = base_dir + href
    else:
        joined = href
    normalized = posixpath.normpath(joined)
    # normpath 会把开头的 "/" 留下（除非全是 ..）；ZIP 名不带前导斜杠。
    if joined.startswith("/") and not normalized.startswith("/"):
        normalized = "/" + normalized
    return "" if normalized == "." else normalized


def _font_media_type(data: bytes) -> str:
    """`kindle:embed` 查询串里的 MIME：按字体文件头判定，不信任 manifest。

    OpenType/CFF 以 `OTTO` 开头，TrueType 是 `\\x00\\x01\\x00\\x00` 或 `ttcf`。
    manifest 里写 `application/octet-stream` 的话，Kindle 会拒绝这份字体。
    """
    if data[:4] == b"OTTO":
        return FONT_MEDIA_OTF
    return FONT_MEDIA_TTF


def _resolve_href(base_dir: str, ref: str) -> str:
    """把样式表里的相对 url() 解析成 ZIP 内路径（能处理 `../`）。"""
    ref = unquote(ref.split("#", 1)[0].split("?", 1)[0])
    if not ref:
        return ""
    joined = posixpath.join(base_dir, ref) if base_dir else ref
    return posixpath.normpath(joined)


_EMBED_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUV"


def _embed_code(index: int) -> str:
    """`kindle:embed` 的编号：4 位 base32（0-9、A-V），从 1 开始。

    依据：Calibre 的 `reader/markup.py`（只读参考）—— `int(m.group(1), 32)`
    且「Resource numbers in kindle:embed URLs are 1-based」；kindling 的
    `encode_kindle_embed_base32` 也是同一套字母表。
    """
    if index <= 0:
        raise Kf8Error(f"kindle:embed 编号必须从 1 开始，实际 {index}")
    out = ["0"] * 4
    value = index
    for slot in range(3, -1, -1):
        out[slot] = _EMBED_DIGITS[value % 32]
        value //= 32
    return "".join(out)


# 只匹配 url(...)，`local(...)` 与别的声明一律不碰。
_CSS_URL_RE = re.compile(
    r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^'"()\s]+))\s*\)""",
)


def _rewrite_font_urls(
    css: str, css_path: str, fonts: list[_Font], image_count: int = 0,
) -> str:
    """把 `@font-face` 里指向包内字体的 url() 换成 `kindle:embed:XXXX?mime=…`。

    为什么要换：KF8 的字体是独立的 FONT 记录，正文里不能再用 EPUB 的相对
    路径（那些文件在 AZW3 里根本不存在）。`kindle:embed:<4 位 base32>` 才是
    Kindle 认识的写法（Calibre 的 `expand_mobi8_markup` 就是这么解回来的）。
    指向不到已内嵌字体的 url() 原样保留，让别的引用（图片）照旧。

    `image_count` 是排在字体前面的图片记录数：`kindle:embed` 的编号是**资源
    序号**（1-based），有封面时图片先占号，字体必须整体后移。不位移，字体
    引用会指到封面上。
    """
    if not fonts:
        return css
    by_path = {
        font.path: (image_count + i, font)
        for i, font in enumerate(fonts, start=1)
    }
    css_dir = posixpath.dirname(css_path)

    def replace(match) -> str:
        ref = match.group(1) or match.group(2) or match.group(3) or ""
        target = _resolve_href(css_dir, ref)
        hit = by_path.get(target)
        if hit is None:
            return match.group(0)
        index, font = hit
        # **不带 `?mime=`**：字体这种 URL 就只写编号。依据是 Calibre 的
        # `reader/markup.py` 注释 —— `kindle:embed:XXXX   (used for fonts)`
        # 没有查询串（`?mime=` 是图片与 flow 才有的）。带了 `?mime=` 会被
        # Calibre 的 CSS 解析器在 `?` 处拆开，`@font-face` 的 src 直接语法错，
        # 字体随后被当「没被引用」裁掉（实测两次）。
        return f"url(kindle:embed:{_embed_code(index)})"

    return _CSS_URL_RE.sub(replace, css)


def _font_record(data: bytes) -> bytes:
    """一条 FONT 记录：`FONT` + 原始长度 + flags + 数据起点 + XOR 键长度/起点
    + zlib 压缩后的字体字节。

    flags 只置 zlib 位、不混淆：kindlegen 就是这么写的（kindling 的
    `build_font_record` 注释：「kindlegen compresses but does not obfuscate」），
    本机 Calibre 样本则是 zlib + 20 字节 XOR（flags=0b11）—— 两种读法
    Calibre 都认，我们选简单的这种。
    """
    compressed = zlib.compress(data, 9)
    return (
        b"FONT"
        + struct.pack(">IIIII", len(data), FONT_FLAG_ZLIB, FONT_HEADER_LEN, 0, 0)
        + compressed
    )


def _body_of(raw: bytes) -> str:
    """从一份 XHTML 里取出 `<body>` 的内容。

    取不到 body 就退回整份文本（有的 EPUB 直接放 HTML 片段）。
    这一步**不改内容**：只剥掉外层的 html/head/body，保留段落与行内标签。
    """
    text = decode_markup(raw)
    lower = text.lower()
    start = lower.find("<body")
    if start >= 0:
        gt = text.find(">", start)
        end = lower.rfind("</body>")
        if gt >= 0 and end > gt:
            return text[gt + 1:end]
    # 没有 <body>：如果是个完整文档，砍掉 XML 声明与 head。
    end_head = lower.rfind("</head>")
    if end_head >= 0:
        end_head = text.find(">", end_head)
        if end_head >= 0:
            return text[end_head + 1:]
    return text


# MOBI7 用：整块 `@font-face { … }` 是死规则 —— 它不写字体记录，阅读引擎也
# 基本不认 @font-face，留着只会让设备白解析一遍。删块后留下的空行不影响解析。
_CSS_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^{}]*\}", re.IGNORECASE | re.DOTALL)

# MOBI7 用：`url(x) format("…")` 整项算一个引用，要连 format 一起删掉。
_CSS_URL_ITEM_RE = re.compile(
    r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^'"()\s]+))\s*\)"""
    r"""(?:\s*format\(\s*(?:"[^"]*"|'[^']*'|[^)]*)\s*\))?""",
)


def _strip_dead_urls(css: str) -> str:
    """删掉 `@font-face` 块与死链 `url()`（MOBI7 专用）。

    为什么删：MOBI7 不写任何资源记录 —— 没有 FONT、也没有图片 —— 所以样式表
    里 `url("../Fonts/serif.otf")` 指向的文件在产物里根本不存在，设备会白找
    一趟。KF8 不能这么干：那里字体真在 FONT 记录里，url 要换成
    `kindle:embed:XXXX`（见 `_rewrite_font_urls`）。

    为什么整块删 `@font-face`：MOBI7 的阅读引擎基本不认它，这条规则无论怎么写
    都指不到字体，留着只是死规则（本机 Calibre 生成的 MOBI7 也不带 @font-face）。
    留 `local(...)` 回退是「也许设备认」的猜测，而删掉不需要任何猜测。

    只留 `data:`（内联，不依赖包）与 `#锚点`（同文档）两种。`http(s):` 也删：
    MOBI7 的阅读器不会替样式表去抓网络资源，留着只是让设备白等一次超时。
    这条不变量就是断言里那句「样式表里的 url() 永远不需要外部文件」。
    """

    def replace(match: re.Match) -> str:
        ref = (match.group(1) or match.group(2) or match.group(3) or "").strip()
        if ref.lower().startswith(("data:", "#")):
            return match.group(0)
        return ""

    out = _CSS_FONT_FACE_RE.sub("", css)
    out = _CSS_URL_ITEM_RE.sub(replace, out)
    # 删掉一项会留下 `src: , local(...)` / `a, , b` 这类残渣，按顺序收干净：
    # 先压连续逗号，再吃掉「属性名 + 冒号 + 逗号」，最后处理逗号贴分号。
    out = re.sub(r"\s*,\s*,+\s*", ", ", out)
    out = re.sub(r"(?i)(\b[\w-]+)\s*:\s*,\s*", r"\1: ", out)
    out = re.sub(r",\s*;", ";", out)
    # 值被删空的声明（`src: ;`）整条不要 —— 空声明没有意义，还可能被当成
    # 解析错误。
    return re.sub(r"(?i)\b[\w-]+\s*:\s*;", "", out)


def _esc_attr(text: str) -> str:
    return _esc(text).replace('"', "&quot;").replace("'", "&#39;")


def _safe_language(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9-]+", "", text or "")[:64]
    return cleaned or "zh-CN"


def _safe_css(text: str) -> str:
    """只做确定性净化：截断 style 闭合、去掉可执行 CSS 表达式与外部导入。"""
    out = re.sub(r"(?is)<\s*(script|iframe|object|embed)\b[^>]*>.*?</\s*\1\s*>", "", text or "")
    out = re.sub(r"(?is)</\s*style", r"<\\/style", out)
    out = re.sub(r"(?is)@import\s+(?:url\s*\([^)]*\)|['\"][^'\"]*['\"])\s*;?", "", out)
    out = re.sub(r"(?is)\bexpression\s*\([^)]*\)", "", out)
    out = re.sub(r"(?is)\b(?:javascript|vbscript)\s*:", "", out)
    out = re.sub(r"(?is)\b(?:behavior|-moz-binding)\s*:[^;}]*;?", "", out)
    return out


# 正文规则：选择器恰好是 body / p。只动这两条，注释、标题、诗词各有自己的行高。
_KINDLE_TEXT_RULE = re.compile(r"(?m)^([ \t]*)(body|p)([ \t]*)\{([^{}]*)\}")


def _kindle_body_css(css: str) -> str:
    """AZW3/KF8 的正文交给设备（亚马逊《Kindle 电子书发布指南》10.3.2）。

    正文（body / p）不写死 line-height：Kindle 会在书内样式之上再叠设备设置，
    书里钉死 1.8、设备再放大一档就散得不能看；官方只给下限（不低于 1.2em），
    没有推荐值。body 的左右 margin 一律 0，读者用设备选项自选。
    EPUB 那条线不经过这里：1.8 在 W3C《中文排版需求》的 1.5–2.0 之内，本版不动。

    只改选择器恰好是 body / p 的规则；非正文（h1、p.note、p.verse…）原样保留。
    """

    def fix(match: re.Match) -> str:
        indent, tag, space, inner = match.groups()
        inner = re.sub(r"(?m)^[ \t]*line-height[ \t]*:[^;]*;[ \t]*\n?", "", inner)
        if tag == "body":
            if re.search(r"(?m)^[ \t]*margin[ \t]*:", inner):
                inner = re.sub(r"(?m)^([ \t]*)margin[ \t]*:[^;]*;", r"\1margin: 0;", inner)
            else:
                inner = "margin: 0;\n" + inner
            inner = re.sub(
                r"(?m)^[ \t]*margin-(?:left|right|inline)[ \t]*:[^;]*;[ \t]*\n?", "", inner,
            )
        return f"{indent}{tag}{space}{{{inner}}}"

    return _KINDLE_TEXT_RULE.sub(fix, css)


class _SafeHtmlParser(html.parser.HTMLParser):
    """白名单序列化正文：保留文字与安全标签，丢事件属性、脚本与主动容器。"""

    _ALLOWED = {
        "p", "div", "span", "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr",
        "img", "image", "figure", "figcaption", "blockquote", "pre", "code",
        "em", "strong", "b", "i", "u", "s", "sub", "sup", "a", "ul", "ol", "li",
        "table", "thead", "tbody", "tfoot", "tr", "td", "th", "svg", "path", "rect",
        "circle", "line", "polyline", "polygon", "g", "defs", "use",
    }
    _DROP_CONTENT = {
        "script", "style", "iframe", "object", "embed", "form", "input", "button",
        "textarea", "select", "option", "video", "audio", "source", "track", "canvas",
        "link", "meta", "base",
    }
    _VOID = {"br", "hr", "img", "image", "input", "meta", "link", "source", "track"}
    _ATTRS = {
        "id", "aid", "class", "href", "src", "data-src", "xlink:href", "alt", "title",
        "width", "height", "style", "colspan", "rowspan", "type", "viewbox", "x", "y",
        "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "points", "d", "fill",
        "stroke", "stroke-width", "transform", "preserveaspectratio",
    }
    _URL_ATTRS = {"href", "src", "data-src", "xlink:href"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._drop: list[str] = []

    def _attrs(self, attrs) -> str:
        rendered = []
        for name, value in attrs:
            name = (name or "").lower()
            value = "" if value is None else str(value)
            if name not in self._ATTRS or name.startswith("on"):
                continue
            if name == "style":
                value = _safe_css(value)
                if not value.strip():
                    continue
            if name in self._URL_ATTRS:
                folded = value.strip().lower()
                if folded.startswith(("javascript:", "vbscript:", "data:text/html")):
                    continue
            rendered.append(f' {name}="{_esc_attr(value)}"')
        return "".join(rendered)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self._drop:
            if tag == self._drop[-1]:
                self._drop.append(tag)
            return
        if tag in self._DROP_CONTENT:
            self._drop.append(tag)
            return
        if tag not in self._ALLOWED:
            return
        self.out.append(f"<{tag}{self._attrs(attrs)}>")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self._drop or tag in self._DROP_CONTENT:
            return
        if tag in self._ALLOWED:
            self.out.append(f"<{tag}{self._attrs(attrs)}/>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._drop:
            if tag == self._drop[-1]:
                self._drop.pop()
            return
        if tag in self._ALLOWED and tag not in self._VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self._drop and data:
            self.out.append(_esc(data))


def _sanitize_html(text: str) -> str:
    parser = _SafeHtmlParser()
    parser.feed(text or "")
    parser.close()
    return "".join(parser.out)


# 内部链接：KF8 的正文是一条流，设备按「分块 + 块内偏移」定位，不认 #锚点
# （KPW3 实测：同文档 #anchor 也不跳）。Calibre 的 KF8 产物全是
# `kindle:pos:fid:XXXX:off:YYYYYYYYYY`：fid = 分块索引条目下标，
# off = 从该分块 ident（分块在流里的起始字节）算起的字节偏移。
_KF8_POS_RE = re.compile(
    r"""href\s*=\s*(["'])([^"']*)\1""", re.IGNORECASE,
)
_ANCHOR_ATTR_RE = re.compile(r"""\bid\s*=\s*["']([^"']+)["']""")


def _kindle_pos(value: int, width: int) -> str:
    """Kindle 的位置编码：base32（与 kindle:embed 同一套字母表），定宽补零。"""
    out = []
    for _ in range(width):
        out.append(_EMBED_DIGITS[value % 32])
        value //= 32
    return "".join(reversed(out))


def _pos_links(html: str, positions: dict[str, tuple[int, int]]) -> str:
    """把内部链接改写成 `kindle:pos:fid:<分块下标>:off:<块内字节偏移>`。

    positions 是 id → (分块下标, 从分块起点算起的 UTF-8 字节偏移)。
    找不到落点的链接原样保留（不给不存在的目标造假链接）。
    """

    def fix(match: re.Match) -> str:
        quote, href = match.group(1), match.group(2)
        low = href.lower()
        if low.startswith(("http:", "https:", "mailto:", "data:", "kindle:", "javascript:")):
            return match.group(0)
        frag = href.split("#", 1)[1] if "#" in href else ""
        entry = positions.get(frag)
        if not entry:
            return match.group(0)
        fid, off = entry
        return (
            f'href={quote}kindle:pos:fid:{_kindle_pos(fid, 4)}'
            f":off:{_kindle_pos(off, 10)}{quote}"
        )

    return _KF8_POS_RE.sub(fix, html)


def _chunk_pieces(body: str, wrapper: str) -> list[str]:
    """把一个文件的正文切成若干分块，并套上分块外壳。

    注释区（`<div class="notes">`）单独切一块：KPW3 实测，注码指向**同一分块**
    里的注文时设备完全不动作；指向另一个分块才会解析并弹出 Footnote。
    外壳 div 跨两块（第一块开头写开标签、最后一块结尾写闭标签），拼起来仍是
    合法的 DOM。
    """
    at = body.find('<div class="notes">')
    if at <= 0:
        return [f"{wrapper}{body}</div>\n"]
    return [f"{wrapper}{body[:at]}", f"{body[at:]}</div>\n"]


def _chunk_layout(bodies: list[str]) -> tuple[list[list[tuple[int, str]]], list[int]]:
    """算出全书的分块布局。

    返回 (每份文件的分块列表, 每份文件第一个分块的全局下标)。
    每份文件的分块列表元素是 (块内起始偏移, 块文本)。
    """
    per_file: list[list[tuple[int, str]]] = []
    first_index: list[int] = []
    cursor = 0
    for index, body in enumerate(bodies, start=1):
        wrapper = f'<div id="c{index}" aid="c{index}">'
        pieces = _chunk_pieces(body, wrapper)
        first_index.append(cursor)
        chunks: list[tuple[int, str]] = []
        offset = 0
        for piece in pieces:
            chunks.append((offset, piece))
            offset += len(piece.encode("utf-8"))
        per_file.append(chunks)
        cursor += len(pieces)
    return per_file, first_index


def _anchor_positions(bodies: list[str]) -> dict[str, tuple[int, int]]:
    """每个 id 的位置：id → (分块下标, 从该分块起点算起的 UTF-8 字节偏移)。

    偏移口径与 Calibre 一致（实测 4077 条 off 全部小于分块长度）。
    """
    layout, first_index = _chunk_layout(bodies)
    positions: dict[str, tuple[int, int]] = {}
    for file_index, chunks in enumerate(layout):
        for local, (_offset, piece) in enumerate(chunks):
            fid = first_index[file_index] + local
            for match in _ANCHOR_ATTR_RE.finditer(piece):
                start = piece.rfind("<", 0, match.start())
                if start < 0:
                    start = match.start()
                positions.setdefault(match.group(1), (fid, len(piece[:start].encode("utf-8"))))
    return positions


def _flatten_html(title: str, language: str, css_parts: list[str], docs: list[str]) -> str:
    """把多份 XHTML 正文拼成**一份** HTML 串流。

    为什么要拼成一份：MOBI7 没有骨架与分块两套索引，阅读器把整段文本当一份
    HTML 读，NCX 只能用「整段流里的偏移」定位，所以先拼平。KF8 那条路走
    `_kf8_stream`（骨架 + 分块），不用这里的拼平结果。

    为什么去掉各章自己的 `<?xml …?>` 与 `xmlns`：一份串流里只能有一个根，
    多个 XML 声明会让 Kindle 直接判成坏文件。

    返回 `(合并后的字符串, 每份文档在字符串里的起始下标)`。第二个值是 NCX 定位
    章节位置用的（调用方会再换算成 UTF-8 字节偏移）。
    """
    style = _safe_css("\n".join(css_parts))
    head = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{_esc_attr(language)}">\n'
        "<head><title>"
        + _esc(title)
        + "</title>"
        + ('<style type="text/css">' + style + "</style>" if style else "")
        + "</head>\n<body>\n"
    )
    parts: list[str] = [head]
    starts: list[int] = []
    cursor = len(head)
    for chunk in docs:
        # 去掉章节自带的 XML 声明（一份串流只允许一个）。
        text = chunk
        lowered = text.lower()
        decl = lowered.find("<?xml")
        if 0 <= decl <= 8:
            end = text.find("?>", decl)
            if end >= 0:
                text = text[end + 2:]
        piece = _sanitize_html(text).strip() + "\n"
        starts.append(cursor)
        parts.append(piece)
        cursor += len(piece)
    parts.append("</body>\n</html>\n")
    return "".join(parts), starts


def _mobi7_stream(data: _EpubData) -> tuple[bytes, list[int]]:
    """MOBI7：把各章拼成**一份** HTML，返回 (字节流, [每章起始字节偏移])。

    为什么要拼成一份：MOBI7 没有骨架/分块两套索引，阅读器把整段文本当一份
    HTML 读；NCX 只能用「整段流里的偏移」定位。

    样式表先过 `_strip_dead_urls`：MOBI7 不写任何资源记录，字体/图片的包内
    相对路径全是死链，留着只会让设备白找。
    """
    html, doc_starts = _flatten_html(
        data.title,
        data.language,
        [_strip_dead_urls(css.text) for css in data.css],
        data.docs,
    )
    return html.encode("utf-8"), _char_to_byte_offsets(html, doc_starts)


def _kf8_stream(
    data: _EpubData,
    *,
    image_map: dict[str, tuple[int, str]] | None = None,
    font_base: int | None = None,
) -> tuple[bytes, list[_Kf8Part]]:
    """KF8：把每份文档拆成「骨架 + 分块」，拼成一条文本流。

    为什么要拆：KF8 的阅读器先按骨架表切出每份文件的静态部分，再按分块表把
    正文插回骨架的指定位置 —— 这正是 NCX 的 `pos_fid`（分块下标 + 块内偏移）
    能精确定位章节的原因。整段拼平的话 `pos_fid` 无处可指，目录就退化成
    「按字节偏移猜位置」，中文偏移一错就跳到别的章。

    每章恰好一份骨架 + 一个分块：骨架是 `<?xml …>` 到 `<body>`（再补
    `</body></html>`），分块是这一章正文，外面包一个带 id 的 div 当锚点。

    每份文档里的 `<img>` 先改写成 `kindle:embed`（`image_map` 是
    ZIP 路径 → (资源编号, mime)）；资源区的顺序由 `build` 决定。
    `font_base` 是字体在资源区里的起始编号（图片数 + 缩略图数）。
    """
    image_map = image_map or {}
    if font_base is None:
        font_base = len(image_map)

    # 样式表里的字体 url() 要先换成 kindle:embed，否则 Kindle 找不到字体。
    # 编号要跳过排在前面的图片记录（len(image_map)），见 `_rewrite_font_urls`。
    style = _safe_css("\n".join(
        _kindle_body_css(_rewrite_font_urls(css.text, css.path, data.fonts, font_base))
        for css in data.css
    ))
    style_bytes = style.encode("utf-8")
    # CSS 走**独立 flow**（flow 1），骨架里只放一条 `kindle:flow:0001` 链接。
    # 为什么不内联：每份骨架都抄一遍样式表的话，13 章就多出 159 KB；而且
    # Calibre 只在「样式表所在的 flow」里把 kindle:embed 换回字体路径，
    # 内联的 @font-face 会被它当成「没被引用的字体」直接裁掉（实测）。
    style_link = (
        '<link rel="stylesheet" type="text/css" '
        'href="kindle:flow:0001?mime=text/css"/>'
        if style_bytes
        else ""
    )
    # 内部链接要写成 kindle:pos（分块下标 + 块内偏移），而偏移取决于最终位置，
    # 改写本身又会改变长度。先把同样会改长度的图片 src 换掉，再做两轮链接改写：
    # pos 串是定长的，第一轮之后位置就稳定了，第二轮按稳定位置重写原文。
    originals: list[str] = []
    for index, body in enumerate(data.docs, start=1):
        # 正文/封底页里的 <img> 换成 kindle:embed；封面页已在 _read_epub 里
        # 剔除，不会走到这里。
        base = data.doc_bases[index - 1] if index - 1 < len(data.doc_bases) else ""
        body = _sanitize_html(body).strip()
        originals.append(_rewrite_image_srcs(body, base, image_map))
    positions = _anchor_positions(originals)
    bodies = [_pos_links(body, positions) for body in originals]
    positions = _anchor_positions(bodies)
    bodies = [_pos_links(body, positions) for body in originals]

    out = bytearray()
    parts: list[_Kf8Part] = []
    layout, first_index = _chunk_layout(bodies)
    for index, _body in enumerate(bodies, start=1):
        # **每个骨架的 aid 必须唯一**：分块表的 CNCX 用它定位「这一块插哪」。
        # 第一版所有骨架都写 `<body aid="0000">`、分块表全指向同一个 aid，
        # Kindle 按「文件号 + aid」定位时就找不到正确的那一块（真机点目录卡死）。
        # 用与 kindle:embed 同一套 base32 字母表：固定 4 位、纯数字/大写。
        body_aid = _embed_code(index)
        title = data.title
        for label, doc_index in data.toc:
            if doc_index == index - 1:
                title = label
                break
        prefix = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{_esc_attr(data.language)}">'
            # `aid` 是 Kindle 的「分块插到这里」锚点：分块索引的 CNCX 写
            # `P-//*[@aid='XXXX']`，阅读器据此把正文塞进 body。
            f'<head><title>{_esc(title)}</title>{style_link}</head><body aid="{body_aid}">'
        ).encode()
        suffix = b"</body>\n</html>\n"
        skeleton = prefix + suffix
        skel_pos = len(out)
        out += skeleton
        chunks: list[tuple[int, int]] = []
        for _offset, piece in layout[index - 1]:
            raw = piece.encode("utf-8")
            chunks.append((len(out), len(raw)))
            out += raw
        parts.append(
            _Kf8Part(
                title=title,
                skel_pos=skel_pos,
                skel_len=len(skeleton),
                insert_pos=skel_pos + len(prefix),
                div_start=chunks[0][0],
                div_len=chunks[0][1],
                # 分块索引里那串 `P-//*[@aid='XXXX']` 指向骨架的 body；
                # 每段唯一的 aid 才让 Kindle 找得到自己那一块。
                aid=body_aid,
                chunks=chunks,
                chunk_offsets=[offset for offset, _ in layout[index - 1]],
            ),
        )
    body_bytes = len(out)
    out += style_bytes
    return bytes(out), parts, body_bytes


def _esc(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# ---------------------------------------------------------------------------
# 总装
# ---------------------------------------------------------------------------


def _wrap_kf8_errors(fn):
    """公开入口兜底：zip/XML/编码/struct 等底层异常一律翻成 Kf8Error。

    只接 Exception 分支，不碰 KeyboardInterrupt / SystemExit；已包装的 Kf8Error 原样放行。
    """
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Kf8Error:
            raise
        except (
            OSError, zipfile.BadZipFile, zlib.error, ET.ParseError, LookupError,
            struct.error, RuntimeError, EOFError, ValueError,
        ) as exc:
            raise Kf8Error(
                f"KF8 打包失败：内容损坏、编码不支持或写盘出错（{exc.__class__.__name__}：{exc}）",
            ) from exc
    return wrapped


@_wrap_kf8_errors
def build(
    epub_path: Path | str,
    out_path: Path | str,
    *,
    title: str | None = None,
    author: str | None = None,
    chapter_titles: list[str] | None = None,
    stamp: datetime | None = None,
    file_version: int = FILE_VERSION_KF8,
) -> Kf8Result:
    """把 EPUB 转成 KF8（AZW3）。

    参数：
      epub_path       输入 EPUB（只读打开，绝不修改）
      out_path        输出 AZW3；父目录不存在会建
      title / author  覆盖 EPUB 里的元数据（不给就用包里的）
      chapter_titles  目录标题列表；给了就按它生成 NCX，不给就按全书一份
      stamp           时间戳（测试用；不给就用当前时间）

    **失败一律抛 `Kf8Error`（人话）**：绝不静默产出半成品，也绝不退回 EPUB。
    """
    started = time.monotonic()
    src = Path(epub_path)
    dst = Path(out_path)
    if not src.is_file():
        raise Kf8Error(f"输入 EPUB 不存在：{src}")
    try:
        ensure_safe_target(dst, (src,))
    except WriteConflict as exc:
        raise Kf8Error(str(exc)) from exc

    data = _read_epub(src)
    use_title = (title or data.title or src.stem).strip() or src.stem
    use_author = (author or data.author or "").strip()
    use_lang = _safe_language(data.language or "zh-CN")
    moment = _palm_timestamp(stamp)
    unique_id = _unique_id(use_title)

    # 图片：**所有**图片原样进资源区（PNG/JPEG/GIF）；缩略图只由封面生成。
    # 只在 KF8 里写 —— MOBI7 那条这次不动（没验过的字段不猜着上）。
    image_records: list[bytes] = []
    thumb = b""
    image_map: dict[str, tuple[int, str]] = {}
    if file_version == FILE_VERSION_KF8 and data.images:
        image_records = [img.data for img in data.images]
        if data.images[0].is_cover:
            thumb = _make_thumb(data.images[0].data)
        image_map = {
            img.path: (i, img.media_type)
            for i, img in enumerate(data.images, start=1)
        }
    # 字体编号要跳过「图片 + 缩略图」：kindle:embed 的编号是资源区位置。
    font_base = len(image_records) + (1 if thumb else 0)

    if file_version == FILE_VERSION_KF8:
        stream, parts, body_bytes = _kf8_stream(
            data, image_map=image_map, font_base=font_base,
        )
        index_records, toc_spans = _kf8_indices(
            parts, data.toc, use_title, chapter_titles,
        )
        extra_flags = EXTRA_RECORD_DATA_FLAGS_KF8
    elif file_version == FILE_VERSION_MOBI7:
        stream, starts = _mobi7_stream(data)
        body_bytes = len(stream)
        index_records = _mobi7_indices(
            starts, len(stream), data.toc, use_title, chapter_titles,
        )
        toc_spans = []
        extra_flags = EXTRA_RECORD_DATA_FLAGS
    else:
        raise Kf8Error(f"不支持的 file_version：{file_version}（只能是 6 或 8）")

    if file_version == FILE_VERSION_KF8:
        # KF8 一律用「硬切 4096 + overlap + TBS」：记录数才等于
        # ceil(TextLength/RecordSize)，每条正文才正好 4096 —— Kindle 的
        # 位置映射依赖这两条。没有目录（toc_spans 空）时也写 multibyte 字节。
        text_records = _assemble_records(_split_text_kf8(stream), toc_spans)
    else:
        text_records = _split_text(stream)
    text_bytes = len(stream)
    text_count = len(text_records)
    # FDST 的分段：flow 0 = 正文，flow 1 = 样式表（有才写）。
    flows = [(0, body_bytes)]
    if len(stream) > body_bytes:
        flows.append((body_bytes, len(stream)))

    # ---- 先定记录数，才能算偏移 ----
    # 顺序（Calibre 与 leotaku/mobi 一致）：
    #   0  记录 0（头）
    #   1..N 文本记录
    #   索引记录（分块 → 骨架 → guide → NCX，各带自己的 CNCX）
    #   图片记录（封面、缩略图；KF8 才有）
    #   字体记录（KF8 才有；MOBI7 不支持内嵌字体）
    #   FDST（仅 KF8）/ FLIS / FCIS / EOF
    cursor = 1 + text_count
    offsets_of: dict[str, int] = {}
    for name, block in index_records:
        offsets_of[name] = cursor
        cursor += len(block)
    # `first_non_book` 指向索引区第一条；NCX 现在排在最后，不能再用它当索引起点。
    first_non_book = 1 + text_count
    ncx_index = offsets_of.get("ncx", first_non_book)

    # 图片（封面 / 封底 / 插图）在前，缩略图紧随图片，字体在后：
    # `kindle:embed` 的编号是资源区位置，正文引用的图片从 1 起。
    image_index = cursor
    cursor += len(image_records) + (1 if thumb else 0)

    # 字体：KF8 才有；MOBI7 的阅读器不支持内嵌字体，塞进去只是占体积。
    font_records = (
        [_font_record(font.data) for font in data.fonts]
        if file_version == FILE_VERSION_KF8
        else []
    )
    font_index = cursor
    cursor += len(font_records)

    fdst_index = cursor
    if file_version == FILE_VERSION_KF8:
        cursor += 1                     # FDST
    flis_index = cursor
    fcis_index = flis_index + 1
    eof_index = fcis_index + 1
    total_records = eof_index + 1

    first_resource = (
        image_index
        if (image_records or thumb)
        else (font_index if font_records else NONE_U32)
    )
    rec0 = _record0(
        text_bytes=text_bytes,
        text_record_count=text_count,
        title=use_title,
        author=use_author,
        language=use_lang,
        unique_id=unique_id,
        ncx_record=ncx_index,
        first_non_book=first_non_book,
        fdst_record=fdst_index if file_version == FILE_VERSION_KF8 else NONE_U32,
        fdst_count=len(flows) if file_version == FILE_VERSION_KF8 else 0,
        fcis_record=fcis_index,
        flis_record=flis_index,
        # 「第一个资源记录」指向资源区第一条：有图是封面，否则是第一条字体；
        # `kindle:embed` 的 1 号就是它。
        first_image_index=first_resource,
        has_fonts=bool(font_records),
        resource_count=(
            len(image_records) + (1 if thumb else 0) + len(font_records)
        ),
        # 封面永远是资源区第 0 条（图片排最前）；缩略图排在所有图片之后，
        # 所以它的下标 = 图片数。
        cover_offset=0 if image_records else None,
        thumb_offset=len(image_records) if thumb else None,
        extra_flags=extra_flags,
        # 116 = 起始阅读位置：第一个章节的 pos（Calibre 的样本就是 NCX 第 0 条）。
        start_reading=toc_spans[0][0] if toc_spans else None,
        div_record=offsets_of.get("div", NONE_U32),
        skel_record=offsets_of.get("skel", NONE_U32),
        guide_record=offsets_of.get("guide", NONE_U32),
        file_version=file_version,
    )

    records: list[bytes] = [rec0] + text_records
    for _, block in index_records:
        records.extend(block)
    records.extend(image_records)
    if thumb:
        records.append(thumb)
    records.extend(font_records)
    if file_version == FILE_VERSION_KF8:
        records.append(_fdst_record(flows))
    records += [
        FLIS_BYTES,
        _fcis_record(text_bytes),
        EOF_BYTES,
    ]
    if len(records) != total_records:
        raise Kf8Error(f"记录数对不上：算 {total_records}，实际 {len(records)}")

    # ---- 回填 FLIS / FCIS 的记录号 ----
    # 现在这三个记录号在拼头时就已经算出来了（见上面 ncx_*/fdst_* 变量），
    # 所以不再需要事后回填；_patch_record0 只留作「万一将来需要」的出口。
    records[0] = _patch_record0(
        records[0],
        fcis_record=fcis_index,
        flis_record=flis_index,
    )

    # ---- 算偏移 ----
    first_offset = PALMDB_HEADER_LEN + RECORD_ENTRY_LEN * len(records) + RECORD_TABLE_PAD
    offsets: list[int] = []
    cursor = first_offset
    for record in records:
        offsets.append(cursor)
        cursor += len(record)

    blob = bytearray()
    blob += _palmdb_header(_palm_name(use_title), len(records), moment)
    blob += _record_table(offsets)
    for record in records:
        blob += record
    if len(blob) != first_offset + sum(len(r) for r in records):
        raise Kf8Error("总装长度与偏移表对不上（内部错误）")

    # 统一安全写盘：随机临时名、提交前重验、原子替换；固定 .part 不再是入口。
    try:
        atomic_write(dst, bytes(blob), inputs=(src,))
    except (OSError, WriteConflict) as exc:
        raise Kf8Error(f"写不出 AZW3：{exc}") from exc

    return Kf8Result(
        path=dst,
        size_bytes=len(blob),
        seconds=time.monotonic() - started,
        record_count=len(records),
        text_records=text_count,
        chapters=data.chapters,
        fonts=len(font_records),
    )


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        try:
            return a.resolve() == b.resolve()
        except (OSError, ValueError):
            return False


def _unique_id(title: str) -> int:
    """MOBI 头的 unique ID。用书名算一个稳定的 31 位正整数（不用随机数，
    这样同一本书两次转换的头字段一致，排查时好比对）。
    """
    import hashlib

    digest = hashlib.sha1(title.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def _patch_record0(record0: bytes, *, fcis_record: int, flis_record: int) -> bytes:
    """把 FCIS / FLIS 的记录号回填进记录 0 的 MOBI 头（保险用）。

    为什么还留着：`_record0` 拼头时已经写对了这两个值；万一将来有哪条路径
    改了记录顺序，这里是最后一道保险。偏移按 Calibre writer 模板：
    FCIS 在 MOBI +184、FLIS 在 MOBI +192。
    """
    buf = bytearray(record0)
    mobi = PALMDOC_HEADER_LEN
    struct.pack_into(">I", buf, mobi + 184, fcis_record)
    struct.pack_into(">I", buf, mobi + 192, flis_record)
    return bytes(buf)


def _ncx_items(
    entries: list[tuple[int, int, str, int]],
    *,
    per_part: bool,
) -> tuple[list[tuple[str, list[int]]], list[str]]:
    """把目录条目编成 NCX 的 `(ident, 值列表)`，并给出 CNCX 字串表。

    `entries` 每项是 `(位置, 长度, 标题, 分块条目号)`；`per_part` 为真时（KF8）
    值里还要带 `pos_fid`（分块条目号 + 块内偏移），因为 KF8 的目录是按
    「第几个分块」定位的。
    """
    labels = [text for _, _, text, _ in entries]
    cncx_at = _cncx_offsets(labels)
    items: list[tuple[str, list[int]]] = []
    for index, ((pos, length, _, fid), cncx) in enumerate(zip(entries, cncx_at, strict=False)):
        if per_part:
            # KF8 的 ident 是**两位十六进制序号、大写**（Calibre 12 条的样本是
            # `00`..`0B`）。位置由 tag 1 给，ident 不是位置；也不是十进制 ——
            # 写成十进制时第 11、12 条变成 `10`、`11`，Kindle 按十六进制解析
            # 会越界，目录只剩前面几条（真机「只显示第 1 章」）。
            ident = f"{index:02X}"
            # 1 pos / 2 len / 3 noffs / 4 hlvl / 6 pos_fid
            # pos_fid[0] 必须是**分块索引条目号**，不是目录序号：目录第 0 条
            # 常常指向 spine 第 1 份（前面还有封面页），拿序号当分块号就错位一格。
            items.append((ident, [pos, length, cncx, 0, fid, 0]))
        else:
            # MOBI7 的 label 是层级编号（真样本 `00`、`01`…），位置由 tag 1 给。
            # 只有 1..4，没有分块表可指。
            items.append((f"{index:02d}", [pos, length, cncx, 0]))
    return items, labels


def _kf8_indices(
    parts: list[_Kf8Part],
    toc: list[tuple[str, int]],
    title: str,
    chapter_titles: list[str] | None,
) -> list[tuple[str, list[bytes]]]:
    """KF8 的四组索引：NCX、分块（div）、骨架、guide。

    顺序与指针都在这里定，`build` 只负责按名字排记录、把记录号写进 MOBI 头。
    """
    # ---- 目录条目 ----
    # 目录条目的 pos 用**分块起点**（与分块表 ident 同一口径）：设备按
    # 「pos_fid 的分块 + 块内偏移」定位，pos 与它对齐，两种跳转落到同一处。
    # 一份文件可能有多块（注释区单独一块），pos_fid 要指到它的**第一块**。
    first_chunk: list[int] = []
    running = 0
    for part in parts:
        first_chunk.append(running)
        running += len(part.chunks)
    if chapter_titles:
        picked = [
            (parts[i].div_start, parts[i].div_len, text, first_chunk[i])
            for i, text in enumerate(chapter_titles)
            if i < len(parts)
        ]
    else:
        picked = [
            (parts[doc].div_start, parts[doc].div_len, label, first_chunk[doc])
            for label, doc in toc
            if 0 <= doc < len(parts)
        ]
    if not picked:
        picked = [(parts[0].div_start, parts[0].div_len, title or "正文", 0)]

    ncx_items, ncx_labels = _ncx_items(picked, per_part=True)
    # 控制字节显式写 0x8F：TAGX 里声明了 21/22/23，但条目实际不带层级值。
    ncx_block = _index_group(
        ncx_items, NCX_TAGS_KF8, ncx_labels, control=NCX_CONTROL_KF8,
    )

    # ---- 分块（div）索引 ----
    aid_labels = [f"P-//*[@aid='{part.aid}']" for part in parts]
    aid_offsets = _cncx_offsets(aid_labels)
    div_items: list[tuple[str, list[int]]] = []
    global_index = 0
    for i, part in enumerate(parts):
        for local, (start, length) in enumerate(part.chunks):
            div_items.append((
                # ident 是**分块在流里的起始字节**（十进制）。Kindle 解析
                # `kindle:pos:fid:N:off:M` 时按「ident + M」定位，所以这里必须是
                # 分块内容的起点 —— 按 Calibre 的 KF8 产物逐条核对过。
                f"{start:010d}",
                [
                    aid_offsets[i],            # 2 noffs：这处分块对应的 aid 字串
                    i,                         # 3 文件号（第几份 XHTML）
                    global_index,              # 4 分块序号（全书连续）
                    part.chunk_offsets[local],  # 6 startpos：块在文件正文里的偏移
                    length,                    # 6 length
                ],
            ))
            global_index += 1
    # 分块索引的 CNCX 就放 aid 串（真样本这么放）。
    div_block = _index_group(div_items, DIV_TAGS, aid_labels)

    # ---- 骨架索引 ----
    # tag1 = 这份骨架下有几个分块（Calibre 的条目就是「文件 0 有 4 块」这样写），
    # tag6 = [同样的块数, 骨架起点]。
    skel_items = [
        (
            f"SKEL{i:010d}",
            [
                len(part.chunks), len(part.chunks),
                part.skel_pos, part.skel_len, part.skel_pos, part.skel_len,
            ],
        )
        for i, part in enumerate(parts)
    ]
    skel_block = _index_group(skel_items, SKEL_TAGS, control=SKEL_CONTROL)

    # ---- guide 索引（Kindle 的「跳转」菜单：正文 / 目录） ----
    # toc 的 tag6[0] 是「目录所在的分块条目号」（Calibre 写 60）；写 0 会让
    # 「跳转 → 目录」落到第一块。
    toc_fid = picked[0][3] if picked else 0
    guide_items = [
        ("text", [0, 0, 0]),
        ("toc", [_cncx_offsets(["正文", "目录"])[1], toc_fid, 0]),
    ]
    guide_block = _index_group(guide_items, GUIDE_TAGS, ["正文", "目录"])

    # 每章的 (pos, len)：TBS 的章节 strand 与 EXTH 116 都用它。
    spans = [(pos, length) for pos, length, _text, _fid in picked]

    # 顺序照 Calibre 与 leotaku/mobi：**分块表在最前**，NCX 在后。
    # `first_non_book` 指向索引区第一条；把 NCX 放第一条会让按固定顺序读索引
    # 的 Kindle 把 NCX 当分块表解析（真机「目录只显示第 1 章」的候选根因）。
    blocks = [
        ("div", div_block),
        ("skel", skel_block),
        ("guide", guide_block),
        ("ncx", ncx_block),
    ]
    return blocks, spans


def _mobi7_indices(
    starts: list[int],
    text_len: int,
    toc: list[tuple[str, int]],
    title: str,
    chapter_titles: list[str] | None,
) -> list[tuple[str, list[bytes]]]:
    """MOBI7 只有一套 NCX；它的标签是 1..4（照 Calibre 生成的 MOBI6 样本）。"""
    if chapter_titles:
        entries = [
            (starts[i], text)
            for i, text in enumerate(chapter_titles)
            if i < len(starts)
        ]
    else:
        entries = [
            (starts[doc], label) for label, doc in toc if 0 <= doc < len(starts)
        ]
    if not entries:
        entries = [(0, title or "正文")]
    picked = [
        (
            pos,
            (entries[i + 1][0] if i + 1 < len(entries) else text_len) - pos,
            label,
            0,      # MOBI7 没有分块表，第 4 项占位
        )
        for i, (pos, label) in enumerate(entries)
    ]
    items, labels = _ncx_items(picked, per_part=False)
    return [("ncx", _index_group(items, NCX_TAGS_MOBI7, labels))]


# ---------------------------------------------------------------------------
# 自检 / 解析（用例与排查用；写入侧不调用）
# ---------------------------------------------------------------------------


def parse_header(data: bytes) -> dict:
    """把一个 AZW3/KF8 的头部解析成字典。**只读**，给用例与排查用。

    为什么放在产品模块里而不是测试里：真机排查时要用它回答「这个文件到底
    写了什么」，放测试里就得复制一份，两处迟早漂。它也顺带成了
    「写入侧的字段对不对」的第一道镜子。

    **截断文件一律 `Kf8Error`**（B09）：`struct.unpack_from` 会抛 `struct.error`，
    那是库内部错误，不该穿透到界面。所有解析都在 `_parse_header_body` 里，
    这里统一收口。
    """
    try:
        return _parse_header_body(data)
    except Kf8Error:
        raise
    except (struct.error, IndexError) as exc:
        raise Kf8Error(
            f"文件结构被截断或不完整（{len(data)} 字节）：{exc}",
        ) from exc


def _parse_header_body(data: bytes) -> dict:
    if len(data) < PALMDB_HEADER_LEN:
        raise Kf8Error("文件太短，连 PalmDB 头都不够")

    def u16(off: int) -> int:
        return struct.unpack_from(">H", data, off)[0]

    def u32(off: int) -> int:
        return struct.unpack_from(">I", data, off)[0]

    name = data[0:32]
    num_records = u16(76)
    table_end = PALMDB_HEADER_LEN + RECORD_ENTRY_LEN * num_records + RECORD_TABLE_PAD
    if table_end > len(data):
        raise Kf8Error(
            f"记录表被截断：声明 {num_records} 条、需要 {table_end} 字节，"
            f"文件只有 {len(data)} 字节",
        )
    recs: list[dict] = []
    for i in range(num_records):
        base = PALMDB_HEADER_LEN + i * RECORD_ENTRY_LEN
        recs.append(
            {
                "offset": u32(base),
                "attribute": data[base + 4],
                "skip": data[base + 5],
                "uid": u16(base + 6),
            },
        )
    if not recs:
        raise Kf8Error("记录表是空的")
    first = recs[0]["offset"]
    expected_first = PALMDB_HEADER_LEN + RECORD_ENTRY_LEN * num_records + RECORD_TABLE_PAD
    r0_off = recs[0]["offset"]
    r0_end = recs[1]["offset"] if num_records > 1 else len(data)
    r0 = data[r0_off:r0_end]
    if len(r0) < PALMDOC_HEADER_LEN + MOBI_HEADER_LEN:
        raise Kf8Error("记录 0 太短")

    mobi = PALMDOC_HEADER_LEN
    if r0[mobi:mobi + 4] != MOBI_MAGIC:
        raise Kf8Error(f"记录 0 里没有 MOBI 魔数：{r0[mobi:mobi + 4]!r}")

    def m32(off: int) -> int:
        return struct.unpack_from(">I", r0, mobi + off)[0]

    def m16(off: int) -> int:
        return struct.unpack_from(">H", r0, mobi + off)[0]

    header_len = m32(4)
    full_name_offset = m32(68)
    full_name_length = m32(72)
    exth_flags = m32(112)
    exth_items: list[dict] = []
    if exth_flags & 0x40:
        exth_at = mobi + header_len
        if r0[exth_at:exth_at + 4] == b"EXTH":
            total = struct.unpack_from(">I", r0, exth_at + 4)[0]
            count = struct.unpack_from(">I", r0, exth_at + 8)[0]
            pos = exth_at + 12
            for _ in range(count):
                if pos + 8 > exth_at + total:
                    break
                kind = struct.unpack_from(">I", r0, pos)[0]
                length = struct.unpack_from(">I", r0, pos + 4)[0]
                if length < 8 or pos + length > exth_at + total:
                    break
                exth_items.append(
                    {"type": kind, "data": r0[pos + 8:pos + length].rstrip(b"\0")},
                )
                pos += length

    return {
        "name": name.rstrip(b"\0"),
        "num_records": num_records,
        "record_table": recs,
        "first_record_offset": first,
        "first_record_offset_expected": expected_first,
        "last_record_uid": u32(68),
        "type": data[60:64],
        "creator": data[64:68],
        "palmdoc": {
            "compression": struct.unpack_from(">H", r0, 0)[0],
            "text_length": struct.unpack_from(">I", r0, 4)[0],
            "text_record_count": struct.unpack_from(">H", r0, 8)[0],
            "record_size": struct.unpack_from(">H", r0, 10)[0],
        },
        "mobi": {
            "header_length": header_len,
            "mobi_type": m32(8),
            "text_encoding": m32(12),
            "unique_id": m32(16),
            "file_version": m32(20),
            "min_version": m32(88),
            "full_name_offset": full_name_offset,
            "full_name_length": full_name_length,
            "first_image_index": m32(92),
            "exth_flags": exth_flags,
            # MOBI7 的 +176 不是 FDST 指针，而是「首/末条正文记录」两个 u16；
            # 只有 KF8 才是 FDST 记录号 + 条数（Calibre writer 模板的注释）。
            "fdst_record": m32(176) if header_len >= MOBI_HEADER_LEN else NONE_U32,
            "fdst_count": m32(180) if header_len >= MOBI_HEADER_LEN else 0,
            "first_content_record": m16(176) if header_len < MOBI_HEADER_LEN else 0,
            "last_content_record": m16(178) if header_len < MOBI_HEADER_LEN else 0,
            "fcis_record": m32(184),
            "fcis_count": m32(188),
            "flis_record": m32(192),
            "flis_count": m32(196),
            # +226 是 u16（不是 u32）；第一版按 u32 读 +224，把高半字当成了 flags。
            "extra_data_flags": m16(226),
            # +228 = NCX 索引（两个版本都在这里）。
            "ncx_index": m32(228),
            # KF8 的四组索引（+232/+236/+240/+244）。MOBI7 没有，写 NONE。
            "chunk_index": m32(232) if header_len >= MOBI_HEADER_LEN else NONE_U32,
            "skeleton_index": m32(236) if header_len >= MOBI_HEADER_LEN else NONE_U32,
            "datp_index": m32(240) if header_len >= MOBI_HEADER_LEN else NONE_U32,
            "guide_index": m32(244) if header_len >= MOBI_HEADER_LEN else NONE_U32,
        },
        "exth": exth_items,
        "full_name": r0[full_name_offset:full_name_offset + full_name_length].decode(
            "utf-8", "replace",
        ),
        "mobi_header_bytes": header_len,
        "record0_bytes": len(r0),
    }


def parse_fonts(data: bytes) -> list[dict]:
    """把文件里的 FONT 记录解出来：`{record, usize, flags, dstart, xor_len,
    xor_start, data}`，`data` 是**解压、解混淆之后**的字体字节。

    给用例与真机排查用：光看「有 FONT 记录」不够，得能把它还原成字体字节，
    才算真的「字体进书里了」。
    """
    info = parse_header(data)
    recs = info["record_table"]
    out: list[dict] = []
    for index in range(len(recs)):
        start = recs[index]["offset"]
        end = recs[index + 1]["offset"] if index + 1 < len(recs) else len(data)
        raw = data[start:end]
        if raw[:4] != b"FONT":
            continue
        if len(raw) < FONT_HEADER_LEN:
            out.append({"record": index, "error": "记录太短"})
            continue
        usize, flags, dstart, xor_len, xor_start = struct.unpack_from(">IIIII", raw, 4)
        payload = raw[dstart:]
        if flags & 0b10 and xor_len:
            key = raw[xor_start:xor_start + xor_len]
            buf = bytearray(payload)
            for i in range(min(len(buf), xor_len and len(buf))):
                buf[i] ^= key[i % xor_len]
            payload = bytes(buf)
        if flags & FONT_FLAG_ZLIB:
            try:
                payload = zlib.decompress(payload)
            except zlib.error as exc:
                out.append({"record": index, "error": f"zlib 解不开：{exc}"})
                continue
        out.append(
            {
                "record": index,
                "usize": usize,
                "flags": flags,
                "dstart": dstart,
                "xor_len": xor_len,
                "xor_start": xor_start,
                "data": payload,
            },
        )
    return out


# ---------------------------------------------------------------------------
# 索引自检（用例与排查用）
# ---------------------------------------------------------------------------

_INDEX_FIELDS = (
    ["len", "nul1", "type", "gen", "start", "count", "code", "lng", "total", "ordt", "ligt", "nligt", "ncncx"]
    + [f"unknown{i}" for i in range(27)]
    + ["ocnt", "oentries", "ordt1", "ordt2", "tagx"]
)


def _entry_values(
    control: int, tags: list[tuple[int, int, int, int]], payload: bytes,
) -> list[int]:
    """按 TAGX 的标签表从条目载荷里取值（规则同 Calibre 的 `get_tag_map`）。

    控制字节按位表态，一个标签可能带「多套值」：控制位等于掩码时是一套，
    掩码只有一位时值个数 = 1；控制位小于掩码时，值个数 = 右移后的数。
    """
    values: list[int] = []
    pos = 0
    for _tag, nvals, mask, eof in tags:
        if eof:
            continue
        picked = control & mask
        if not picked:
            continue
        if picked == mask and mask.bit_count() > 1:
            nbytes, pos = decode_vwi(payload, pos)
            end = pos + nbytes
            while pos < end:
                value, pos = decode_vwi(payload, pos)
                values.append(value)
            continue
        if picked == mask:
            count = 1
        else:
            shift = (mask & -mask).bit_length() - 1
            count = picked >> shift
        for _ in range(count * nvals):
            value, pos = decode_vwi(payload, pos)
            values.append(value)
    return values


def parse_indices(data: bytes) -> dict:
    """把四组索引解出来：`{"ncx": …, "chunk": …, "skeleton": …, "guide": …}`。

    每组的形状：
      `record`（表头所在记录号）、`header`（INDX 头字段 + `entry_count`）、
      `entries`（每条的 `label` / `control` / `values`）、
      `tags`、`cncx_count`、`cncx`（偏移 → 字串）。

    这是给用例与真机排查用的**只读**接口：写错一个字段时，光看头字段看不出
    问题，得把条目解回来才知道。
    """
    info = parse_header(data)
    recs = info["record_table"]
    mobi = info["mobi"]

    def record_body(index: int) -> bytes:
        start = recs[index]["offset"]
        end = recs[index + 1]["offset"] if index + 1 < len(recs) else len(data)
        return data[start:end]

    def one(index: int) -> dict:
        if index in (NONE_U32, 0) or index >= len(recs):
            return {}
        head = record_body(index)
        if head[:4] != b"INDX":
            raise Kf8Error(f"记录 {index} 不是 INDX（{head[:4]!r}）")
        fields = dict(zip(_INDEX_FIELDS, struct.unpack_from(">45L", head, 4), strict=False))
        tagx_at = fields["tagx"]
        if not (0 < tagx_at < len(head)) or head[tagx_at:tagx_at + 4] != b"TAGX":
            tagx_at = head.find(b"TAGX", 4)
            if tagx_at < 0:
                raise Kf8Error(f"记录 {index} 里找不到 TAGX")
        first_tag, control_bytes = struct.unpack_from(">IL", head, tagx_at + 4)
        tags = [
            tuple(head[tagx_at + i:tagx_at + i + 4])
            for i in range(12, first_tag, 4)
        ]
        entries: list[dict] = []
        for k in range(fields["count"]):
            erec = record_body(index + 1 + k)
            efields = dict(zip(_INDEX_FIELDS, struct.unpack_from(">45L", erec, 4), strict=False))
            idxt = efields["start"]
            count = efields["count"]
            starts = [
                struct.unpack_from(">H", erec, idxt + 4 + 2 * j)[0]
                for j in range(count)
            ]
            starts.append(idxt)
            for j in range(count):
                entry = erec[starts[j]:starts[j + 1]]
                label_len = entry[0]
                label = entry[1:1 + label_len].decode("utf-8", "replace")
                control = entry[1 + label_len]
                payload = entry[2 + label_len:]
                entries.append(
                    {
                        "label": label,
                        "control": control,
                        "values": _entry_values(control, tags, payload),
                    },
                )
        cncx: dict[int, str] = {}
        for k in range(fields["ncncx"]):
            raw = record_body(index + fields["count"] + 1 + k)
            pos = 0
            while pos < len(raw):
                start = pos
                length, pos = decode_vwi(raw, pos)
                if length <= 0:
                    break
                text = raw[pos:pos + length].decode("utf-8", "replace")
                cncx[k * 0x10000 + start] = text
                pos += length
        return {
            "record": index,
            "header": {**fields, "entry_count": fields["total"]},
            "entries": entries,
            "tags": tags,
            "cncx_count": fields["ncncx"],
            "cncx": cncx,
            "control_bytes": control_bytes,
        }

    return {
        "ncx": one(mobi["ncx_index"]),
        "chunk": one(mobi["chunk_index"]),
        "skeleton": one(mobi["skeleton_index"]),
        "guide": one(mobi["guide_index"]),
    }
