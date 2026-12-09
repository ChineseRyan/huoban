# -*- coding: utf-8 -*-
"""`huoban.clean.clean_*` 的轻量指纹（#W184，0.5.0 拆解前先立锚）。

**只读**：不写样本、不改 `huoban/clean.py`、不存整本正文/整本 EPUB。
指纹字段（条目定稿）：
  - `chapters`：章节数（`book.chapters`）
  - `title_list_hash`：标题列表哈希（sha256，按章序、ensure_ascii=False）
  - `ad_dropped`：删广告行数（`report.dropped_lines` 中 kind=="ad" 且未 protected）
  - `merged_fragments`：合并碎行数（`CleanResult.merges` 条数）
  - `total_chars`：正文总字数（章 + front_matter + tail_matter 的 Paragraph.text 去空白后长度和）
"""
from __future__ import annotations

import hashlib
import json

FINGERPRINT_KEYS = ["chapters", "title_list_hash", "ad_dropped", "merged_fragments", "total_chars"]


def _title_hash(titles: list[str]) -> str:
    payload = json.dumps(titles, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _body_chars(book) -> int:
    total = 0

    def add(paras):
        nonlocal total
        for p in paras or []:
            t = getattr(p, "text", "") or ""
            total += len(t.strip())

    add(getattr(book, "front_matter", []))
    for ch in getattr(book, "chapters", []) or []:
        add(getattr(ch, "paragraphs", []))
    add(getattr(book, "tail_matter", []))
    return total


def fingerprint(result) -> dict:
    """从 `CleanResult` 算指纹。"""
    book = result.book
    report = result.report or {}
    dropped = report.get("dropped_lines") or []
    ad_dropped = sum(
        1 for d in dropped
        if isinstance(d, dict) and d.get("kind") == "ad" and not d.get("protected")
    )
    titles = [(ch.title or "") for ch in (book.chapters or [])]
    return {
        "chapters": len(book.chapters or []),
        "title_list_hash": _title_hash(titles),
        "ad_dropped": ad_dropped,
        "merged_fragments": len(result.merges or []),
        "total_chars": _body_chars(book),
    }
