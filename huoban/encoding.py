"""编码探测。

为什么不能用 try/except 判编码：GB18030 是双字节超集，几乎任意字节序列都能"成功"
解码。所以判定不能靠"能不能解"，只能靠"解出来的文本像不像中文"。
常用汉字占比是最可靠的判据：编码猜错时解出来看着也是汉字，但绝大多数是生僻字或错字。
"""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass

COMMON_CHARS = frozenset(
    "的一是了我不人在他有这上们来到时大地为子中你说生国年着就那和要她出也得里后自以会家"
    "可下而过天去能对小多然于心学么之都好看起发当没成只如事把还用第样道想作种开美总从无"
    "情己面最女但现前些所同日手又行意动方期它头经长儿回位分爱老因很给名法间斯知世什两次"
    "使身者被高已亲其进此话常与活正感见明问力理点业外将干都还个那",
)
# 繁体常用字只参与“同分候选”的可靠性比较，不改变简体候选的语义。
TRAD_COMMON_CHARS = frozenset("愛臺灣繁體中文測試讀書寫說話們來時為說國會學發現後過這對應將實現與產業發展")

# utf-16-le/be 放在池尾，不是随便排的：
# 1) 判据只用常用字占比，不用"能不能严格解码"。任意偶数字节的流按 UTF-16LE
#    几乎总能严格解码成功（一本 GB18030 的书也是），strict_ok 在这里没有区分力；
#    真 UTF-16LE 的书按 gb18030 解出来同样是汉字（错字）且常常严格成功，
#    唯一能把它分开的是解出来像不像"常用"中文。
# 2) 分数打平时 sort 是稳定的，池尾意味着纯 ASCII（三种解法都 0 分）仍选 utf-8，
#    不会把英文/数字书抢给 utf-16-le。LE 在 BE 之前：中文乱码场景 BE 几乎不出现。
_CANDIDATES = ("utf-8-sig", "utf-8", "gb18030", "big5", "utf-16-le", "utf-16-be")

# BOM 顺序有意义：UTF-32 的 BOM 以 UTF-16 的 BOM 开头，必须先匹长的。
_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)

# 只靠"解出来像不像中文"分不出 UTF-16：双字节文本按 gb18030 解出来也全是
# 汉字（错字），分数甚至更高。这类编码**只能靠 BOM 认**，一旦 BOM 命中就
# 直接采信，不再参与打分排序 —— 否则一本 UTF-16 的书会按 gb18030 解成满篇
# 乱码，章节一个都切不出来，而报告里只会写"编码 gb18030，置信度 -0.296"。
_BOM_DECISIVE = ("utf-16", "utf-32")


_XML_ENC = re.compile(r"""encoding\s*=\s*["']([\w.+-]+)["']""")


def decode_markup(raw: bytes) -> str:
    """按 BOM / XML 声明解开一份 XML 或 XHTML 字节。

    能装进 EPUB 的 XHTML 不只 UTF-8 一种：UTF-16（BOM 开头）和带
    `<?xml encoding=...?>` 的文档都合法。一律按 UTF-8 `replace` 解，会把
    UTF-16 的每个字符拆成「字 + NUL」——正文成了乱码，连 `<body>` 都找不到。

    三步，都认不出来就按 UTF-8 replace（不抛）：BOM → XML 声明 → 默认。
    与 TXT 那条路的 `detect()` 分开：标记语言有自述编码，不需要靠常用字占比猜。
    """
    for bom, enc in _BOMS:
        if raw.startswith(bom):
            # utf-16 / utf-32 / utf-8-sig 的解码器自己吃 BOM，不要再剥一次。
            return raw.decode(enc, "replace")
    head = raw[:256].decode("ascii", "ignore").lower()
    match = _XML_ENC.search(head)
    if match:
        try:
            return raw.decode(match.group(1), "replace")
        except LookupError:
            pass
    return raw.decode("utf-8", "replace")


@dataclass
class Candidate:
    encoding: str
    score: float
    cjk_ratio: float
    common_ratio: float
    replacement_ratio: float
    strict_ok: bool
    note: str = ""
    tie_evidence: float = 0.0

    def as_dict(self) -> dict:
        return {
            "encoding": self.encoding,
            "score": round(self.score, 4),
            "cjk_ratio": round(self.cjk_ratio, 4),
            "common_ratio": round(self.common_ratio, 4),
            "replacement_ratio": round(self.replacement_ratio, 4),
            "strict_ok": self.strict_ok,
            "note": self.note,
        }


