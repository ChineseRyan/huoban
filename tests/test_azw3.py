"""azw3 模块的用例：自研 KF8 写入器（不依赖外部 Calibre）。

2026-11-28 起 `huoban/azw3.py` 不再调用 `ebook-convert`，而是走
`huoban/kf8.py`。这里的用例只钉这一层薄壳的契约：

1. `available()` 恒可用（AZW3 是内置能力）；
2. `convert()` 产出能被 `kf8.parse_header` 读出的 KF8；
3. 输入/输出校验与失败一律抛 `Azw3Error`（不漏 `Kf8Error`）；
4. 源码里不许再出现子进程/`ebook-convert`（防回退到 Calibre 委派）。

**不比对 AZW3 字节**：它不可复现（时间戳），比对字节会得到一条永远红的用例。
要比对确定性请去 tests/test_epub.py。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from huoban import (
    azw3,  # noqa: E402
    kf8,  # noqa: E402
)
from huoban.clean import clean_bytes  # noqa: E402
from huoban.epub import write_epub  # noqa: E402


def _tmpdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="t2e_azw3_"))


def _make_epub(dirpath: Path) -> Path:
    """造一本两章的迷你 EPUB —— 不碰任何真实书籍。"""
    text = (
        "第一章　启程\n\n正文一段，写得像模像样。\n\n"
        "第二章　归途\n\n最后一段，也带句号。\n"
    )
    result = clean_bytes(text.encode("utf-8"), source="azw3test.txt")
    out = dirpath / "book.epub"
    write_epub(result.book, out, title="用例书", author="某人", language="zh-CN")
    return out


def case_available_is_always_available():
    """AZW3 是内置能力：`available()` 不再探测外部程序，恒返回非空。"""
    got = azw3.available()
    assert got is not None and got != "", f"available() 返回 {got!r}"
    assert isinstance(got, str), got


def case_convert_produces_a_readable_kf8():
    """convert() 产出的文件是合法 KF8：头能解析、有文本记录与索引指针。"""
    tmp = _tmpdir()
    src = _make_epub(tmp)
    dst = tmp / "book.azw3"
    result = azw3.convert(src, dst)
    assert dst.is_file(), "产物没出现"
    assert result.path == dst, (result.path, dst)
    assert result.size_bytes == dst.stat().st_size, (result.size_bytes, dst.stat().st_size)
    assert result.seconds >= 0, result.seconds
    info = kf8.parse_header(dst.read_bytes())
    assert info["mobi"]["file_version"] == 8, info["mobi"]["file_version"]
    assert info["palmdoc"]["text_record_count"] > 0, info["palmdoc"]
    assert info["mobi"]["ncx_index"] not in (0, kf8.NONE_U32), info["mobi"]


def case_convert_creates_the_parent_directory():
    """输出目录不存在时自动建（与旧实现同一条契约）。"""
    tmp = _tmpdir()
    src = _make_epub(tmp)
    dst = tmp / "deep" / "nested" / "book.azw3"
    azw3.convert(src, dst)
    assert dst.is_file(), "没有建出父目录"


def case_convert_refuses_missing_input():
    """输入不存在 → Azw3Error（人话），不是 FileNotFoundError。"""
    tmp = _tmpdir()
    try:
        azw3.convert(tmp / "不存在.epub", tmp / "out.azw3")
    except azw3.Azw3Error as exc:
        assert "不存在" in str(exc), str(exc)
    else:
        raise AssertionError("输入不存在却成功了")


def case_convert_refuses_overwriting_the_input():
    """输出与输入是同一个文件 → 拒绝（铁律：永不改输入）。"""
    tmp = _tmpdir()
    src = _make_epub(tmp)
    try:
        azw3.convert(src, src)
    except azw3.Azw3Error as exc:
        assert "相同" in str(exc), str(exc)
    else:
        raise AssertionError("覆盖了输入文件")


def case_convert_wraps_kf8_errors():
    """坏 EPUB（不是 ZIP）→ Azw3Error，不许把 Kf8Error 漏给调用方。"""
    tmp = _tmpdir()
    bad = tmp / "假的.epub"
    bad.write_text("这不是 zip", encoding="utf-8")
    try:
        azw3.convert(bad, tmp / "out.azw3")
    except azw3.Azw3Error:
        pass
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"漏出了别的异常：{type(exc).__name__}: {exc}") from exc
    else:
        raise AssertionError("坏输入却成功了")


def case_convert_wraps_corrupt_member_data():
    """R3-05：ZIP 成员数据 CRC 被破坏 → Azw3Error，不许漏 BadZipFile。

    `zipfile` 打开包时不校验成员；真正 `zf.read()` 到坏条目才抛 `BadZipFile`。
    那一层在 `_read_epub` 的中段，原实现只包了「打开」这一步，`BadZipFile` 会
    一路漏出 `convert()`，违背该模块「失败一律 `Azw3Error`」的契约。
    """
    import zipfile

    tmp = _tmpdir()
    src = tmp / "坏CRC.epub"
    chapter = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head>'
        "<body><h1>第一章</h1><p>正文一段。</p></body></html>"
    )
    with zipfile.ZipFile(src, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0"'
            ' xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf"'
            ' media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>坏 CRC</dc:title></metadata><manifest>"
            '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest><spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr("OEBPS/c1.xhtml", chapter)

    # 只改正文条目的数据字节，不动 central directory：ZIP 结构仍然可打开，
    # 只有读到这个成员时 CRC 对不上（正是要模拟的「包里某章坏了」）。
    with zipfile.ZipFile(src) as zf:
        info = zf.getinfo("OEBPS/c1.xhtml")
    data = bytearray(src.read_bytes())
    start = (
        info.header_offset
        + 30
        + len(info.filename.encode("utf-8"))
        + len(info.extra)
    )
    data[start + 5] ^= 0xFF
    src.write_bytes(data)

    try:
        azw3.convert(src, tmp / "out.azw3")
    except azw3.Azw3Error as exc:
        assert str(exc).strip(), "Azw3Error 没带人话"
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(
            f"漏出了别的异常：{type(exc).__name__}: {exc}",
        ) from exc
    else:
        raise AssertionError("坏 CRC 的包却转换成功了")


def case_module_no_longer_shells_out_to_calibre():
    """子进程不可用、旧 Calibre 环境变量还在时，转换仍成功（防回退到委派）。

    原断言守的是「代码里没有子进程 / Calibre 环境变量」。改成行为：
    把 `subprocess.Popen/run` 换成一律失败，并把 `HUOBAN_EBOOK_CONVERT`
    指向不存在的程序；`convert()` 仍须产出可被 `kf8.parse_header` 读出的
    KF8 v8。谁把委派逻辑加回来，子进程调用会先炸，这条立即红。
    """
    import os
    import subprocess

    tmp = _tmpdir()
    src = _make_epub(tmp)
    dst = tmp / "book.azw3"

    def refuse(*_args, **_kwargs):
        raise AssertionError("convert() 试图起子进程（Calibre 委派回退）")

    saved = (subprocess.Popen, subprocess.run, os.environ.get("HUOBAN_EBOOK_CONVERT"))
    subprocess.Popen = refuse
    subprocess.run = refuse
    os.environ["HUOBAN_EBOOK_CONVERT"] = str(tmp / "missing-ebook-convert")
    try:
        azw3.convert(src, dst)
    finally:
        subprocess.Popen, subprocess.run = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("HUOBAN_EBOOK_CONVERT", None)
        else:
            os.environ["HUOBAN_EBOOK_CONVERT"] = saved[2]

    assert dst.is_file(), "产物没出现"
    info = kf8.parse_header(dst.read_bytes())
    assert info["mobi"]["file_version"] == 8, info["mobi"]["file_version"]


# ---------------------------------------------------------------------------

def case_convert_wraps_lookup_and_zip_runtime_errors():
    """OPF 未知编码 / 底层结构错误：convert 一律抛 Azw3Error，不漏 LookupError/struct.error。"""
    import struct
    import zipfile

    tmp = _tmpdir()
    src = _make_epub(tmp)
    with zipfile.ZipFile(src) as zf:
        items = [(info.filename, zf.read(info.filename)) for info in zf.infolist()]
    with zipfile.ZipFile(src, "w") as zf:
        for name, data in items:
            if name == "OEBPS/content.opf":
                data = data.replace(b'encoding="UTF-8"', b'encoding="x-nonexistent"', 1)
            zf.writestr(name, data)
    try:
        azw3.convert(src, tmp / "out1.azw3")
    except azw3.Azw3Error:
        pass
    else:
        raise AssertionError("未知编码 OPF 未转成 Azw3Error")

    real_build = kf8.build
    for err in (struct.error("bad struct"), LookupError("unknown encoding x")):
        def raise_err(*_a, _e=err, **_k):
            raise _e
        kf8.build = raise_err
        try:
            try:
                azw3.convert(_make_epub(tmp), tmp / "out2.azw3")
            except azw3.Azw3Error:
                pass
            except Exception as exc:
                raise AssertionError(f"漏出 {type(exc).__name__}: {exc}") from exc
            else:
                raise AssertionError(f"{type(err).__name__} 未转成 Azw3Error")
        finally:
            kf8.build = real_build


_CASES = [
    case_available_is_always_available,
    case_convert_produces_a_readable_kf8,
    case_convert_creates_the_parent_directory,
    case_convert_refuses_missing_input,
    case_convert_refuses_overwriting_the_input,
    case_convert_wraps_kf8_errors,
    case_convert_wraps_corrupt_member_data,
    case_module_no_longer_shells_out_to_calibre,
    case_convert_wraps_lookup_and_zip_runtime_errors,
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
