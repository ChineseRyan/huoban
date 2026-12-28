# 0.7.1 发布记录

本文记录 0.7.1 的发布结果、发布前门禁与发版后 GitHub Pages 核验。发布日期：2026-12-28。本版为纯网页版修复版本。

## 发布结果

| 项目 | 结果 |
|---|---|
| 源码版本 | `huoban/__init__.py` `__version__ = "0.7.1"`；`CHANGELOG.md` 最新条目 `## [0.7.1] - 2026-12-28` |
| 版本/修复提交 | `3414c69`（`0.7.1：修复网页版关于页加载慢并加入后台引擎预热`） |
| 发布提交 / tag 指向 | `3414c69385ac0d33a0a0d92a1ef1fd455a3b37ba` |
| `main` | 已推送，远端 `main` 发布时为 `3414c69`；本地与远端一致 |
| tag | annotated tag `v0.7.1`，已推送；远端 tag 对象 `98710a5`，指向 `3414c69`；`git show v0.7.1:huoban/__init__.py` 为 `0.7.1` |
| GitHub Release | 「活板 0.7.1」，https://github.com/ChineseRyan/huoban/releases/tag/v0.7.1 ，2026-12-28T14:29:52Z 发布 |
| Release 资产 | `assets: []`（纯网页版，无 zip / `.sha256`）；`targetCommitish: main` |
| GitHub Pages | `gh-pages` 提交 `15868d2`（`网页版同步 0.7.1：由 main 3414c69 构建（版本号与 manifest）`），已推送并构建完成 |
| 线上入口 | https://chineseryan.github.io/huoban/ |
| 线上 manifest | sha256 `e29e750e91b9c93f17ed98064479080c3a902470f7980f055ece1985ea284c13`，`buildId=a4b1f058f2ce9907`，`phase=1f` |
| 远端 CI | main 运行 `52313123950` 五个 job 全绿；tag `v0.7.1` 运行 `52315573465` 成功；Pages 运行 `52316997453` 成功 |

## 发布前门禁与产物复核

以下检查在发布提交 `3414c69` 上使用开发机 Python 3.12 执行：

- 静态门禁：`ruff check --select F,E9,B .`、`check_complexity.py`、`check_source_assertions.py`、`check_version.py`（`版本一致：0.7.1`）、`check_portable_paths.py` 全过；`tools/smoke_test.py` 9/9 passed。
- 全量测试脚本：27 个 `tests/test_*.py` 逐个直跑全部退出码 0；其中 `test_web.py` 7/7 passed、0 skipped（含关于页静态数据构建用例与 Node 行为用例：关于页 API 不启动 worker、首屏就绪后自动后台预热一次），`test_gui.py` 210/210 passed、0 skipped，`test_kf8.py` 68/68 passed、0 skipped，`test_clean.py` 215/215 passed。
- wheel：`huoban-0.7.1-py3-none-any.whl`（3,163,171 B，sha256 `a1991d4b00e863117801094900a69062a5e16ac21efee8ed10d75a0a595b9a05`）通过 `check_package_assets.py --wheel-dir`，隔离安装后 `python -m huoban --help` 退出码 0。
- 网页构建：`tools/check_web_build.py` 通过，两次构建一致：68 个清单文件（磁盘含 `.nojekyll` 共 69 个）、manifest sha256 `eb708ab6e65814350f7774811cf178422002962b011addff80242d4bd14a7892`；构建产物无字体文件与 `fonts/` 目录，manifest 无 `fonts` / `fontBase` / `coverFonts` 键。
- 发布流程门禁：`tools/check_release_links.py` 与 `tools/cut_tag.py --dry-run` 通过，随后由 `tools/cut_tag.py` 建 tag。

## 发版前七条链路结论

| 链路 | 结论 | 说明 |
|---|---|---|
| 1 冷启动拖文件 | 机器半段绿；**人拖半段这条没验** | `test_gui.py` 注册 + 事件注入用例全过；未做人工双击后拖文件 |
| 2 偏好生效 | 绿 | 机器用例全过 |
| 3 输出到指定目录 | 绿 | 机器用例全过 |
| 4 同名冲突 | 机器半段绿；**人看弹窗长相这条没验** | 逻辑用例全过；未人工看弹窗长相 |
| 5 原稿安全 | 绿 | `test_writes.py` 6/6、`test_epub.py` 54/54 |
| 6 Kindle 可用 | **人工未验** | 未做 KPW3 实传；本版未宣称此条通过 |
| 7 打包完整性 | **跳过（纯网页版不适用）** | 纯网页版无桌面 zip 资产；网页版以构建可复现自检与线上核验代替 |

## 发版后 Pages 与线上核验

- `gh-pages` 以本次 `tools/build_web.py --base /huoban/` 的干净构建目录整体替换站点内容，提交 `15868d2` 并推送。
- `gh api repos/ChineseRyan/huoban/pages/builds/latest`：`status=built`，`commit=15868d2e8fc22da661b4f49276c1cdd539bd8556`，无错误。
- 直接抓取线上文件核验：
  - `https://chineseryan.github.io/huoban/huoban/__init__.py` 为 `__version__ = "0.7.1"`；
  - `web/manifest.json` 的 sha256 与本地 gh-pages 构建完全一致（`e29e750e91b9c93f17ed98064479080c3a902470f7980f055ece1985ea284c13`），`buildId=a4b1f058f2ce9907`，无 `fonts` / `fontBase` / `coverFonts` 键；
  - `index.html` 注入的 `buildId` 为 `a4b1f058f2ce9907`，`about` 静态配置含 `version: 0.7.1`、三条正式外链、`maxInputMb: 50` 与三档 `azw3Ticks`；
  - 线上 `web/boot.js` 含静态关于页应答（`STATIC_ABOUT`）与后台预热（`warmupEngine`）。

## 收尾

- 本版不改图标、界面结构与产物格式；桌面端代码与界面未变，仅网页版关于页加载链路与启动预热调整。
- `todo/` 未在本发布窗口改动。
