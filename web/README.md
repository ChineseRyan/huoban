# 活板网页版（0.6.0）

网页版把现有 `huoban` 引擎放进浏览器的 Pyodide（钉死 314.0.8）里跑，纯静态、无后端；界面复用仓库的 `gui/ui.html`，桌面端与网页端共享同一份源文件。

## 目录

- `boot.js`：主线程兼容桥（`window.pywebview.api`、`window.HuobanWeb`），负责文件令牌/选文件/拖放、作业表与 `job_poll`、偏好（localStorage）、关于页外链、产物 Blob 下载。
- `worker.js`：module worker；动态加载同源 Pyodide，按 `web/manifest.json` 把 `huoban/`、`gui/` 纯模块、`platform_layer.py`、`web/py/*.py`、封面素材与字体母版写进虚拟 FS；串行执行 import/review/adjust/build/prefs_sync 等 RPC。
- `py/web_boot.py`、`py/web_api.py`：Pyodide 内的启动与薄会话层；复用 stock `huoban` 与 `gui/api.py`、`gui/review.py`、`gui/cover.py` 的纯函数，不复制引擎判定。
- `protocol.md`：RPC 信封、字段、错误契约、能力表与各阶段增量契约（唯一来源）。

## 构建静态产物（阶段五）

```bash
python -B tools/build_web.py
```

默认生成 `dist/web/`（`dist/` 已被 `.gitignore` 忽略，不入库）：

- `index.html`：由 `gui/ui.html` 复制后注入网页入口（不改仓库里的 `gui/ui.html` 本体）；`@font-face` 的 `../fonts/...` 改写为相对页面的 `fonts/...`。
- `favicon.ico`：桌面窗口图标 `gui/assets/huoban.ico` 原样复制（网页标签页图标）；`index.html` 的 `<head>` 注入对应 `<link rel="icon">`。
- `web/`：`boot.js`、`worker.js`、`py/*.py`、`manifest.json`（worker 期望的清单字段 + `files` 全量 `path/bytes/sha256`）。
- `huoban/*.py`、`gui/*.py`（manifest `guiModules`）、`platform_layer.py`、`gui/assets/**`（19 份封面素材）、`fonts/*`（三份母版）、`pyodide/**`（Pyodide 314.0.8 运行时与 Pillow/fontTools wheels）。
- 构建不写时间戳；同一份源码重跑 `web/manifest.json` 字节与 sha256 一致。
- 默认不写死根路径：`index.html` 注入的配置从 `new URL('.', location.href)` 推出 `base`，`web/manifest.json` 内的各资源目录相对 manifest 自身解析，因此部署在根路径 `/` 或子路径（如 `/huoban/`、GitHub Pages `/<repo>/`）都能用。
- 选项：`--out DIR` 换输出目录；`--base /huoban/` 指定站点前缀（生成绝对前缀 URL）；`--pyodide DIR` 指定 Pyodide 运行时目录（默认 `backups/web-phone-test-20261219/pyodide`）。缺文件时构建直接失败并列出缺失清单。
- 产物全部同源加载，不引外网 CDN。发布时只走 HTTPS 静态托管（iOS 需要 HTTPS 才有 JIT 满速）。

## 启动守卫（离线 / 非安全上下文）

构建出的 `index.html` 在 `boot.js` 之前注入一段小脚本：只允许 HTTPS、`localhost` / `127.0.0.1` / `[::1]` 且 `navigator.onLine` 为真时加载 `boot.js`。否则**不加载引擎、不请求 worker/pyodide/manifest**，只显示中文提示（离线 / 需要 HTTPS 或 localhost）。

## 本地自检（不随仓库发布）

- 阶段 5A 静态构建自检：`python -B backups/web-060-phase5a/_run_5a_selfcheck.py`（构建两次验可复现 → 启动根路径 8038 与子路径 8039 两个静态服务 → headless CentBrowser + CDP 走真实 `index.html` 主线 + 守卫提示 → 结果 `backups/web-060-phase5a/selfcheck-5a.json`）。
- 开发/自检用的静态服务见 `backups/web-060-phase5a/serve.py`（只读 `dist/web/`，非产品）。
