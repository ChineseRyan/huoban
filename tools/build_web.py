#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""活板网页版静态构建：从仓库生成可发布的纯静态目录（默认 dist/web/）。

用法：
    python -B tools/fetch_pyodide.py
    python -B tools/build_web.py
    python -B tools/build_web.py --out dist/web --base /huoban/
    python -B tools/build_web.py --pyodide backups/pyodide-314.0.8

产物（全部同源，无外部 CDN）：
    index.html          由 gui/ui.html 复制后注入网页入口（不改仓库本体）
    favicon.ico         桌面窗口图标 gui/assets/huoban.ico 原样复制（网页标签页图标）
    web/                boot.js、worker.js、cover_canvas.js、py/*.py、manifest.json
    huoban/**/*.py      引擎全部模块（含 plugins 子包）
    gui/*.py            纯逻辑模块（manifest guiModules）
    platform_layer.py
    gui/assets/         19 份封面素材（textures/backgrounds/seal）
    pyodide/            Pyodide 314.0.8 运行时与 Pillow/fontTools wheels

可复现：不写时间戳；manifest.json 汇总除自身外全部产物的 path/bytes/sha256，
同一份源码重跑 manifest.json 字节与 sha256 一致。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUNTIME = ROOT / "backups" / "pyodide-314.0.8"
GUI_MODULES = ["__init__.py", "prefs.py", "review.py", "cover.py", "jobs.py", "workspace.py", "workdir.py", "api.py"]
REQUIRED_RUNTIME = [
    "pyodide.mjs",
    "pyodide.js",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
    "pillow-12.2.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl",
    "fonttools-4.62.1-py3-none-any.whl",
]
INJECT_ANCHOR = "\n<script>\n(function () {"
FAVICON_SOURCE = "gui/assets/huoban.ico"
FAVICON_NAME = "favicon.ico"
ABOUT_LINK_KEYS = ("xiaohongshu", "github", "ifdian")
ENTRY_TEMPLATE = r"""<!-- 活板网页版静态产物：由 tools/build_web.py 从 gui/ui.html 生成；勿手改本文件，改源请改 gui/ui.html -->
<script>
(function () {
  var base = __BASE__;
  var buildId = __BUILD_ID__;
  var secure = (window.isSecureContext === true) || /^https:$/i.test(location.protocol) || /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  var online = (typeof navigator.onLine !== "boolean") || navigator.onLine;
  window.__HUOBAN_WEB_ENTRY__ = { secure: secure, online: online, base: base, buildId: buildId };
  if (secure && online) {
    window.HUOBAN_WEB_CONFIG = {
      buildId: buildId,
      workerUrl: base + "web/worker.js?v=" + buildId,
      pyodideBase: base + "pyodide/",
      manifestUrl: base + "web/manifest.json?v=" + buildId,
      about: __ABOUT__
    };
    document.write('<script src="' + base + 'web/cover_canvas.js?v=' + buildId + '"><\/script>');
    document.write('<script src="' + base + 'web/boot.js?v=' + buildId + '"><\/script>');
  } else {
    window.__HUOBAN_WEB_BLOCKED__ = secure ? "offline" : "insecure";
    document.documentElement.setAttribute("data-web-blocked", window.__HUOBAN_WEB_BLOCKED__);
    document.addEventListener("DOMContentLoaded", function () {
      var box = document.createElement("div");
      box.id = "huoban-web-blocked";
      box.setAttribute("role", "alert");
      box.style.cssText = "position:fixed;inset:0;z-index:2147483647;background:#1B1D1E;color:#F6F5F0;display:flex;align-items:center;justify-content:center;padding:32px;font:16px/1.9 system-ui,-apple-system,'Microsoft YaHei',sans-serif;text-align:center;white-space:pre-line;";
      box.textContent = secure
        ? "活板网页版当前处于离线状态，无法加载排版引擎。\n请恢复网络连接后刷新页面再试。"
        : "活板网页版需要通过 HTTPS 或 localhost 访问，才能加载排版引擎。\n请改用安全地址打开本页。";
      if (document.body) { document.body.appendChild(box); }
    });
  }
})();
</script>"""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_base(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if not value.startswith(("http://", "https://", "/")):
        value = "/" + value
    if not value.endswith("/"):
        value += "/"
    return value


def gui_asset_list(root: Path) -> list[str]:
    base = root / "gui" / "assets"
    out: list[str] = []
    for sub in ("textures", "backgrounds"):
        d = base / sub
        if d.is_dir():
            out += sorted(sub + "/" + p.name for p in d.glob("*.png") if p.is_file())
    if (base / "seal_plate_615x576.png").is_file():
        out.append("seal_plate_615x576.png")
    return out


def _module_assignments(path: Path) -> dict[str, ast.expr]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                out[target.id] = node.value
    return out


def _eval_number(node: ast.expr):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _eval_number(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp):
        left = _eval_number(node.left)
        right = _eval_number(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
    raise ValueError("不是可计算的数字常量")


def _azw3_ticks() -> dict:
    # 与 gui/prefs.py 的 azw3_checkbox 三档一致；tests/test_web.py 会逐档对照 Python 唯一实现。
    return {
        "epub": {"checked": False, "locked": False},
        "epub+azw3": {"checked": True, "locked": False},
        "azw3": {"checked": True, "locked": True},
    }


def about_payload(root: Path) -> dict:
    """构建时把关于页静态数据前置到主线程配置：版本号 / 外链 / 上限 / AZW3 勾初值。"""
    try:
        init_values = _module_assignments(root / "huoban" / "__init__.py")
        api_values = _module_assignments(root / "gui" / "api.py")
        version = str(ast.literal_eval(init_values["__version__"])).strip()
        links_raw = ast.literal_eval(api_values["_ABOUT_LINKS"])
        max_bytes = _eval_number(api_values["MAX_INPUT_BYTES"])
    except (OSError, KeyError, SyntaxError, ValueError) as exc:
        raise SystemExit("构建失败：读取关于页静态数据失败（%s）" % exc) from exc
    if not version:
        raise SystemExit("构建失败：huoban/__init__.py 的 __version__ 为空")
    if not isinstance(links_raw, dict):
        raise SystemExit("构建失败：gui/api.py 的 _ABOUT_LINKS 不是字典")
    missing = [
        key for key in ABOUT_LINK_KEYS
        if not isinstance(links_raw.get(key), str) or not links_raw.get(key)
    ]
    if missing:
        raise SystemExit("构建失败：gui/api.py 的 _ABOUT_LINKS 缺少地址：%s" % ", ".join(missing))
    return {
        "version": version,
        "maxInputMb": int(max_bytes) // 1024 // 1024,
        "azw3": True,
        "azw3Ticks": _azw3_ticks(),
        "links": {key: links_raw[key] for key in ABOUT_LINK_KEYS},
    }


def build_entry_script(base_prefix: str, build_id: str = "", about: dict | None = None) -> str:
    base_expr = json.dumps(base_prefix) if base_prefix else "new URL('.', location.href).href"
    about_json = json.dumps(about or {}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return (
        ENTRY_TEMPLATE
        .replace("__BUILD_ID__", json.dumps(build_id or "dev"))
        .replace("__BASE__", base_expr)
        .replace("__ABOUT__", about_json)
    )


def _file_digest(path: Path) -> str:
    return sha256_hex(path.read_bytes())


def _build_id_labels(root: Path) -> list[tuple[str, Path]]:
    labels = [("gui/ui.html", root / "gui" / "ui.html"),
              ("platform_layer.py", root / "platform_layer.py")]
    for name in GUI_MODULES:
        labels.append(("gui/" + name, root / "gui" / name))
    for rel in ("boot.js", "worker.js", "cover_canvas.js"):
        labels.append(("web/" + rel, root / "web" / rel))
    for rel in ("web/py/web_boot.py", "web/py/web_api.py"):
        labels.append((rel, root / rel))
    for path in sorted((root / "huoban").rglob("*.py")):
        labels.append(("huoban/" + path.relative_to(root / "huoban").as_posix(), path))
    for rel in ("textures", "backgrounds"):
        d = root / "gui" / "assets" / rel
        if d.is_dir():
            for p in sorted(d.glob("*.png")):
                labels.append(("gui/assets/%s/%s" % (rel, p.name), p))
    seal = root / "gui" / "assets" / "seal_plate_615x576.png"
    if seal.is_file():
        labels.append(("gui/assets/seal_plate_615x576.png", seal))
    return labels


def compute_build_id(root: Path, runtime_dir: Path) -> str:
    """随构建内容变化的确定性版本串（源码内容 + 运行时清单，不含时间/随机）。"""
    h = hashlib.sha256()
    for label, path in _build_id_labels(root):
        if path.is_file():
            h.update(label.encode("utf-8") + b"\0" + _file_digest(path).encode("ascii") + b"\n")
    for p in sorted(runtime_dir.rglob("*")):
        if p.is_file() and p.suffix != ".part":
            rel = p.relative_to(runtime_dir).as_posix()
            h.update(("runtime/" + rel + "\0" + _file_digest(p)).encode("utf-8") + b"\n")
    return h.hexdigest()[:16]


def build_ui_html(ui_text: str, base_prefix: str, build_id: str = "", about: dict | None = None) -> bytes:
    if not build_id:
        build_id = hashlib.sha256(ui_text.encode("utf-8")).hexdigest()[:16]
    anchor_count = ui_text.count(INJECT_ANCHOR)
    if anchor_count != 1:
        raise SystemExit("构建失败：gui/ui.html 里主脚本锚点出现 %d 次（预期恰好 1 次）" % anchor_count)
    text = ui_text.replace(
        INJECT_ANCHOR,
        build_entry_script(base_prefix, build_id, about) + INJECT_ANCHOR,
        1,
    )
    favicon_href = (base_prefix + FAVICON_NAME) if base_prefix else FAVICON_NAME
    favicon_tag = '<link rel="icon" href="%s" type="image/x-icon">' % html.escape(favicon_href, quote=True)
    if "</head>" not in text:
        raise SystemExit("构建失败：gui/ui.html 里找不到 </head>，无法注入 favicon link")
    text = text.replace("</head>", favicon_tag + "\n</head>", 1)
    return text.encode("utf-8")


def required_sources(root: Path, runtime_dir: Path) -> list[tuple[str, Path]]:
    ui_path = root / "gui" / "ui.html"
    required: list[tuple[str, Path]] = [
        ("gui/ui.html", ui_path),
        ("web/boot.js", root / "web" / "boot.js"),
        ("web/worker.js", root / "web" / "worker.js"),
        ("web/cover_canvas.js", root / "web" / "cover_canvas.js"),
        ("web/py/web_boot.py", root / "web" / "py" / "web_boot.py"),
        ("web/py/web_api.py", root / "web" / "py" / "web_api.py"),
        ("platform_layer.py", root / "platform_layer.py"),
    ]
    for name in GUI_MODULES:
        required.append(("gui/" + name, root / "gui" / name))
    for name in REQUIRED_RUNTIME:
        required.append(("pyodide/" + name, runtime_dir / name))
    return required


def ensure_required_sources(required: list[tuple[str, Path]]) -> None:
    missing = [label + " -> " + str(path) for label, path in required if not path.is_file()]
    if missing:
        raise SystemExit("构建失败：缺少 %d 个必需文件：\n  %s\n（先跑 python -B tools/fetch_pyodide.py；也可用 --pyodide 指定完整运行时目录）" % (len(missing), "\n  ".join(missing)))


def huoban_module_files(root: Path) -> list[Path]:
    base = root / "huoban"
    huoban_files = sorted(
        p for p in base.rglob("*.py")
        if "__pycache__" not in p.parts
    )
    if not huoban_files:
        raise SystemExit("构建失败：huoban/**/*.py 一个模块都没有")
    return huoban_files


