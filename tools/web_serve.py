#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网页版本地静态预览服务：默认把 dist/web/ 挂在 / 或 /huoban/ 下，只读、非产品。

环境变量：HOST（默认 127.0.0.1）、PORT（默认 8038）、MOUNT（root|sub，默认 root）、
DIST_DIR（默认 dist/web）。MOUNT=sub 时只在 /huoban/ 前缀下托管。
"""
from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
DIST = Path(os.environ.get("DIST_DIR", str(ROOT / "dist" / "web"))).resolve()
SUBPATH = "/huoban/"
MOUNT = os.environ.get("MOUNT", "root").strip().lower()
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
    ".zip": "application/zip",
    ".whl": "application/octet-stream",
}


def resolve(url_path: str):
    path = unquote(url_path or "/")
    if MOUNT == "sub":
        if not path.startswith(SUBPATH):
            return None
        rel = path[len(SUBPATH):]
    else:
        if not path.startswith("/"):
            return None
        rel = path[1:]
    if rel == "" or rel.endswith("/"):
        rel = rel + "index.html"
    if ".." in rel.split("/") or "\\" in rel or "\x00" in rel:
        return None
    target = (DIST / rel).resolve()
    try:
        target.relative_to(DIST)
    except ValueError:
        return None
    if not target.is_file():
        return None
    return target


class Handler(BaseHTTPRequestHandler):
    server_version = "huoban-web-serve/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _emit(self, send_body: bool):
        parsed = urlparse(self.path)
        target = resolve(parsed.path)
        if target is None:
            data = b"not found\n"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if send_body:
                self.wfile.write(data)
            return
        data = target.read_bytes()
        ctype = (
            "text/html; charset=utf-8"
            if target.name == "index.html"
            else MIME.get(target.suffix.lower(), "application/octet-stream")
        )
        # web/protocol.md：/fonts/ 走一年 immutable，其余 no-store。
        is_font = target.relative_to(DIST).parts[0] == "fonts"
        cache = (
            "public, max-age=31536000, immutable" if is_font else "no-store"
        )
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if send_body:
            self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._emit(True)

    def do_HEAD(self):  # noqa: N802
        self._emit(False)


def main() -> int:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8038"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"web selfcheck server listening on http://{host}:{port}/ (dist={DIST}, mount={MOUNT})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
