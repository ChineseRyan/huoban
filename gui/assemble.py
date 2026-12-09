"""Assemble the single-file GUI from editable sources, using only the standard library."""

from __future__ import annotations

import argparse
import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUI_DIR = ROOT / "gui"
SRC_DIR = GUI_DIR / "src"
UI_HTML = GUI_DIR / "ui.html"

CSS_TOKEN = "{{CSS}}"
JS_TOKEN = "{{JS}}"

# Source keeps each binary once in gui/assets; generated ui.html embeds it.
ASSET_TOKENS: dict[str, Path] = {
    "{{ASSET_ABOUT_SEAL_MASK}}": GUI_DIR / "assets" / "about_seal_mask.png",
    "{{ASSET_PREF_SEAL_MASK}}": GUI_DIR / "assets" / "pref_seal_mask_96.png",
    "{{ASSET_ABOUT_QR_LIGHT}}": GUI_DIR / "assets" / "about_qr_light.png",
    "{{ASSET_ABOUT_QR_DARK}}": GUI_DIR / "assets" / "about_qr_dark.png",
}


class AssembleError(Exception):
    """A source or generated-output invariant failed."""


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssembleError(f"CRLF in {path.relative_to(ROOT)}")
    return raw.decode("utf-8")


def _source_files(pattern_dir: Path, pattern: str) -> list[Path]:
    files = sorted(pattern_dir.glob(pattern), key=lambda path: path.name)
    return [path for path in files if path.is_file()]


def _rendered_asset(asset: Path) -> str:
    try:
        payload = asset.read_bytes()
    except OSError as exc:
        raise AssembleError(f"Cannot read asset {asset.relative_to(ROOT)}: {exc}") from exc
    encoded = base64.b64encode(payload).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def render() -> str:
    """Return the complete generated ui.html; do not write anything."""
    shell_path = SRC_DIR / "ui.html"
    shell = _read_text(shell_path)
    if shell.count(CSS_TOKEN) != 1 or shell.count(JS_TOKEN) != 1:
        raise AssembleError(f"{shell_path.relative_to(ROOT)} needs one {CSS_TOKEN} and one {JS_TOKEN}")

    css_files = _source_files(SRC_DIR, "*.css") + _source_files(SRC_DIR / "css", "*.css")
    css_files = sorted(css_files, key=lambda path: str(path.relative_to(SRC_DIR)))
    if not css_files:
        raise AssembleError("No CSS sources in gui/src")
    css = "".join(_read_text(path) for path in css_files)

    view_files = _source_files(SRC_DIR / "views", "*.js")
    if not view_files:
        raise AssembleError("No JavaScript sources in gui/src/views")
    views = "".join(_read_text(path) for path in view_files)
    javascript = '\n(function () {\n  "use strict";\n' + views + "})();\n"

    rendered = shell.replace(CSS_TOKEN, css).replace(JS_TOKEN, javascript)
    for token, asset in ASSET_TOKENS.items():
        rendered = rendered.replace(token, _rendered_asset(asset))

    unresolved = [token for token in (CSS_TOKEN, JS_TOKEN, *ASSET_TOKENS) if token in rendered]
    if unresolved:
        raise AssembleError(f"Unresolved placeholders: {unresolved}")
    if "\r" in rendered:
        raise AssembleError("Generated ui.html contains CRLF")
    if rendered.count("<script") != 1:
        raise AssembleError("Generated ui.html must contain exactly one script block")
    if "<link " in rendered:
        raise AssembleError("Generated ui.html must not contain external stylesheets")
    return rendered


def _rendered_bytes() -> bytes:
    return render().encode("utf-8")


def check() -> bool:
    """Return whether generated ui.html exactly matches its sources."""
    try:
        expected = _rendered_bytes()
    except AssembleError:
        return False
    try:
        actual = UI_HTML.read_bytes()
    except OSError:
        return False
    return actual == expected


def _write_generated(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare generated output; do not write")
    args = parser.parse_args(argv)
    try:
        expected = _rendered_bytes()
    except AssembleError as exc:
        print(f"assemble_ui: {exc}", file=sys.stderr)
        return 1

    if args.check:
        try:
            actual = UI_HTML.read_bytes()
        except OSError as exc:
            print(f"assemble_ui: cannot read {UI_HTML.relative_to(ROOT)}: {exc}", file=sys.stderr)
            return 1
        if actual != expected:
            print(
                "assemble_ui: gui/ui.html differs from gui/src; "
                "run python -B gui/assemble.py",
                file=sys.stderr,
            )
            return 1
        print(f"assemble_ui: {UI_HTML.relative_to(ROOT)} matches gui/src")
        return 0

    _write_generated(UI_HTML, expected)
    print(f"assemble_ui: wrote {UI_HTML.relative_to(ROOT)} ({len(expected)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