def project_assets(root: Path) -> list[str]:
    assets = gui_asset_list(root)
    if not assets:
        raise SystemExit("构建失败：gui/assets 下没有任何封面素材")
    missing_asset = [rel for rel in assets if not (root / "gui" / "assets" / rel).is_file()]
    if missing_asset:
        raise SystemExit("构建失败：封面素材缺失：%s" % missing_asset)
    return assets


def runtime_payload_files(runtime_dir: Path) -> list[Path]:
    return sorted(p for p in runtime_dir.rglob("*") if p.is_file() and p.suffix != ".part")


def favicon_source(root: Path) -> Path:
    path = root / FAVICON_SOURCE
    if not path.is_file():
        raise SystemExit("构建失败：缺少网页 favicon 源文件 %s -> %s" % (FAVICON_SOURCE, path))
    return path


def assemble_entries(
    root: Path,
    ui_bytes: bytes,
    required: list[tuple[str, Path]],
    huoban_files: list[Path],
    assets: list[str],
    runtime_files: list[Path],
    runtime_dir: Path,
    favicon: Path,
) -> list[tuple[str, str, object]]:
    entries: list[tuple[str, str, object]] = [("index.html", "data", ui_bytes), (FAVICON_NAME, "path", favicon)]
    for label, path in required[1:]:
        entries.append((label, "path", path))
    for p in huoban_files:
        rel = p.relative_to(root / "huoban").as_posix()
        entries.append(("huoban/" + rel, "path", p))
    for rel in assets:
        entries.append(("gui/assets/" + rel, "path", root / "gui" / "assets" / rel))
    for p in runtime_files:
        rel = p.relative_to(runtime_dir).as_posix()
        if ("pyodide/" + rel) not in {e[0] for e in entries}:
            entries.append(("pyodide/" + rel, "path", p))
    # 去重保序（REQUIRED_RUNTIME 已先放前，再补其余文件）
    seen: set[str] = set()
    unique: list[tuple[str, str, object]] = []
    for item in entries:
        if item[0] in seen:
            continue
        seen.add(item[0])
        unique.append(item)
    return unique


