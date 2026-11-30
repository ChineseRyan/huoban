"""为发行构建显式取得三份字体，并校验 SHA256。

字体本体不入 git；源码运行仍可回退系统字体，但 build/gui.spec 会调用同一份
资产清单，缺一份就拒绝构建。下载缓存留在 backups/，不删除。
"""

from __future__ import annotations

import hashlib
import shutil
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NOTO_URL = (
    "https://gh-proxy.com/https://github.com/notofonts/noto-cjk/releases/download/"
    "Serif2.003/09_NotoSerifCJKsc.zip"
)
NOTO_SHA256 = "2A2EAE2628DF83556C54018C41E20FA532C1B862C5256AE8B3F23FEB918D12CA"

HANA_URL = (
    "https://gh-proxy.com/https://github.com/ChineseRyan/huoban/releases/download/"
    "v0.4.1/huoban-0.4.1-win64.zip"
)
HANA_SHA256 = "CFEC2D1577F15B4BB9FBEAB956B03D3FC6317EE97DA3AB1515889CB5CE4FD46E"

LXGW_URL = (
    "https://gh-proxy.com/https://github.com/lxgw/LxgwWenKai/releases/download/"
    "v1.530/LXGWWenKai-Regular.ttf"
)
LXGW_SHA256 = "2D73EEA94AD808999D90C0000C239A84A33B09D4BC6AB6C5B8BBF1EDA8A7FC8B"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def _download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "huoban-release-build"})
    with urllib.request.urlopen(request, timeout=300) as response, target.open("wb") as fh:
        shutil.copyfileobj(response, fh)


def _from_zip(archive_path: Path, member_name: str) -> bytes:
    with zipfile.ZipFile(archive_path) as archive:
        name = next(
            (
                name
                for name in archive.namelist()
                if name == member_name or name.endswith("/" + member_name)
            ),
            None,
        )
        if name is None:
            raise RuntimeError(f"{archive_path.name} 里没有 {member_name}")
        return archive.read(name)


def _ensure(name: str, expected: str, producer) -> None:
    target = ROOT / "fonts" / name
    if target.is_file() and _sha256(target) == expected:
        print(f"已有且校验通过：{name}")
        return
    cache = ROOT / "backups" / ("font-download-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    cache.mkdir(parents=True, exist_ok=True)
    data = producer(cache)
    actual = hashlib.sha256(data).hexdigest().upper()
    if actual != expected:
        raise SystemExit(f"{name} SHA256 不符：期望 {expected}，实际 {actual}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    print(f"已取得并校验：{name}（{len(data)} 字节）")


def main() -> int:
    _ensure(
        "NotoSerifCJKsc-Regular.otf",
        NOTO_SHA256,
        lambda cache: _from_zip(
            _fetch(NOTO_URL, cache / "09_NotoSerifCJKsc.zip"),
            "NotoSerifCJKsc-Regular.otf",
        ),
    )
    _ensure(
        "HanaMinB.otf",
        HANA_SHA256,
        lambda cache: _from_zip(
            _fetch(HANA_URL, cache / "huoban-0.4.1-win64.zip"),
            "huoban/_internal/fonts/HanaMinB.otf",
        ),
    )
    _ensure(
        "LXGWWenKai-Regular.ttf",
        LXGW_SHA256,
        lambda cache: _fetch(LXGW_URL, cache / "LXGWWenKai-Regular.ttf").read_bytes(),
    )
    return 0


def _fetch(url: str, target: Path) -> Path:
    _download(url, target)
    return target


if __name__ == "__main__":
    raise SystemExit(main())