_SCORE_TABLE: dict[int, str | None] | None = None


def _score_table() -> dict[int, str | None]:
    """懒加载编码打分分类表（首次 _score_text/detect 时构建一次并缓存）。

    不在模块 import 顶层建表，避免拖慢网页端 Worker 启动；内部分类用
    \x01-\x04 四个哨兵，并把原文里的同码位控制符映射为删除，避免正文出现
    ASCII 的 C/K/R/F 等字符时被误算进分类计数（与原逐字符口径严格一致）。
    """
    global _SCORE_TABLE
    if _SCORE_TABLE is not None:
        return _SCORE_TABLE
    t: dict[int, str | None] = {}
    for cp in range(0x4E00, 0xA000):   # 基本区（COMMON_CHARS 都在其中）
        t[cp] = "\x02"
    for cp in range(0x3400, 0x4DC0):   # 扩展 A
        t[cp] = "\x03"
    for cp in range(0xE000, 0xF900):   # 私用区
        t[cp] = "\x03"
    for ch in COMMON_CHARS:
        o = ord(ch)
        if 0x4E00 <= o <= 0x9FFF:
            t[o] = "\x01"
    t[0xFFFD] = "\x04"
    for sentinel in ("\x01", "\x02", "\x03", "\x04"):
        t[ord(sentinel)] = None
    _SCORE_TABLE = t
    return t


def _score_text(text: str) -> tuple[float, float, float, float]:
    n = max(len(text), 1)
    t = text.translate(_score_table())
    common = t.count("\x01")
    cjk = common + t.count("\x02")
    rare = t.count("\x03")
    repl = t.count("\x04")
    cjk_ratio = cjk / n
    common_ratio = common / cjk if cjk else 0.0
    replacement_ratio = repl / n
    rare_ratio = rare / n
    score = common_ratio - 4.0 * replacement_ratio - 2.0 * rare_ratio
    return score, cjk_ratio, common_ratio, replacement_ratio


def _looks_like_garbage(common_ratio: float, cjk_ratio: float) -> bool:
    """BOM 分支专用：解出来的东西像不像"根本不是中文文本"。

    只看常用字占比 —— 它是唯一能拉开两个数量级的量。
    BOM 分支不参与打分排名（BOM 是文件自己的声明，比启发式可靠），
    所以这里要判断的不是"该选哪个编码"，而是"这个文件到底是不是文本"。

    实测标定（都是 backups/corpus-20261025/ 下的样本）：
    - 真实 UTF-16 有 BOM 的中文书 16 本：common_ratio 最低 0.473；
    - 真中文 utf16le 被截断 1/3/5 字节：common_ratio 0.458（replacement 极低）；
    - 伪 BOM + 随机二进制：common_ratio 0.005~0.007；
    - 伪 BOM + 能严格解码的可用码位：common_ratio 0.005（strict_ok，最阴的一种）。
    真书与垃圾之间有 3 倍以上余量，取 0.15 落在空档里。

    cjk_ratio == 0 的情形（整篇没有中日韩字符）不归这条管：那可能是
    一本英文书，轮不到我们判它是垃圾。
    """
    return cjk_ratio > 0.0 and common_ratio < 0.15


