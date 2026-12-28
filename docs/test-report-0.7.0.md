# 0.7.0 测试报告

本报告记录 0.7.0「执行测试验证」阶段的功能、回归与关键场景验证结果，提交开发者验收与发版评审。测试依据为 `docs/scope-0.7.0.md`、`docs/test-plan-0.7.0.md` 与主仓库只读需求 `G:\wish_project\txt2epub\todo\0.7.0.md`；本阶段未修改 `__version__`、`CHANGELOG.md`、`todo/`。

## 测试环境

- 系统：Windows；开发机 Python 3.12.1（ruff、fontTools、Pillow、pywebview 可用）。
- Node：`G:\software\nodejs\node.exe`（真实 `node.exe`，避开 `.CMD` shim）。
- 浏览器：Playwright Chromium（`ms-playwright\chromium-1228\chrome-win64\chrome.exe`）；本机 Edge 因 IFEO 配置不可用。
- 网页运行时：主仓库 `G:\wish_project\txt2epub\backups\pyodide-314.0.8`。
- 隔离：统一使用临时 `HUOBAN_PREFS_PATH` / `HUOBAN_WORK_ROOT` / `HUOBAN_FONT_PLUGIN_DIR` 与临时 `LOCALAPPDATA`，未读写真实用户偏好或字体插件目录；`tests/test_prefs.py` 的默认目录用例单独在未设 `HUOBAN_PREFS_PATH`、临时 `LOCALAPPDATA` 下运行。

## 自动化与门禁结果

以下命令均在最终代码上重跑并通过：

