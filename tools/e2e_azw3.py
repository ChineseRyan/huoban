"""端到端（真实书）：TXT → 清洗 → EPUB + AZW3 → 产物读回。

跑法：python -B tools/e2e_azw3.py
      可选 --book <TXT 路径>（默认用真实书样本；缺了退回合成书）

为什么要有这支：
  0.5.0 抽平台层会动 AZW3 的依赖路径（字体目录、启动器、中间态目录）。
  现在 `tools/e2e_ui.py` 的真 GUI 链路只查 `.epub`；`tests/test_kf8.py` 是
  单模块构造，不跑「真实书 → CLI → 落盘」这整段。这里补的是**产品产物**：
    1. 命令退出码 0；
    2. EPUB 与 AZW3 都真落盘、都不是 0 字节；
    3. JSON 报告的字节数 == 盘上实际大小（防「报成功但文件没写完」）；
    4. AZW3 用自己的解析器读回：NCX 条目数 == 报告的章节数；
    5. 敏感度自证：把 AZW3 截一半，读回必须失败——否则第 4 条是废的。

只读约定：真实书只读打开，前后都比 sha256；产物一律落临时目录。
不改 `huoban/`、`gui/`、`tests/` 下任何文件。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from huoban import kf8  # noqa: E402

SAMPLE = Path(r"D:\新建文件夹 (2)\用户提供的书\高尔基-童年.txt")
CHAPTERS = 12


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_synthetic_book(directory: Path) -> Path:
    """样本不在时用合成书：12 章，每章一句，够跑通全链路。"""
    lines = []
    for i in range(1, CHAPTERS + 1):
        lines.append(f"第{i}章 试读")
        lines.append("")
        lines.append(f"这是第 {i} 章的正文，用来跑通整条链路。")
        lines.append("")
    p = directory / "合成书.txt"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def _run_cli(book: Path, out_dir: Path) -> tuple[subprocess.CompletedProcess, dict]:
    epub = out_dir / (book.stem + ".epub")
    cmd = [
        sys.executable, "-B", "-m", "huoban", "epub", str(book),
        "-o", str(epub), "--azw3", "--json",
    ]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", timeout=600)
    payload: dict = {}
    if r.returncode == 0:
        try:
            payload = json.loads(r.stdout)
        except json.JSONDecodeError:
            pass
    return r, payload


def main() -> int:
    failed = 0
    total = 0

    def check(ok: bool, label: str, detail: str = "") -> None:
        nonlocal failed, total
        total += 1
        if ok:
            print(f"ok   {label}")
        else:
            failed += 1
            print(f"FAIL {label}" + (f"：{detail}" if detail else ""))

    with tempfile.TemporaryDirectory(prefix="huoban-e2e-azw3-") as td:
        tmp = Path(td)
        if SAMPLE.is_file():
            book = SAMPLE
            src_sha = _sha(book)
        else:
            book = _make_synthetic_book(tmp)
            src_sha = _sha(book)

        out_dir = tmp / "out"
        out_dir.mkdir()
        r, payload = _run_cli(book, out_dir)

        check(r.returncode == 0, "CLI 退出码 0",
              f"exit={r.returncode} stderr={r.stderr[-400:]}")
        if r.returncode != 0:
            print(f"\n{total - failed}/{total} passed")
            return 1

        epub = out_dir / (book.stem + ".epub")
        azw3 = out_dir / (book.stem + ".azw3")
        check(epub.is_file() and epub.stat().st_size > 0, "EPUB 落盘且非空",
              f"{epub}")
        check(azw3.is_file() and azw3.stat().st_size > 0, "AZW3 落盘且非空",
              f"{azw3}")

        if azw3.is_file():
            data = azw3.read_bytes()
            reported = int((payload.get("azw3") or {}).get("bytes") or 0)
            check(reported == len(data), "JSON 报告字节数 == 盘上大小",
                  f"报告 {reported}，实际 {len(data)}")

            try:
                ncx = kf8.parse_indices(data)["ncx"]
                entries = len(ncx["entries"])
                declared = int((payload.get("chapters") or 0))
                check(entries == declared,
                      "AZW3 NCX 条目数 == 报告章节数",
                      f"NCX {entries} 条，报告 {declared} 章")
            except Exception as e:  # noqa: BLE001 - 解析失败本身就是证据
                check(False, "AZW3 能被自己的解析器读回", repr(e))

            # 敏感度自证：截到 5% 后必须读不回。
            # 为什么是 5% 不是一半：NCX 索引区在文件前半段，截一半仍能解析，
            # 那样等于没验（实测：50% 还能读出 12 条）。
            broken = tmp / "broken.azw3"
            broken.write_bytes(data[: max(1024, len(data) // 20)])
            try:
                ncx_b = kf8.parse_indices(broken.read_bytes())["ncx"]
                bad_ok = len(ncx_b["entries"]) != declared
            except Exception:  # noqa: BLE001
                bad_ok = True
            check(bad_ok, "截断的 AZW3 读不回（断言是敏感的）")

        check(_sha(book) == src_sha, "输入原稿一个字节未动",
              f"{book}")

    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
