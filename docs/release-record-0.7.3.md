# 0.7.3 发布记录

本文记录 0.7.3 的发布结果、发布前门禁与发版后 GitHub Pages 核验。发布日期：2026-12-31。本版为纯网页版修复版本（延续 0.7.0–0.7.2 口径，无桌面 zip 资产）。

## 发布结果

| 项目 | 结果 |
|---|---|
| 源码版本 | `huoban/__init__.py` `__version__ = "0.7.3"`；`CHANGELOG.md` 最新条目 `## [0.7.3] - 2026-12-31` |
| 版本/修复提交 | `129e91c`（`0.7.3：修复清洗误删卡死、复核与封面状态竞态及网页版稳定性问题`） |
| 发布提交 / tag 指向 | `129e91c0d82fdf48a20ddea4adbe96e08e368911` |
| `main` | 已推送；打 tag 时远端 `main` 与本地 HEAD 均为 `129e91c`（含此前未推的 `54d05e8` 文档提交） |
| tag | annotated tag `v0.7.3`，已推送；tag 对象 `aaf9ea09a9bb8c8fc9aeec51736e6936005aedcd`，指向 `129e91c`；`git show v0.7.3:huoban/__init__.py` 为 `0.7.3` |
| GitHub Release | 「活板 0.7.3」，https://github.com/ChineseRyan/huoban/releases/tag/v0.7.3 ，2026-12-31T04:24:09Z 创建 |
| Release 资产 | `assets: []`（纯网页版，无 zip / `.sha256`）；`isDraft=false`、`isPrerelease=false`；`targetCommitish: main` |
| GitHub Pages | `gh-pages` 提交 `a87cd4a`（全哈希 `a87cd4a9f5cc4596856f1075cdc3fe20709a2309`，`网页版同步 0.7.3：由 main 129e91c 构建（版本号与 manifest）`），已推送并构建完成 |
| 线上入口 | https://chineseryan.github.io/huoban/ |
| 线上 manifest | sha256 `7b2da66c8595744884028a5d321951880d35923946e01620b681a364d64dca1c`，`buildId=e2901bd967bd3b44`，`phase=1f`，manifest 12,170 B |
| WorkBuddy 备用入口（可选） | 状态：**已发布**（2026-12-31 15:18 +08 通过 `workbuddy_sites_deploy` 对原应用做更新部署）。`appId=wbapp_d1E2J7K5PaO5G8oVw6YM2o`，链接与 sharecode 与 0.7.2 完全相同：https://huoban.app.workbuddy.host/?sharecode=5XQQY44XKQ ；服务端返回 `linkChanged=false`、`firstPublish=false`、`status=published`；线上 `web/manifest.json` sha256 `d89da80980bbc12063840aeaea116ecafaf27c5d736f43ad3ef1dc2bd101d6bd`、`buildId=e2901bd967bd3b44`，真浏览器拖书导出核验通过。依赖平台与有时效的会话 Cookie，可能失效，以 GitHub Pages 主站为准 |
| 远端 CI | `main` 运行 `52899225952`（`129e91c`）五个 job 全部成功；tag `v0.7.3` 运行 `52900976897` 成功（含 `--require-tag` 与桌面 onedir 自检）；Pages 构建运行 `52901046852` 成功 |

## 修复来源与范围

本版源于对全仓的一次整体审查（核心清洗、EPUB/AZW3 导入导出与写盘、桌面 GUI Python、前端 `ui.html`、网页版 `web/`、测试与 CI 工程）。修复全部按先加回归用例确认失败（红）、再实现转绿执行，共新增多组 `case_*` 与独立测试脚本 `tests/test_web_session.py`。主要修复：

