# 0.7.0 发布记录

本文记录 0.7.0「发布与记录」步骤的实际发布结果、发布前复核、发版后 Pages 同步与冒烟验证。发布日期：2026-12-28。范围与开发者授权见 `docs/release-review-0.7.0.md`。

## 发布结果

| 项目 | 结果 |
|---|---|
| 源码版本 | `huoban/__init__.py` `__version__ = "0.7.0"`；`CHANGELOG.md` 最新条目 `## [0.7.0] - 2026-12-28` |
| 版本/日志提交 | `1c43822`（`0.7.0：升版本号并加入 0.7.0 更新日志（纯网页版）`） |
| 发布提交 / tag 指向 | `009375a8db19b97b6a891cc8d10103425db5722a`（`修复系统字体下输出到一行三段文字墨迹对齐`） |
| `main` | 已推送，远端 `main` 发布时为 `009375a`；本地与远端一致 |
| tag | annotated tag `v0.7.0`，已推送；`git show v0.7.0:huoban/__init__.py` 为 `0.7.0` |
| GitHub Release | 「活板 0.7.0」，https://github.com/ChineseRyan/huoban/releases/tag/v0.7.0 ，2026-12-28T13:23:02Z 发布 |
| Release 资产 | `assets: []`（纯网页版，无 zip / `.sha256`）；`targetCommitish: main` |
| GitHub Pages | `gh-pages` 提交 `b37d47f`（`网页版同步 0.7.0：由 main 009375a 构建（版本号与 manifest）`），已推送并构建完成 |
| 线上入口 | https://chineseryan.github.io/huoban/ |
| 线上 manifest | sha256 `43b110faac8682e53cee36d248ca4c0830eabea438bd769e8499ba6f8f7208e8`，`buildId=4046d64caf4e3a47` |
| 远端 CI | main 运行 `52301146348` 五个 job 全绿；tag `v0.7.0` 运行 `52303995853` 成功；Pages 运行 `52304170317` 成功 |

## 发布前门禁与产物复核

以下检查在 `kettu/0-7-0` / `main` 发布提交上使用开发机 Python 3.12 执行：

- 静态门禁：`ruff check --select F,E9,B .`、`check_complexity.py`、`check_source_assertions.py`、`check_version.py`（`版本一致：0.7.0`）、`check_portable_paths.py` 全过；`tools/smoke_test.py` 9/9 passed。
- 全量测试脚本：27 个 `tests/test_*.py` 逐个直跑全部退出码 0；其中 `test_clean.py` 215/215、`test_fonts.py` 13/13、`test_kf8.py` 68/68（0 skipped）、`test_gui.py` 210/210（0 skipped）；`tools/clean_baseline.py check` 448 本全一致、0 变化、0 出错。
- 版本提交后为修复 CI 系统字体墨迹量测，在 `009375a` 调整 `gui/ui.html` 的亚像素补偿并重跑 `test_gui.py` 210/210、`tools/e2e_ink.py --target meta`（三对中线差最大 0.4262px ≤ 0.5px）、ruff、复杂度与源码断言门禁；`check_version.py` 与全量 CI 也在该最终提交上复跑通过。
- wheel：`huoban-0.7.0-py3-none-any.whl`（3,162,947 B，sha256 `034073c04e73e28eb0ccf7fdab634da432e3fc530c3b49adbba8bf3c256f1e7a`）通过 `check_package_assets.py --wheel-dir`，隔离安装后 `python -m huoban --help` 退出码 0。
- 桌面 PyInstaller onedir：在本工作树发布源码上重建，`check_package_assets.py --dist dist/huoban` 通过，`_internal/fonts/` 不存在；`huoban.exe --selftest` 退出码 0、`ok=true`，版本步骤报告 `huoban: 0.7.0`；反向注入挪走 `_internal/gui/ui.html` 后退出码非 0。纯网页版不发布该目录。
- 网页构建：`tools/check_web_build.py --pyodide G:/wish_project/txt2epub/backups/pyodide-314.0.8` 通过，两次构建一致：68 个文件、18,992,084 B、manifest sha256 `43b110faac8682e53cee36d248ca4c0830eabea438bd769e8499ba6f8f7208e8`；无字体文件与 `fonts/` 目录，manifest 无 `fonts/fontBase/coverFonts` 键。
- 第一次远端 CI（`52298530114`）因 Windows runner 回退系统字体 Microsoft YaHei 时 `case_ui_meta_outdir_text_is_optically_centered` / `inkmeta` 三对墨迹中线差最大 1.2031px 失败；修复提交 `009375a` 为输入框与「选目录」补 0.47px / -0.30px 亚像素补偿后重跑 CI 全绿。此为发版阻断缺陷的修复，不改变判据阈值（仍 0.5px）。