def collect_entries(root: Path, runtime_dir: Path, base_prefix: str) -> list[tuple[str, str, object]]:
    required = required_sources(root, runtime_dir)
    ensure_required_sources(required)
    huoban_files = huoban_module_files(root)
    assets = project_assets(root)
    runtime_files = runtime_payload_files(runtime_dir)
    favicon = favicon_source(root)
    build_id = compute_build_id(root, runtime_dir)
    about = about_payload(root)
    ui_bytes = build_ui_html(
        (root / "gui" / "ui.html").read_text(encoding="utf-8"), base_prefix, build_id, about,
    )
    return assemble_entries(root, ui_bytes, required, huoban_files, assets, runtime_files, runtime_dir, favicon)


def build_manifest(entries: list[tuple[str, str, object]], inventory: list[dict], root: Path, build_id: str = "") -> dict:
    huoban_names = sorted(
        p.relative_to(root / "huoban").as_posix()
        for p in (root / "huoban").rglob("*.py")
        if "__pycache__" not in p.parts
    )
    assets = gui_asset_list(root)
    return {
        "apiVersion": 1,
        "phase": "1f",
        "buildId": build_id,
        "huobanBase": "../huoban/",
        "guiBase": "../gui/",
        "rootBase": "../",
        "webPyBase": "./py/",
        "modules": huoban_names,
        "guiModules": list(GUI_MODULES),
        "rootModules": ["platform_layer.py"],
        "optionalPackages": ["pillow", "fonttools"],
        "guiAssetsBase": "../gui/assets/",
        "guiAssets": assets,
        "files": inventory,
    }


