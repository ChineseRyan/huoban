# 活板网页版（0.7.0）

网页版把现有 `huoban` 引擎放进浏览器的 Pyodide（钉死 314.0.8）里跑，纯静态、无后端；界面复用仓库的 `gui/ui.html`，桌面端与网页端共享同一份源文件。

## 目录

- `boot.js`：主线程兼容桥（`window.pywebview.api`、`window.HuobanWeb`），负责文件令牌/选文件/拖放、作业表与 `job_poll`、偏好（localStorage）、关于页外链与 `app_info` 静态字段（读构建注入的 `about`，不启动 worker）、进入网页后后台预热引擎（不阻塞关于页）、产物 Blob 下载；还负责 Canvas 封面文字层的度量与合成内部桥。
- `cover_canvas.js`：主线程 Canvas 系统字体度量（`measureText` 批量）与封面文字层合成器。
- `worker.js`：module worker；动态加载同源 Pyodide，按 `web/manifest.json` 把 `huoban/**/*.py`（含 `plugins/` 子包）、`gui/` 纯模块、`platform_layer.py`、`web/py/*.py`、封面素材写进虚拟 FS；从 IndexedDB 读取字体插件记录校验后写入 `/work/_plugin_fonts/`；串行执行 import/review/adjust/build/prefs_sync 等 RPC。不再请求 `/fonts/`。
- `py/web_boot.py`、`py/web_api.py`：Pyodide 内的启动与薄会话层；复用 stock `huoban` 与 `gui/api.py`、`gui/review.py`、`gui/cover.py` 的纯函数，不复制引擎判定。
- `protocol.md`：RPC 信封、字段、错误契约、能力表与各阶段增量契约（唯一来源）。

## 构建静态产物（阶段五）

干净克隆先取 Pyodide 运行时（下载到 `backups/pyodide-314.0.8/`，逐个文件校验 SHA256；目录被 `.gitignore` 忽略）：

```bash
python -B tools/fetch_pyodide.py
python -B tools/build_web.py
```

默认生成 `dist/web/`（`dist/` 已被 `.gitignore` 忽略，不入库）：

- `index.html`：由 `gui/ui.html` 复制后注入网页入口（不改仓库里的 `gui/ui.html` 本体）；注入的 worker / boot / cover_canvas / manifest URL 都带随构建内容变化的 `?v=<buildId>` 查询参数，用于击穿 GitHub Pages 的 10 分钟缓存。同时注入网页版关于页的静态数据 `about`（版本号、三条外链、输入上限、AZW3 勾初值，取自 `huoban/__init__.py` 与 `gui/api.py`），让关于页不启动 Pyodide 也能立即显示。
- `favicon.ico`：桌面窗口图标 `gui/assets/huoban.ico` 原样复制（网页标签页图标）；`index.html` 的 `<head>` 注入对应 `<link rel="icon">`。
- `web/`：`boot.js`、`worker.js`、`cover_canvas.js`、`py/*.py`、`manifest.json`（worker 期望的清单字段 + `files` 全量 `path/bytes/sha256`；不再含 `fonts` / `fontBase` / `coverFonts`）。
- `huoban/**/*.py`（含 `plugins/` 子包）、`gui/*.py`（manifest `guiModules`）、`platform_layer.py`、`gui/assets/**`（19 份封面素材）、`pyodide/**`（Pyodide 314.0.8 运行时与 Pillow/fontTools wheels）。**不含任何字体母版或 `/fonts/` 目录。**
- 构建不写时间戳；同一份源码重跑 `web/manifest.json` 字节与 sha256 一致（`buildId` 由源码内容确定性哈希得出）。
- 默认不写死根路径：`index.html` 注入的配置从 `new URL('.', location.href)` 推出 `base`，`web/manifest.json` 内的各资源目录相对 manifest 自身解析，因此部署在根路径 `/` 或子路径（如 `/huoban/`、GitHub Pages `/<repo>/`）都能用。
- 选项：`--out DIR` 换输出目录；`--base /huoban/` 指定站点前缀（生成绝对前缀 URL）；`--pyodide DIR` 指定 Pyodide 运行时目录（默认 `backups/pyodide-314.0.8`）。缺文件时构建直接失败并列出缺失清单。
- 产物全部同源加载，不引外网 CDN。发布时只走 HTTPS 静态托管（iOS 需要 HTTPS 才有 JIT 满速）。

## 双平台发布目标

发布采用双平台，主次固定：GitHub Pages 是唯一主站（每次必做）；WorkBuddy Sites 只是可选的国内备用 / 分享入口，可能失效，不进发版门禁。两个目标必须分别构建到不同目录，不能把同一份产物同时用于两边：

```bash
# GitHub Pages 主站（站点前缀 /huoban/）
python -B tools/build_web.py --out <干净目录> --base /huoban/ --pyodide backups/pyodide-314.0.8

# WorkBuddy Sites 备用入口（根域名，默认相对 base）
python -B tools/build_web.py --out dist/web-workbuddy --pyodide backups/pyodide-314.0.8
```

- `--out` 目录必须为空或先清空：`tools/build_web.py` 只覆盖写入、不清理旧文件。
- 默认相对 base 虽然也能在子路径工作，但现行发版约定 GitHub Pages 固定用 `--base /huoban/` 构建，WorkBuddy 用默认相对 base。
- 两份产物的 `web/manifest.json` 因 base 注入不同而 SHA256 不同；按目标各自核对，`buildId` 同源应一致。
- WorkBuddy 发布步骤、分享链接注意事项与双端线上核验见 `docs/release-package.md` 的「网页版双平台发布」。

## 启动守卫（离线 / 非安全上下文）

构建出的 `index.html` 在 `boot.js` 之前注入一段小脚本：只允许 HTTPS、`localhost` / `127.0.0.1` / `[::1]` 且 `navigator.onLine` 为真时加载 `boot.js`。否则**不加载引擎、不请求 worker/pyodide/manifest**，只显示中文提示（离线 / 需要 HTTPS 或 localhost）。

## 本地自检

- 构建可复现自检（CI 同款）：取得运行时后跑 `python -B tools/check_web_build.py`。它用同一份源码构建两次，比对 `web/manifest.json` 的 SHA256 与文件总数/字节数，并核对必要产物；任何缺件或不一致都非零退出。
- 本地预览静态服务：`python -B tools/web_serve.py`（只读默认 `dist/web/`，非产品；`HOST` / `PORT` / `MOUNT=root|sub` / `DIST_DIR` 可调；预览 WorkBuddy 根路径产物时设 `DIST_DIR=dist/web-workbuddy`、`MOUNT=root`）。
- 入库的自动化用例见 `tests/test_web.py`（不联网、不依赖私有运行时）。