- **写盘与原稿安全**：桌面 `export_kf8` 原先可被传入原稿 TXT 路径直接覆盖（已实测复现，属铁律问题）；现强制 `.azw3` 后缀，保护所有会话原稿与授权输入（含硬链接别名），非本程序已授权产物的已存在目标拒绝静默覆盖。导入 EPUB 正文插图避让磁盘已有同名文件，不再覆盖或跨书串图；`--images` 指到输入所在目录按 CLI 注释承诺拒绝（exit 2）。CLI `clean`/`reflow` 写盘前整体预检目标，冲突/写盘失败统一退出码 2、无 Traceback，并只清理本次新建的文件。
- **清洗误删与卡死**：长装饰符行 `strip_frame` 由回溯正则改线性扫描（800 字符由约 3s 降至亚毫秒级）；⑤ 含 URL 广告分支补句末标点门槛，`手打`/`校对` 日常多义词收紧到固定广告搭配，6 条正常句不再整行误删；行内广告在感叹号后接正文小句时改窄切，不再吞掉正文；孤立代理字符在清洗入口替换为 `U+FFFD`；`_parse_adjust` 区间钳制与禁则跨空行人工断开命中统计口径修正。
- **脱敏**：补 `numbering.groups[].name` 形状替换与 200 字内引文脱敏，真实 `diagnose()`/`clean_text()` 产物测试不漏秘密串。
- **EPUB / KF8 性能与异常契约**：`epubread` 正文解析去掉每次关块的 `self.items` 全表回扫（2 万段由实测约 16.5s 降到约 0.5s）；KF8 切片改定长窗口消除 O(N²) 复制；KF8 补 PalmDB 16 位记录上限检查，底层 `RuntimeError`/`LookupError`/`struct.error` 等包装为 `Kf8Error`/`Azw3Error`；畸形 XML 未知编码 `LookupError` 统一转业务错误；EPUB 转义统一剔除非法 XML 控制字符。
- **复核与 GUI 状态一致性**：`gui/review.py` 分组下发全量 `picked`，前端只在首次载入新结果时播种勾选、翻页不重播种（修前取消 1 行会丢后 60 行保护，全不选翻页会被重新勾回，均已实测复现）；桌面与网页 `apply_adjust` 改为重洗成功后才提交新 `adjust` 与 `result`，取消/失败保留旧状态与原中间文件；`discard` 拒绝运行中非空闲会话；去掉 worker 异常分支的 `traceback.print_exc()`；授权输入缓存改 FIFO 淘汰。
- **前端与网页桥**：封面预览引入单调序号与失效清理，点「不要封面」/「换一个」不再被慢回包推翻，防抖定时器同步清理并补 `.catch`；校定按钮 `.go` 在换屏与失败分支复位，330ms 转场定时器离开即清；网页导入对齐桌面的后缀、0 字节与 50MB 校验；`discard_session` 清理 MEMFS 会话目录（带路径防穿越校验）并由主线程释放缓存字节；`cover_source` 落进会话目录保证回退重归一化可读；`rpc` 默认 120s 超时、`internalCall` 60s 超时且清理定时器；忽略旧 worker 实例迟到消息；主线程 RPC 在 worker 内串行排队执行（`internal_result` 直接路由不进队列，无自死锁）；成书 `modified` 改用源文件 `lastModified`，`outputs_for` 透传 `azw3`，`r-title` 悬停不再显示 `[object Object]`。
- **工程门禁**：复杂度棘轮 `BASELINE_TOTAL` / `baseline_total` / `max_exemptions` 收紧至 116，并要求 `max_exemptions == len(entries)` 杜绝上限留回升空间；Pyodide 下载网络异常也清理 `.part` 且网页构建不计入/不拷贝 `.part`；CI 四个 job 增加 `timeout-minutes`；`.gitignore` 忽略 `.wbapp_*.genie` 与 `.workbuddy/`。

## 发布前门禁与产物复核

- 静态门禁：`ruff check --select F,E9,B .`、`check_complexity.py`（current=116 / registered=116 / baseline=116）、`check_source_assertions.py`、`check_portable_paths.py`、`check_version.py`（`版本一致：0.7.3`）全过；`tools/smoke_test.py` 9/9 passed。
- 全量测试：28 个 `tests/test_*.py` 逐个 `python -B` 直跑（禁 pytest）与冒烟全绿。首轮直跑中 `test_gui.py` 的 `case_ui_meta_outdir_text_is_optically_centered` 曾出现一次 0.5px 墨迹居中失败（223/224）；随后单独连跑 `inkmeta` 5 次中线差完全一致且全绿（0.1263 / -0.3 / -0.4262），完整复跑 `test_gui.py` 得 224/224 passed、0 skipped，随后 `check_release_links.py` 在本地预检、`cut_tag.py --dry-run`、`cut_tag.py` 中又连续 3 次完整跑过 `test_gui.py`，远端 `main` CI（含 `browser-e2e` 的 `inkmeta`）亦全绿。判定为截屏瞬态抖动而非布局回归（本版 `ui.html` 改动全部在 `<script>` JS 段，未改 CSS/输出到结构）。
- 网页构建：`tools/check_web_build.py` 两次全新目录构建一致（manifest sha256 `d89da80980bbc12063840aeaea116ecafaf27c5d736f43ad3ef1dc2bd101d6bd`）。Pages 发布构建用干净目录 `--base /huoban/`：68 个构建条目、磁盘含 `.nojekyll` 共 69 个文件、19,024,336 B、manifest sha256 `7b2da66c8595744884028a5d321951880d35923946e01620b681a364d64dca1c`、`buildId=e2901bd967bd3b44`，无 `fonts/` 目录与 `fonts`/`fontBase`/`coverFonts` 字段。
- 构建踩坑记录（重要）：在 Windows Git Bash 直接执行 `--base /huoban/` 会被 MSYS 路径转换成 `/G:/software/Git/huoban/`；第一次预构建因此作废到 `backups/`（未上线），改用 `MSYS_NO_PATHCONV=1` 重新输出到全新干净目录并全树检查无 `/G:` 字符串后才用于 `gh-pages`。
- 发版链路：`check_release_links.py`、`tools/cut_tag.py --dry-run`、`tools/cut_tag.py` 全部通过；自动项全绿，人工项（第 1、4 条人拖/人看弹窗半段，第 6 条 Kindle 真机）按既有口径保留，第 7 条因纯网页版无 `dist/huoban/huoban.exe` 按跳过处理（与 0.7.0–0.7.2 相同）。