## 发版前七条链路结论

`tools/check_release_links.py` 与 `tools/cut_tag.py` 在发布提交上执行；按开发者发版授权如实记录：

| 链路 | 结论 | 说明 |
|---|---|---|
| 1 冷启动拖文件 | 机器半段绿；**人拖半段这条没验** | `test_gui.py` 注册 + 事件注入用例全过；未做人工双击后拖文件 |
| 2 偏好生效 | 绿 | 机器用例全过 |
| 3 输出到指定目录 | 绿 | 机器用例全过 |
| 4 同名冲突 | 机器半段绿；**人看弹窗长相这条没验** | 逻辑用例全过；未人工看弹窗长相 |
| 5 原稿安全 | 绿 | `test_writes.py` 6/6、`test_epub.py` 54/54 |
| 6 Kindle 可用 | **人工未验** | 未做 KPW3 实传；本版未宣称此条通过 |
| 7 打包完整性 | **不适用（纯网页版）** | 纯网页版无桌面 zip 资产；网页版以构建可复现自检与线上核验代替。本地 0.7.0 测试构建的 `--selftest` 与反向注入均通过，但该目录不作为 Release 资产上传，不拿它冒充线上发行包 |

## 发版后 Pages 与冒烟验证

### Pages 部署与线上静态核验

- `gh-pages` 以干净构建目录整体替换站点内容，删除旧 `fonts/` 三个母版文件，提交 `b37d47f` 并推送。
- `gh api repos/ChineseRyan/huoban/pages/builds/latest`：`status=built`，`commit=b37d47f7faf0ca733e0778da167aaef3cecb53ab`，无错误。
- 直接抓取线上入口核验：
  - `https://chineseryan.github.io/huoban/huoban/__init__.py` 为 `__version__ = "0.7.0"`；
  - `web/manifest.json` 的 sha256 与本地构建完全一致（`43b110faac8682e53cee36d248ca4c0830eabea438bd769e8499ba6f8f7208e8`），`buildId=4046d64caf4e3a47`，无 `fonts` / `fontBase` / `coverFonts` 键；
  - `index.html` 注入的 buildId 为 `4046d64caf4e3a47`，无 `/fonts/` 引用；旧线上地址 `fonts/NotoSerifCJKsc-Regular.otf` 返回 404。

### 浏览器普通刷新、封面与出书冒烟

本机 Playwright Chromium 直连外网不可用（外部请求超时或 `ERR_NETWORK_ACCESS_DENIED`；CentBrowser 可访问线上小文件但下载 9.6MB Pyodide wasm 时停滞）。因此浏览器运行态冒烟改为在 localhost 上复现两代缓存：服务端以 `Cache-Control: public, max-age=600` 先提供真实 0.6.1 `gh-pages` 快照（`887e59b`），再切换到与线上 manifest sha256 完全一致的 0.7.0 构建，使用同一个持久化 Chromium profile 做不清缓存、不忽略缓存的**普通刷新**。实际结果：

- 第一代成功加载 `0.6.1`（61 个请求，无 buildId 查询参数），`index` 响应为 `public, max-age=600`。
- 普通刷新后页面与 worker 均加载 `0.7.0`（`phase=1f`，`buildId=4046d64caf4e3a47`，`app_info.version=0.7.0`）；`worker.js`、`manifest.json` 与 32 个 Python 模块请求均带 `?v=4046d64caf4e3a47`，无新旧混代，无请求失败，无任何 `/fonts/` 请求。
- 上传合成小书（《发布冒烟测试书名》，两章）正常导入并出 EPUB：自动封面模式返回 600×800 PNG 预览，`textOps` 含完整中文标题；同一 `look` 将标题换成「短」后封面像素差异 32,006 个，证明文字层实际可见绘制；自动封面出书 EPUB 为 202,817 B，`cover_artifacts.cover_png_sha256=b8dddb458e38dbf63ffe48ec4467a892eab0fde7358dddb957cc7e05537d1088` 与 EPUB 内 `OEBPS/Images/cover.png` 完全一致。

## 固定口径与收尾提醒

- 阅读器真机口径保持不变：Kobo 为「清除已知高危诱因，未做用户原书与真机保证」；微信读书墨水屏与掌阅 Tango 2S 为「未经真机复测」。开发者已明确接受先发版并自行回访用户，`todo/0.7.0.md` 条目的移除与归档仍留给写条目的窗口，发版窗口未改动 `todo/`。
- 清洗基线历史漂移已按开发者「一起认了」的裁决随版本保留；人工链路第 1、4、6 条缺失半段已在本记录明确写「这条没验」/「人工未验」。
- 发布后提醒：写条目的窗口在开发者 BUG 验收后办理 `todo/0.7.0.md` 归档；本记录只作为 0.7.0 发版凭据。