| 检查项 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `python -m ruff check --select F,E9,B .` | PASS |
| 复杂度棘轮 | `python -B tools/check_complexity.py` | PASS，无新增或过期豁免 |
| 源码断言棘轮 | `python -B tools/check_source_assertions.py` | PASS |
| 版本一致性（开发期仍为 0.6.1） | `python -B tools/check_version.py` | PASS |
| 纯标准库路径检查 | `python -B tools/check_portable_paths.py` | PASS |
| 全部测试脚本逐个直跑 | `python -B tests/test_*.py` | 全部退出码 0；`test_gui.py` 含浏览器场景全过、无 skip。订正（2026-12-28 评审复核）：初跑 `test_kf8.py` 的 `calibre-field-sample` 跳过原因是 worktree 缺样本 `backups/azw3-20261027/t3/书_gui/测试书.azw3` 而非未装 Calibre（本机 Calibre 在 `G:\software\calibre\`，Calibre 读回用例当时已真跑通过）；补拷该样本目录后重跑 `test_kf8.py` 为 `68/68 passed, 0 skipped` |
| 端到端冒烟 | `python -B tools/smoke_test.py` | PASS |
| 网页构建可复现 | `python -B tools/check_web_build.py --pyodide <Pyodide 目录>` | PASS，双构建 manifest 一致，产物无 `fonts/` |
| 清洗基线核对 | `python -B tools/clean_baseline.py check` | PASS，全部 448 个样本与基线一致、0 变化、0 出错 |
| 纯标准库 Linux 口径模拟 | 无第三方包 venv 下 `import huoban.cli`、`tests/test_cli.py`、`check_portable_paths.py` | PASS |
| wheel 构建与资产检查 | `pip wheel . --no-deps -w <临时目录>`、`check_package_assets.py --wheel-dir <目录>` | PASS，wheel 含 `huoban/plugins/` 与 GUI 资源 |
| wheel 安装后 CLI | 隔离 `--target` 安装后 `python -m huoban --help` | PASS |
| 桌面 PyInstaller onedir | `python -m PyInstaller build/gui.spec --noconfirm --clean` | PASS，`_internal/fonts/` 不存在，`check_package_assets.py --dist` PASS |
| 桌面启动自检 | `dist/huoban/huoban.exe --selftest` | PASS，`huoban-selftest.json` 各步 `ok=true` |
| 自检反向注入 | 复制发行目录并移除 `_internal/gui/ui.html` 后 `--selftest` | 退出码非 0、`resources=false`，自检未被改松 |

## 关键场景验证

### 字体插件与网页真实浏览器链路

- 桌面 `test_fonts.py` 覆盖显式角色、`fsType` 矩阵、坏文件拒绝、单角色降级、空选择逐字节等价、`fontTools` 缺失降级、受管副本与配置损坏降级，以及新增的默认目录解析与 `config.json` 路径穿越拒绝用例。
- 真实 Chromium + Pyodide（本地静态服务带 `Cache-Control: public, max-age=600`）实测：
  - 无 `HUOBAN_FONT_PLUGIN_DIR` 外部依赖时 `index.html` 正常加载，`info()` 返回 `phase=1f`、`workerVersion=1f`、`buildId`；主界面停留在 `view-drop`，无控制台错误与页面异常。
  - IndexedDB 注入 `body`/`heading`/`kai` 三份临时字体后 `fonts=true` 成功嵌入对应字体条目；`font_details` 记录 `source:'indexeddb'`，`fonts_transfer_size=0`；`fonts=false` 时完全忽略 IDB 字体且无字体告警。
  - 删除 `heading` 记录后重建仅保留 `body`/`kai`；把 `kai` 的 `sha256` 改成错误值后仅该角色降级并产生告警，EPUB 正常产出。
  - 同一字体文件同时用于 `body` 与 `kai` 时包内只有一份 `OEBPS/Fonts/serif.ttf`，但两角色 `@font-face` 与明细均保留。
  - `fonts=true` 且 IDB 为空时成功返回无字体 EPUB，不报硬错误；worker 内模拟 IndexedDB 不可用时成功降级并带「字体插件读取失败……所有角色退回系统字体回退链」告警，主线程无致命错误。
  - 复核页在有/无可用 `body` 时分别返回 5 组 / 4 组；在会话中注入字体后重新调用 `review` 缓存自动失效，组数从 4 组切换为 5 组。
  - 全程请求日志无任何 `/fonts/` 请求、无外网请求；worker、manifest、`huoban/plugins/fonts.py` 等模块 URL 均带 `?v=<buildId>`。

### 网页封面 Canvas 与缓存击穿

- 真实 Chromium 预览自动封面：返回 `data_url` 可解码为 600×800 PNG，`look`/`look_key` 与 `text_ops` 包含完整标题与作者；固定同一 `look` 换成另一标题后，合成图像素哈希与前景像素分布明显变化，证明文字层实际绘制而非只返回底图。
- 用预览返回的 `look` 走自动封面打包：EPUB 内封面图字节 sha256 与 `cover_artifacts.cover_png_sha256` 一致，封面页在 OPF 中登记；模拟 `composeCoverText` 抛错后打包仍成功并回退无封面，不报硬错误。
- 两代构建缓存验证：先用代际 A 加载并进入 HTTP 缓存，服务端切换为改动源码后的代际 B，用同一 profile 普通刷新（不清缓存、不忽略缓存）：页面与 worker 均读到新版 `huobanVersion`，新 worker/manifest/模块请求都带新的 `?v=<buildId>`，未出现新旧混代，仍无 `/fonts/` 请求。

### 阅读器兼容与清洗基线

- `test_epub.py`、`test_epubread.py`、`test_kf8.py` 覆盖 `<p class="para">`、`.para` 单边段距、无裸 `p` 正文规则、无 `vh`/`vw`、图片无 `max-height:95vh`、`body` 无底部 padding；KF8 正文流剥除正文行高且无 `.para` 回归；自家 EPUB 回读将 `para` 识别为普通正文。
- 清洗正例/反例/幂等/EPUB 单段覆盖由 `test_clean.py` 全过；行首禁则标点跨空行并回、人工断开/冻结/标题/广告/分隔线边界均有回归断言。
- `tools/clean_punct_diff.py` 与基线核对：修复并行临时文件同名竞态后重新核对，448 个样本全部一致，未发现非预期变化。

### 桌面打包与手动注入等效验证

- PyInstaller onedir 中无 `_internal/fonts/` 与散落字体母版；`huoban.exe --selftest` 的 `imports`、`resources`、`fonts`、`pipeline` 均通过，pipeline 自检内验证了「有插件字体真嵌入」与「无选择时 `fonts=true` 正常降级出包」；移除 `ui.html` 的反向注入按预期失败。
- 桌面打包链的字体插件路径同时由 `test_fonts.py`、`test_gui.py` 的后端/界面场景与 `test_launcher.py` 覆盖；未在打包 GUI 中新增任何公开字体入口或插件 UI。

## 测试期发现并修复的缺陷

| 缺陷 | 现象与根因 | 修复 | 复测 |
|---|---|---|---|
| 复杂度门禁红 | `huoban/plugins/fonts.py::resolve_selection` 分支数超阈值且未登记 | 拆出 `_resolved_config`、`_resolve_role_copy`，保持行为不变 | `check_complexity.py` PASS，`test_fonts.py` 全过 |
| 网页阶段标识不一致 | worker 已是 `phase=1f`，但 `web/boot.js` 与 `tools/build_web.py` 的 manifest 仍写 `1e`，真实页面 `info()/capabilities` 返回旧版本 | 统一改为 `1f`，`test_web.py` 增加 manifest 阶段断言 | 真实浏览器 `info`/`app_info`/`HuobanWeb.version` 均为 `1f` |
| 复核缓存不随字体注入失效 | 同一会话先做 4 组复核再向 IDB 注入 `body`，`gui.review` 缓存仍返回 4 组，`_review_font_payload_error` 报「缺字组未生效」 | `web/py/web_api.py` 提供 `invalidate_reviews`，worker 在 `review` 前调用 | 注入后复核由 4 组正确变为 5 组，无硬错误 |
| 清洗基线核对并行竞态 | `clean_baseline.py` 并行处理同名 `out.epub` 时共用 `reflow-txt/out.txt` 互相覆盖，曾把一例样本基线写成 0 章，`check` 出现一增一减假变化 | 临时 TXT 文件名加入完整路径哈希隔离；恢复被误写的样本基线指纹 | `clean_baseline.py check` 448 本全一致、0 变化；`test_clean_baseline.py` 全过 |
| 旧测试场景失效 | `tools/e2e_ui.py` 的 `buildargs` 仍按 0.4.6 前「两趟 + 点击 `m-fonts`」判，实际场景已改为单趟且 `m-fonts` 已删除，main 上即红 | 判据改为「一次 build_epub 且 `meta.fonts` 为 `None`」，与 0.4.6 起「内嵌只听偏好页」契约一致 | `e2e_ui.py --only buildargs` 通过 |

决策笔记：不写。本阶段修复均为复杂度门禁拆分、网页阶段/复核缓存一致性、核对工具竞态与过期测试判据，不改变阅读器、字体或许可判定规则。

## 已知限制与未闭环项

- **阅读器真机项**：Kobo 为「清除已知高危诱因，未做用户原书与真机保证」；微信读书墨水屏与掌阅 Tango 2S 为「未经真机复测」。开发者明确验收前不宣称真机修复完成或关闭 BUG。
- `test_kf8.py` 的 `calibre-field-sample` 初跑因 worktree 缺样本文件跳过（非缺 Calibre，Calibre 本机已装在 `G:\software\calibre\`）；评审阶段补拷样本重跑已 `68/68 passed, 0 skipped`。
- `tools/e2e_ui.py` 的 `atoms` 场景（③ 校定与 ④ 付梓右缘对齐）在当前基线 `main` 上同样报 2px 差异，未纳入 CI `browser-e2e` 必需场景，属于既有界面量测债务，非 0.7.0 引入；建议另开界面修复，不影响本次发版门禁。
- 真实浏览器 Pyodide + IndexedDB + Canvas 验证本次由临时 Playwright 驱动脚本完成，未新增入库的 `tools/e2e_web.py`，CI 也未挂网页真浏览器 job；后续可将其固化为可选/CI 步骤，防止网页链路回归只靠人工验证。
- 按范围基线说明，0.7.0 的阅读器 CSS 与 `<p class="para">` 修复必然使普通 EPUB 与 0.6.1 snapshot 字节不同；本次按 `docs/test-plan-0.7.0.md` 的同构建等价判据核验（`fonts=true` 空选择与 `fonts=false` 逐字节一致、桌面/网页同条件一致等），未把旧 0.6.1 哈希当 0.7.0 断言。

## 发布建议

建议通过本次测试验证，进入「验收与发版评审」。发版前仍需开发者明确确认：一是上述真机项由开发者自行真机体验或明确接受「未经真机复测」口径；二是确认 0.7.0 纯网页版无桌面 zip 资产口径后，按 `docs/release-package.md` 与 `docs/test-plan-0.7.0.md` 的发版流程统一升级 `__version__`、写 `CHANGELOG.md`、推送并打 tag，再同步 `gh-pages` 并做线上普通刷新核验。本阶段未改版本号或 CHANGELOG，当前工作区版本号按开发期约定保持 `0.6.1`。
