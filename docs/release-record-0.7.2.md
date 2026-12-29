# 0.7.2 发布记录

本文记录 0.7.2 的发布结果、发布前门禁与发版后 GitHub Pages、WorkBuddy 备用入口核验。发布日期：2026-12-29。本版为纯网页版修复版本。

## 发布结果

| 项目 | 结果 |
|---|---|
| 源码版本 | `huoban/__init__.py` `__version__ = "0.7.2"`；`CHANGELOG.md` 最新条目 `## [0.7.2] - 2026-12-29` |
| 版本/修复提交 | `a2a8173`（`0.7.2：修复手机端确认书名与封面页顶栏滚动错位`） |
| 发布提交 / tag 指向 | `a2a8173006cbaadf8a69a370cf550d3622a9df10` |
| `main` | 已推送，远端 `main` 发布时为 `a2a8173`；本地与远端一致 |
| tag | annotated tag `v0.7.2`，已推送；远端 tag 对象 `f7b9128`，指向 `a2a8173`；`git show v0.7.2:huoban/__init__.py` 为 `0.7.2` |
| GitHub Release | 「活板 0.7.2」，https://github.com/ChineseRyan/huoban/releases/tag/v0.7.2 ，2026-12-28T23:35:34Z 创建 |
| Release 资产 | `assets: []`（纯网页版，无 zip / `.sha256`）；`targetCommitish: main` |
| GitHub Pages | `gh-pages` 提交 `ecbad16`（`网页版同步 0.7.2：由 main a2a8173 构建（版本号与 manifest）`），已推送并构建完成 |
| 线上入口 | https://chineseryan.github.io/huoban/ |
| 线上 manifest | sha256 `b7c7c0690ed63b21ecba61473514689845bd12830a92e41df45366f55bbd439d`，`buildId=72ef77c6a42be0ef`，`phase=1f` |
| WorkBuddy 备用入口（可选） | 2026-12-29 手动发布应用「活板」（`appId=wbapp_d1E2J7K5PaO5G8oVw6YM2o`）：https://huoban.app.workbuddy.host/?sharecode=5XQQY44XKQ ；带 sharecode 可访问，线上 manifest sha256 `a45a1430fda76eba245cd9ee6f60e9e704c7ddee734b24fc3b3ae25f5249fc02`（与本地根路径构建一致），`buildId=72ef77c6a42be0ef`；不带 sharecode 直访返回 403，链接依赖平台与有时效的 Cookie，可能失效，以 GitHub Pages 为准 |
| 远端 CI | main 运行 `52406071044` 五个 job 全绿；tag `v0.7.2` 及 Pages 构建由 GitHub 触发 |

## 发布前门禁与产物复核

- 静态门禁：`ruff check --select F,E9,B .`、`check_complexity.py`、`check_source_assertions.py`、`check_portable_paths.py`、`check_version.py`（`版本一致：0.7.2`）全过；`tools/smoke_test.py` 9/9 passed。
- 相关测试：`tests/test_gui.py` 211/211 passed、0 skipped；`tests/test_web.py` 7/7 passed、0 skipped。
- 网页构建：`tools/check_web_build.py --pyodide G:/wish_project/txt2epub/backups/pyodide-314.0.8` 通过，两次构建一致：68 个清单文件（磁盘含 `.nojekyll` 共 69 个）、18,995,159 B、manifest sha256 `a45a1430fda76eba245cd9ee6f60e9e704c7ddee734b24fcb3bae25f5249fc02`。
- 发布构建：`tools/build_web.py --out <clean> --base /huoban/ --pyodide G:/wish_project/txt2epub/backups/pyodide-314.0.8` 产出 68 个清单文件、18,995,145 B、manifest sha256 `b7c7c0690ed63b21ecba61473514689845bd12830a92e41df45366f55bbd439d`、`buildId=72ef77c6a42be0ef`，无字体目录与字体字段。
- 发版门禁：`tools/cut_tag.py --dry-run` 与 `tools/cut_tag.py` 通过；`check_release_links.py` 自动项全绿，人工项（冷启动拖放人拖半段、同名冲突人看弹窗、Kindle 真机）与纯网页版不适用的打包完整性第 7 条按既有口径保留。首次本地门禁曾遇到既有浏览器场景启动竞态（`window.__onDropPath is not a function`），随后原样重跑通过；远端 CI 五个 job 全绿。
- 回归用例先红后绿：`case_ui_mobile_meta_header_stays_pinned_and_centered` 在修复前因顶栏被压到 16.8px、滚动后 top=-120 失败，修复后通过（静止与滚动后顶栏均 52px、中心 y=26、滚动后 top=0）。

## 发版后 Pages、WorkBuddy 与线上核验

- `gh-pages` 以本次干净构建目录整体替换站点内容，提交 `ecbad16` 并推送。
- `gh api repos/ChineseRyan/huoban/pages/builds/latest`：`status=built`，`commit=ecbad163a3c6ae0a707c7ea10f67ab0963815d8d`，无错误。
- 线上直接抓取核验：
  - `https://chineseryan.github.io/huoban/huoban/__init__.py` 为 `__version__ = "0.7.2"`；
  - `https://chineseryan.github.io/huoban/web/manifest.json` 实际内容 sha256 为 `b7c7c0690ed63b21ecba61473514689845bd12830a92e41df45366f55bbd439d`，与本地发布构建一致。
- WorkBuddy 备用入口（可选，非主站）：将本地根路径构建 `dist/web-workbuddy`（68 个清单文件 / 18,995,159 B、manifest sha256 `a45a1430fda76eba245cd9ee6f60e9e704c7ddee734b24fc3b3ae25f5249fc02`、`buildId=72ef77c6a42be0ef`）手动发布为静态应用「活板」。线上抓取核验：带 `sharecode` 时页面、`web/manifest.json`（内容 sha256 与本地根路径构建一致）和 `pyodide/pyodide.asm.wasm`（`application/wasm`）均返回 200；不带 `sharecode` 直访返回 403，资源加载依赖分享链接换取的有时效 Cookie。本次只做了平台发布成功与 HTTP 资源核验，未另做浏览器内拖书 / 导出实测；该入口可能失效，以 GitHub Pages 主站为准。

## 固定口径与收尾提醒

- 手机端继续不提供「内嵌字体」开关（0.6.0 起既有口径）；本次不改该行为。
- 过程页深色「取消」按钮文字颜色本次未改（实测 `--ink-2` 对比度约 7.0:1，与设计稿一致），待开发者后续真机复测。
- 决策笔记：不写（只改手机端顶栏吸顶布局，没有新增判定规则或依赖例外）。