## 发版后 Pages 与线上核验

- `gh-pages` 在独立临时 worktree 里整体替换站点根为本次干净构建（保留 `.nojekyll`，顶层结构与 0.7.2 一致），提交 `a87cd4a` 并推送；`gh api repos/ChineseRyan/huoban/pages/builds/latest` 实测 `status=built`、`commit=a87cd4a9f5cc4596856f1075cdc3fe20709a2309`、无错误。临时 worktree 与临时本地分支已清理。
- 直接抓取核验：`https://chineseryan.github.io/huoban/huoban/__init__.py` 为 `__version__ = "0.7.3"`；`https://chineseryan.github.io/huoban/web/manifest.json` 实际内容 sha256 为 `7b2da66c8595744884028a5d321951880d35923946e01620b681a364d64dca1c`，与本地 Pages 构建逐字节一致。
- 真浏览器（无头 CentBrowser + Playwright）对线上 `https://chineseryan.github.io/huoban/` 实测：
  - 关于页 `.ab-ver`、`app_info().version`、引擎 `info().huobanVersion` 均为 `0.7.3`，Pyodide `314.0.8`，`buildId=e2901bd967bd3b44`；`guiLoaded` 含全部 5 个 `gui.*` 模块，Pillow/fontTools 加载 ok。
  - 真实 `DragEvent('drop')` 拖入 4 章、含 8 行网址水印广告的脏 TXT（`lastModified=2026-12-28T08:30:00Z`）→ 进入 result → 复核页点「校定」进 meta → 点「付梓」0.31s 进完成页 → 点击下载拿到 `线上核验样本.epub`。文件 10,265 字节，sha256 与 `job_poll` 产物一致，`zipfile.testzip()` CRC 全过，含 `mimetype`（内容精确为 `application/epub+zip`）、`META-INF/container.xml`、`OEBPS/content.opf`、`OEBPS/nav.xhtml` 与 4 个章节文件，4 句样本正文 4/4 命中；`payload.modified` 已正确为源文件 mtime。
  - 线上复测封面竞态修复：人为将真实 `preview_cover` 回包延迟 1.5s，点「自动生成」后 40ms 点「不要封面」，3 秒后封面仍未复活（`btn-cover-auto` 无 `.on`、封面框无 `img`）。
  - 全程 `pageerror=0`、`unhandledrejection=0`、`console.error=0`、`console.warning=0`、`requestfailed=0`、HTTP ≥400 为 0。
  - 环境观察：本机直连 GitHub Pages 带宽仅约 16–90 KB/s，完全冷下载 Pyodide（wasm 约 9.6MB）会超过本次新加的 `rpc` 120s 默认超时，boot 按预期返回 `rpc_timeout` 而非永久悬挂（此时无报错）。用浏览器主线程把同一线上 URL 资源先写入浏览器 HTTP 缓存（约 205s）后，引擎冷启动实测约 28s 正常完成。国内慢网首次访问体验依赖浏览器缓存命中，属网络带宽现状，非代码回归。

### WorkBuddy 备用入口更新部署与线上核验