def build(out_dir: Path, base_prefix: str, runtime_dir: Path, root: Path = ROOT) -> dict:
    entries = collect_entries(root, runtime_dir, base_prefix)
    build_id = compute_build_id(root, runtime_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    inventory: list[dict] = []
    for rel, kind, payload in entries:
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = payload if kind == "data" else Path(payload).read_bytes()
        dest.write_bytes(data)
        inventory.append({"path": rel, "bytes": len(data), "sha256": sha256_hex(data)})
    inventory.sort(key=lambda item: item["path"])
    # GitHub Pages（legacy 分支部署）默认跑 Jekyll：会吞掉以 _ 开头的文件（huoban/__init__.py 等）。
    # 放一个 .nojekyll 让 Pages 原样发布静态文件。
    (out_dir / ".nojekyll").write_bytes(b"")
    manifest = build_manifest(entries, inventory, root, build_id)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (out_dir / "web").mkdir(parents=True, exist_ok=True)
    (out_dir / "web" / "manifest.json").write_bytes(manifest_bytes)
    files_including_manifest = len(inventory) + 1
    total_bytes = sum(item["bytes"] for item in inventory) + len(manifest_bytes)
    return {
        "outDir": str(out_dir),
        "base": base_prefix or "(relative)",
        "fileName": "index.html",
        "files": files_including_manifest,
        "bytes": total_bytes,
        "manifest": "web/manifest.json",
        "manifestBytes": len(manifest_bytes),
        "manifestSha256": sha256_hex(manifest_bytes),
        "inventoryFiles": len(inventory),
        "buildId": build_id,
        "guiAssets": len(manifest["guiAssets"]),
        "huobanModules": len(manifest["modules"]),
        "pyodideFiles": len([i for i in inventory if i["path"].startswith("pyodide/")]),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="构建活板网页版纯静态产物（默认 dist/web/）")
    ap.add_argument("--out", default=str(ROOT / "dist" / "web"), help="输出目录（默认仓库下 dist/web）")
    ap.add_argument("--base", default="", help="可选的站点前缀（如 /huoban/ 或 https://example.com/huoban/）；缺省用相对页面路径，根/子路径都能跑")
    ap.add_argument("--pyodide", default="", help="Pyodide 运行时目录（默认 backups/pyodide-314.0.8）")
    ns = ap.parse_args()
    base_prefix = normalize_base(ns.base)
    runtime_dir = Path(ns.pyodide).expanduser().resolve() if ns.pyodide else DEFAULT_RUNTIME
    out_dir = Path(ns.out).expanduser().resolve()
    summary = build(out_dir, base_prefix, runtime_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