def _sample(raw: bytes, sample_bytes: int) -> bytes:
    """头尾各取一半：有限窗口也必须看到全文末尾的非 ASCII 内容。"""
    if len(raw) <= sample_bytes:
        return raw
    window = max(1024, sample_bytes // 2)
    window -= window % 2
    return raw[:window] + raw[-window:]


def _strict_full(raw: bytes, encoding: str) -> bool:
    try:
        decoder = codecs.getincrementaldecoder(encoding)("strict")
    except LookupError:
        return False
    try:
        for start in range(0, len(raw), 1024 * 1024):
            decoder.decode(raw[start:start + 1024 * 1024], final=False)
        decoder.decode(b"", final=True)
        return True
    except UnicodeDecodeError:
        return False


def _utf16_structure(raw: bytes, encoding: str) -> float:
    """无中文可打分时，用 NUL 位分布与可打印字符结构识别 UTF-16。"""
    if encoding not in ("utf-16-le", "utf-16-be") or len(raw) < 4:
        return 0.0
    sample = raw[:65536]
    sample = sample[:len(sample) - len(sample) % 2]
    nul_side = 1 if encoding == "utf-16-le" else 0
    units = len(sample) // 2
    if not units:
        return 0.0
    expected = sum(1 for i in range(0, len(sample), 2) if sample[i + nul_side] == 0)
    other = sum(1 for i in range(0, len(sample), 2) if sample[i + 1 - nul_side] == 0)
    if expected / units < 0.35 or other / units > 0.05:
        return 0.0
    try:
        text = sample.decode(encoding)
    except UnicodeDecodeError:
        return 0.0
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\t\r\n")
    if printable / max(len(text), 1) < 0.95:
        return 0.0
    return 0.75


def detect(raw: bytes, sample_bytes: int = 4_000_000) -> list[Candidate]:
    """返回按可信度降序排列的编码候选；严格判定覆盖全文，评分覆盖头尾。"""
    sample = _sample(raw, sample_bytes)
    bom_encoding = None
    for bom, enc in _BOMS:
        if sample.startswith(bom):
            bom_encoding = enc
            break

    if bom_encoding in _BOM_DECISIVE:
        strict_ok = _strict_full(raw, bom_encoding)
        try:
            text = sample.decode(bom_encoding, errors="replace")
        except LookupError:
            text = ""
        score, cjk_ratio, common_ratio, replacement_ratio = _score_text(text)
        note = "检出 BOM，按 BOM 指定的编码解码"
        if not strict_ok:
            note += "；全文严格解码失败，按替换字符评分"
        if cjk_ratio == 0.0:
            note += "；无中日韩字符，疑似非中文文本"
        elif _looks_like_garbage(common_ratio, cjk_ratio):
            note += "；常用字占比极低，疑似乱码或非文本文件"
        return [Candidate(bom_encoding, score + 0.5, cjk_ratio, common_ratio,
                          replacement_ratio, strict_ok, note)]

    out: list[Candidate] = []
    for enc in _CANDIDATES:
        if enc == "utf-8-sig" and bom_encoding != "utf-8-sig":
            continue
        strict_ok = _strict_full(raw, enc)
        try:
            text = sample.decode(enc, errors="replace")
        except LookupError:
            continue
        score, cjk_ratio, common_ratio, replacement_ratio = _score_text(text)
        score += _utf16_structure(raw, enc)
        if enc == "utf-8" and raw.isascii() and b"\x00" not in raw:
            score += 1.0  # 纯 ASCII 的 utf-8 是事实，不让随机 UTF-16 汉字抢走
        note = "" if strict_ok else "全文严格解码失败，按替换字符评分"
        if bom_encoding == enc:
            score += 0.5
            note = (note + " 检出 BOM").strip()
        if cjk_ratio == 0.0:
            note = (note + " 无中日韩字符，疑似非中文文本").strip()
        tie_evidence = sum(1 for ch in text if ch in TRAD_COMMON_CHARS) / max(len(text), 1)
        out.append(Candidate(enc, score, cjk_ratio, common_ratio,
                             replacement_ratio, strict_ok, note, tie_evidence))

    # 同分时依次看全文严格可解、常用字占比、CJK 占比；只有这些全相同才保留
    # 候选池顺序（纯 ASCII 的 utf-8 优先），不再让 Big5/GB18030 靠顺序决胜。
    out.sort(key=lambda c: (c.score, c.strict_ok, c.tie_evidence, c.common_ratio, c.cjk_ratio), reverse=True)
    top = out[0] if out else None
    if top is not None and top.score < 0.0 and all(not cand.strict_ok for cand in out):
        top.note = (top.note + " 所有编码候选都严格解码失败，判定为解码失败，文本可能损坏").strip()
    return out


def best(raw: bytes) -> Candidate:
    return detect(raw)[0]


def decode(raw: bytes, encoding: str | None = None) -> str:
    if encoding is None:
        encoding = best(raw).encoding
    try:
        return raw.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return raw.decode(encoding, errors="replace")