- 构建：将 `0.7.2` 旧 `dist/web-workbuddy` 先移入 `backups/trash-20261231/` 备份，再用 `MSYS_NO_PATHCONV=1 python -B tools/build_web.py --out dist/web-workbuddy` 在原绑定路径重建默认相对 base 的干净产物：`__version__ = "0.7.3"`，68 个构建条目（磁盘含 `.nojekyll` 共 69 个文件）、19,024,350 B、`buildId=e2901bd967bd3b44`（与 Pages 同源同构建指纹）、manifest sha256 `d89da80980bbc12063840aeaea116ecafaf27c5d736f43ad3ef1dc2bd101d6bd`，无 `fonts/` 目录与字体字段。
- 发布方式：在 WorkBuddy 桌面端会话中调用官方 `workbuddy_sites_deploy` 工具，参数 `action="deploy"`、`directory="G:/wish_project/txt2epub/dist/web-workbuddy"`、`language="static"`、`appId="wbapp_d1E2J7K5PaO5G8oVw6YM2o"`、`appName="活板"`、`domainPrefix="huoban"`、`userAskedToPublish=true`。日志确认 `kind=existing-application`，复用原云端沙箱 `fsmacmfjhwvuc4vhyvlxyelvepd5c5wa575w5w26` 与部署会话 `2137713071945445376`；上传约 10.7 MB 压缩包后在沙箱内重启 `python3 -m http.server 3000` 并发布成功（全程约 10.2s）。`applications/publish` 返回 `linkChanged=false`、`firstPublish=false`、`name="活板"`，链接与 sharecode 与 0.7.2 完全相同。相关日志追加在 `~/.workbuddy/logs/sites/sites-deploy-20261229.log`（该日志文件按客户端进程启动日命名）。
- 线上 HTTP 核验：带完整分享链接访问返回 200 并下发 `__wb_rsc` 会话 Cookie；随后请求 `/web/manifest.json` 内容 sha256 为 `d89da80980bbc12063840aeaea116ecafaf27c5d736f43ad3ef1dc2bd101d6bd`（与本地构建一致）、`/huoban/__init__.py` 为 `__version__ = "0.7.3"`、`/pyodide/pyodide.asm.wasm` 返回 200 且 `Content-Type: application/wasm`；不带 sharecode 直访首页返回 403（符合平台预期策略）。
- 线上真浏览器核验（Playwright + 无头 CentBrowser 打开完整分享链接）：首页 HTTP 200，首屏 DOMContentLoaded 0.69s，引擎启动 6.36s（Pyodide `314.0.8` / Python `3.14.2`，Pillow 与 fontTools 均加载成功）；关于页 `.ab-ver`、`app_info().version`、`info().huobanVersion` 均为 `0.7.3`，`buildId=e2901bd967bd3b44`。真实拖入 4 章含网址广告行的 UTF-8 TXT → 复核 → 校定 → 付梓 → 下载拿到 `备用站核验样本.epub`（10,278 B，ZIP CRC 全过，含 `mimetype`/`META-INF/container.xml`/`OEBPS` 与 4 个章节文件，4 句样本正文 4/4 命中）。全程 `pageerror=0`、`unhandledrejection=0`、`console.error=0`、`requestfailed=0`、HTTP ≥400 为 0。

## 固定口径与收尾提醒

- 桌面 CLI/引擎层修复（清洗、EPUB/KF8、写盘预检等）已进入源码与网页版；本版按纯网页版口径未发布新的本地桌面 zip（`dist/` 旧版本 zip 原样保留）。需要桌面发行包时另行从 `v0.7.3` 构建验证。
- 审查中未纳入本版的工程改进建议（非线上 bug）：源码文本断言门禁的正则改 AST 判定、`requirements-ci.lock` 补齐传递依赖（如 `clr_loader`）与构建后端锁定、wheel 资产门禁改全量素材核对、`smoke_test.py` 临时目录清理与基线测试 `backups/` 残留治理、Web 胶水层私有函数提炼为公开服务模块。已口头汇报开发者，未擅自改动 `todo/`。
- WorkBuddy 备用入口本次已更新至 0.7.3 并复用原链接；若后续平台会话 Cookie 过期或链接失效，按双平台规范重新打开完整分享链接或重新发布即可，权威版本始终以 GitHub Pages 主站为准。
- 决策笔记：写——收紧了广告判定规则（⑤/⑥ 与行内广告窄切口径），已写私有库 `docs/notes/ad-judgment-and-inline-cut-tightening.md`；其余修复不改产品判定规则。
