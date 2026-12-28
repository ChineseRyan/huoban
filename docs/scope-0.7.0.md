# 0.7.0 范围与开发测试基线

本文是 0.7.0 开发周期内供「开发实现」与「制定测试计划」两条并行轨道共用的范围与基线约定。
条目原文与验收细则以本机 `G:\wish_project\txt2epub\todo\0.7.0.md`（`todo/` 不入 git，所有 worktree 读这个绝对路径）为唯一权威；本文不替代它，也不修改它。

## 版本目标

- **内部字体插件试点，界面零感知**：偏好页仍只有「内嵌字体」一个开关，不新增插件名、字体角色、文件选择、路径、预览或说明文案。
- **断掉随包字体**：发行包与网页版不再分发任何字体母版；桌面界面与封面、网页界面退回系统字体；网页不再从同源 `/fonts/` 拉母版。
- **补齐网页封面无中文字体方案**：按开发者拍板的甲方案，网页封面文字层改由浏览器 Canvas 用系统字体绘制，Pillow 只画底纹、纸感、几何装饰与背景。
- **修三项阅读器兼容问题**：微信读书墨水屏段间距过大、Kobo 原生阅读器卡 Loading 诱因、掌阅 Tango 2S 页底空白与「行首禁则标点被拆成新段」。

## 需求范围

### 字体插件内核与配置

- 新增内部包 `huoban/plugins/`（`__init__.py`、`fonts.py`）；`huoban/fonts.py` 收敛为校验、子集化、规划工具，`plan_fonts` 只收显式角色映射，不再扫描随包或系统字体目录替用户挑字。
- 角色固定 `body` → `heading` → `kai` → `extb`，分别对应 `huoban-serif` / `serif.*`、`huoban-sans` / `sans.*`、`huoban-kai` / `kai.*`、`huoban-extb` / `extb.*`；同一文件多角色只子集化一次、包内只放一份、各角色各一条 `@font-face`；`extb` 仍只在有扩展 B 字符且字体覆盖时嵌入，`unicode-range` 不变。诗词仍只用 `kai`。
- `@font-face` 只写 `url(...)`，删掉思源/霞鹜/花园明朝写死的 `local()` 链，保留各角色系统回退链占位符与既有缺字告警口径。
- 用户字体校验：`.ttf` / `.otf`（`.ttc` / `.otc` 按第 0 面，不能子集化则在导入/落盘前明确拒绝）；单文件上限 128 MB；拒零字节/非字体、无 `cmap`、`fontTools` 打不开；`fsType & (0x0002 | 0x0100 | 0x0200)` 一律拒绝；**废除 OFL 家族白名单限制**。
- 降级铁律「插件坏了，书不能坏」：单角色失败只跳过该角色、返回一条含文件名/角色/原因的人话告警，其余角色照常；全失败返回合法无字体 EPUB；`fontTools` 不可用整插件降级为无字体 + 告警。`fonts=False` 完全忽略配置；`fonts=True` 但选择为空时产物与 `fonts=False` 逐字节一致，且无 `font_plan`、无 `@font-face`、无字体告警。
- 桌面受管副本：默认 `%LOCALAPPDATA%\huoban\plugins\fonts\`，`HUOBAN_FONT_PLUGIN_DIR` 整目录覆盖；`config.json` 固定 `{"version": 1, "roles": {"body": {"name": ..., "sha256": ..., "file": "<sha256>.<ext>"}}}`；文件存 `files/` 下，原子写配置；只引用受管副本，原文件删除不影响成书，副本丢失/哈希不符单角色降级。不提供导入 UI 或公开 API。
- 网页插件配置走 IndexedDB（建议库 `huoban-plugin-fonts`、版本 1、store `fonts`），由测试/脚本注入；worker 在 `withFontLock` 内于每次 `prefs_sync` / `build` / `review` 前校验 sha256、字节数与大小上限后写入 `/work/_plugin_fonts/` 并把 `HUOBAN_FONT_PLUGIN_DIR` 指到那里；IDB 不可用/损坏/quota 失败只降级告警，不抛主线程错误页；全程不 fetch `/fonts/`、不读外网。

### 两端接线、CLI 与复核

- `huoban/epub.py` 的 `build_epub` / `write_epub` 增加显式 `font_selection` 参数，`fonts: bool = False` 保留为总开关；AZW3 继续吃同一份 EPUB，不改 KF8 内嵌逻辑。
- 桌面 `gui/jobs.py` 按 `effective['fonts']` 解析插件配置并传显式选择；`gui/prefs.py` 不新增键、不迁移或改写旧 `prefs.json` 的 `fonts` 值（桌面默认 `True`、网页默认 `False` 均不变）。
- CLI 新增 `--font-body` / `--font-heading` / `--font-kai` / `--font-extb` 与保留的 `--no-fonts`；默认 `fonts=True` 无角色路径时输出「未内嵌，只写系统字体回退链」，摘要字体计数按实际条目，显式坏路径留告警继续出书。
- 缺字复核：`missing_chars` 只读显式 `body` + `extb`；`gui.review._review_groups` 只在 `prefs.fonts` 为真且有可读 `body` 选择时追加「缺字」第 5 组，否则保持 4 组且正常打开。
- 网页 `web_api.py`：`fonts=true` 无选择或 0 字体条目成功返回，不再报 `fonts_embed_failed`；`prefs_sync` 不再返回 `fonts_fetch_failed`；`font_details` 记本地插件明细（`source:'indexeddb'` 等），`fonts_transfer_size` 为 0，`fonts_plan_ms` 口径保留，`fonts` 仍表示本次是否请求内嵌。
- `gui/api.py` 告警映射补稳定 code（或复用 `font_absent` / `font_not_ofl` / `font_subset`），单一失败只出一条人话告警。

### 断包字体与缓存击穿

- `gui/ui.html` 删顶部 `@font-face` 与相关启动注释/检测，走 `--serif` / `--sans` 系统回退栈并清理 `data-font-status` 残留；不改 `#pf-fonts` 文案、位置、交互；系统字体下重核像素量测补偿。
- 桌面封面 `PillowBackend` 去掉项目 `fonts/` 优先逻辑，只查系统字体目录（含用户字体目录），找不到中文字体沿用 `CoverError`；`gui/app.py` 注释与加载方式按实情改准。
- `tools/build_web.py` 删 `FONT_MASTERS`、字体必需源、`@font-face` 改写与 `FONT_CSS_OLD` 断言、manifest 的 `fonts` / `fontBase` / `coverFonts`；若拆出 `web/cover_canvas.js` 必须纳入静态清单与 manifest；`web/README.md`、`web/protocol.md` 同步（注明覆盖旧 `coverFonts`、母版与错误码口径）。
- 网页发版缓存击穿：给注入的 worker URL、manifest 与模块请求带随构建内容变化的查询参数（或内容哈希），保证 GitHub Pages `max-age=600` 下首次打开发新版。
- 桌面发行链：`build/gui.spec` 去字体与字体许可证 `datas`；`build/release_assets.py` 去 `REQUIRED_FONTS` / `FONT_LICENSES` 与 `DIST_ASSETS` 的 `fonts/*`；`.github/workflows/windows.yml` 去 `tools/fetch_fonts.py` 步骤（脚本文件可留作本地工具，但不得阻断无字体构建）；`docs/release-package.md` 可用性自查改为**包内不应出现 `_internal/fonts/`**；`README.md`、`docs/licenses/README.md`、`docs/design-assets.md` 同步口径（许可证原文留仓库作历史说明，不进包）。
- `gui/launcher.py`：`s_fonts` 不要求 `RELEASE_FONTS`；`s_pipeline` 用临时生成测试字体走内部插件（有 `fontTools` 时）并验证「无选择时 `fonts=True` 正常降级出包」，不再用 `available_fonts()` 门控。

### 网页封面 Canvas 文字层（甲方案）

- `gui/cover.py` 抽象可注入 `TextBackend`：`PillowBackend`（桌面）与 `PlanBackend`（网页，只产 `textOps`，不读字体文件）；版式、配色、队列、封底不动；`_audit` 对比度门禁（≥24px 3:1，其余 4.5:1）与禁则/英文不断词/竖排右起/孤字回收/装饰重影不审计规则沿用。
- `textOps` 指令契约固定：`{kind:'h'|'v', text, x, y, size, weight, family:'serif'|'sans', fill, tracking, stepRatio, align, deco}`。
- 浏览器度量由主线程 Canvas `measureText` 按 `(text, size, weight, family)` 批量一次桥接取回并缓存到 worker，禁止逐 token 往返；度量桥为内部桥，不进 `capabilities.methods`、不暴露给 `ui.html`；度量失败回退 CJK 全宽估算并留降级标记，不挡出书。
- 合成器 `composeCoverText(basePng, textOps, width, height)` 先画底图再用系统字体栈绘字（`serif` → `'Noto Serif SC', 'Songti SC', 'SimSun', serif`；`sans` → `'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif`），支持横/竖排、字距、字重、对齐、重影；Canvas 失败回退「无封面」照常出书。
- 预览对外仍返回原契约 `{data_url, look, look_key, ...}`，`gui/ui.html` 的 `showCoverImage`、「换一个」、原书封面分支零改动；打包时 `compose_cover` 内部 RPC 合成 PNG 写到 `/work/<sid>/cover.png` 走既有 `_cover_for_build`；封底仍纯 Pillow 零改动；预览 `look` 与构建 `coverLook` 指向同款。
- 确定性口径：网页 `cover_png_sha256` / `cover_pixel_sha256` 不再跨端比字节，改核 `look`、`textOps`、文字内容与对比度审计，并断言无 `/fonts/` 请求；桌面保持同参连画字节一致，`fonts=false` 无封面小书 EPUB 哈希基线不变。

### 阅读器兼容三项修复

依据决策笔记 `epub-eink-css-safe-subset.md` 与 `merge-leading-punctuation-lines.md`（在本机 `G:\wish_project\huoban-notes\notes\` 下），三者共用一次 `epub.py` CSS 改动：

- **`.para` 与 CSS 契约**：普通正文 `body` 映射输出 `("p", "para")`，`front-title` 特判优先，`verse`/`note`/标题/分隔不变；新增 `.para` 规则含 `text-indent: 2em; text-align: justify; text-justify: inter-ideograph; word-wrap: break-word; margin: 0 0 0.5em;`，不写 `line-height`、`orphans`/`widows`；删裸 `p` 正文规则块（`p.verse`、`p.note`、`p:not(.verse) + p.verse` 不动）；`body` 保留 `line-height: 1.8`，删 `padding-bottom: 2.5em` 及其过时注释；`figure.img img` 删 `max-height: 95vh` 留 `max-width: 100%; height: auto`，全 CSS 无 `vh`/`vw` 数值单位；非空 `@media (prefers-color-scheme: light)` 保留。`kf8.py` 预期不改但要跑 `test_kf8.py` 实证。
- **README 提示**：在根 `README.md` 的「设计原则」前新增无序号二级标题 `## 阅读器兼容提示`，大白话写 Kobo（可用 Calibre/kepubify 真正转换为 `.kepub.epub` 并先备份，不要只改后缀）、微信读书（调小行距档试试）、掌阅（调小段间距或页边距档）三条；不写内部类名/引擎术语、不写小说获取渠道。
- **清洗并段**：`huoban/clean.py` `_merge_fragments` 新增窄口径首字符表 `，。、；：？！”’」』）】》`（不含左引号、左括号、`—`、`…`）；`it` 与目标载体均非标题/广告/分隔线/冻结，`it` 非 `para_start`、`it.no` 不在 `merge_breaks`（人工断开与冻结绝对优先）；跨空行时先找空行前的合法正文载体，找不到则恢复/不弹空行节点并走原逻辑，绝不跨标题/广告/分隔线/章节焊接；拼接复用 `_join` 与 `normalize_quotes(normalize_punctuation(...))`，更新 `prev.text`/`prev.last_no` 与 `groups`/`absorbed`/`open_group`，不计入 `wrap_rejected`，合并后 `continue`；连续两次清洗幂等，EPUB 输出该处为 1 个不以逗号开头的 `<p>`。

## 明确不做

- 不开放任何插件/字体选择 UI、公开 API、js_api 方法或 `capabilities.methods` 条目；不碰 `prefs.json` 结构。
- 不做 `.ttc` 多面子集化（仅第 0 面能子集化才支持）；不按 OFL 白名单卡用户字体；不拆 `kai` 角色。
- 网页不做输出目录、打开所在目录、删原稿等桌面专属能力（沿用 0.6.0 边界）。
- Kobo 不改成默认 `.kepub.epub`、不注入 `koboSpan`、不盲拆用户章节、不删浅色 `@media`；不追收用户原书。
- 开发期不擅自升 `__version__`、不提前写 `CHANGELOG.md` 0.7.0 段落（见「发布约束与节奏」），不自行 push、合 `main` 或打 tag（Kettu 分支窗口约束）。
- 不改 `todo/0.7.0.md` 条目、不删条目、不归档（维护者只有需求肥鱼；归档须开发者验收后由写条目的窗口执行）。

## 验收标准

### 通用门禁（每次交付前）

- 新增判定规则与 bug 修法均在对应 `tests/test_<模块>.py`（或新增 `test_*.py`）有回归用例，**先跑未实现代码确认失败，再实现到绿**；只会通过的用例不算证据。同一命令两次结果不同必须连跑抓红，不许当绿。
- 全部 `tests/test_*.py` 逐个脚本直跑，末行 `N/M passed` 全过（skip 须逐条说明原因，不许用 skip 掩盖坏用例）；`python -B tools/smoke_test.py` 全过。
- 静态与 CI 门禁全过：`python -m ruff check --select F,E9,B .`、`python -B tools/check_complexity.py`、`python -B tools/check_source_assertions.py`、`python -B tools/check_version.py`、`python -B tools/check_package_assets.py`（wheel 与 dist 按模式）、wheel 安装后 `python -m huoban --help` 可跑。
- `python -B tools/check_web_build.py` 两次构建产物逐字节一致。

### 字体插件与断包专项

- `test_fonts.py` 夹具改用 fontTools 临时生成 TTF/OTF（含普通许可 `fsType=0`、`fsType` 各受限档、Ext-B 字体），不依赖 `fonts/` 或 `available_fonts()`；覆盖关闭忽略配置、空选择与 `fonts=False` 字节一致且无告警、各角色嵌入/回退链/STORED/manifest 顺序、同文件多角色一份、`fsType=0` 商业字体接受而受限拒绝、单角色失败单告警且其余照嵌、全失败出无字体 EPUB、缺 `fontTools` 降级。
- 受管目录导入/原子写/哈希校验/原文件删除仍可用/副本丢失与配置损坏降级均有测试；测试设 `HUOBAN_FONT_PLUGIN_DIR` 隔离，绝不写真实 `%LOCALAPPDATA%`。
- CLI `--font-*` 与默认不自动挑字、`prefs.json` 无新键不改写旧 `fonts:true`、告警 code 单条不重复、缺字组只在有可读 `body` 时出现（4 组 / 5 组切换）均有测试。
- `dist/web/` 不含字体文件、manifest 无 `fonts`/`fontBase`/`coverFonts`、页面无字体 `@font-face` URL，体积比 0.6.1 少约 79 MiB；网页 `fonts=false` 无封面小书 EPUB sha 与 0.6.1 基线一致；`fonts=true` 无 IDB 记录不报 `fonts_embed_failed`；IDB 注入后成功嵌入，伪造/损坏记录降级告警且不炸页面。
- 桌面 PyInstaller onedir 正常自检通过、缺 `ui.html` 反向自检失败，`_internal/fonts/` 不存在；手动注入三份字体生效正文/标题/诗词，删其中一份只退化该角色；确认界面仍只有原「内嵌字体」开关。EPUB 与 AZW3 在有/无插件字体两条路径都验证。

### 封面与阅读器专项

- `PlanBackend` 注入固定度量桩：九款版式 × 六套配色 + 9 背景 + 45 封底全产 `textOps`，标题/作者/副标题逐字不丢，折行/禁则/竖排与 `PillowBackend` 一致，`_audit` 拦低对比度，`PillowBackend` 同参两次字节一致。
- 真实浏览器场景：封面预览「换一个」与自动封面出书中文可见、`look` 与预览/构建一致、无 `/fonts/` 请求、无字体加载报错；界面像素量测在系统字体栈下重定判据。
- `test_epub.py` 新用例修前失败修后过；同步改写 `case_page_break_and_spacing` 等旧断言；`test_clean.py` 正例/反例/幂等/EPUB 单 `<p>`/合并计数覆盖完整；`test_clean_baseline.py` 基线变化逐条核对全部属「行首禁则标点并回」后才更新（附变化处数量与核对结论），有非此类误并就回头修规则。
- 阅读器真机口径：未真机复测必须在汇报里写「未经真机复测」；Kobo 项写「清除已知高危诱因，未做用户原书与真机保证」。开发者明确验收通过才算关闭。

## 发布约束与节奏

- **发版前置条件**：所有需求与 bug 经开发者明确验收；只有开发者明确说「发版」后才动版本号、GitHub 与 Pages（Kettu 工作流里后续发版步骤再执行 push/main/tag 动作）。
- **版本号与 CHANGELOG 同提交切换**：`tools/check_version.py` 强制 `__version__` 等于 CHANGELOG 最新 `## [x.y.z]`，因此提前写 0.7.0 段落或单独升版本号都会让 CI 红。发版提交同时把 `huoban/__init__.py` 改为 `0.7.0`、在 `CHANGELOG.md` 顶部加 `## [0.7.0] - <日期>`。
- **CHANGELOG 口径**：只写用户能感知的内容——字体内嵌改为内部插件试点、不再随包带字体、内嵌开关在未配置字体时走系统回退、网页封面文字改用浏览器系统字体绘制（均不暴露新入口），以及阅读器兼容修复（「修复部分阅读器上段间距过大、页底留白过大及插图排版导致的加载卡顿」「修正断句处以逗号开头被误分为两段」）；不写站点/渠道/公众号名；单个 bug 修完当时不写 CHANGELOG。
- **发行形态**：`todo/0.7.0.md` 发版节定为沿用 0.6.1 **纯网页版**口径——打 tag、建 GitHub Release（名「活板 0.7.0」，正文取 CHANGELOG 段落），**无 zip / `.sha256` 资产**；`release-link-checklist.md` 第 7 条标「不适用（纯网页版）」并写明原因。注意 CI `build-windows` job 仍会构建桌面 zip artifact 并跑自检，因此桌面打包链改造与自检仍是必过项；若开发者发版时要桌面 zip 资产，以其明确指令为准并补 CHANGELOG 包名句。
- **打 tag 顺序**：`__version__` 与 CHANGELOG 提交推送（到 `main`，须授权）→ 远端 CI 全部 job 绿（`python -B tools/check_remote_ci.py`，`cut_tag.py` 也会查）→ `python -B tools/check_release_links.py` → `python -B tools/cut_tag.py --dry-run` → `python -B tools/cut_tag.py 0.7.0`。tag 名 `v0.7.0` 必须指向 `__version__` 恰为 `0.7.0` 的提交。
- **发版后必做 Pages 同步（0.6.1 曾漏）**：`python -B tools/check_web_build.py` → 在独立的 `gh-pages` checkout 里跑 `python -B tools/build_web.py --out dist/web --pyodide <pyodide 目录>` → 提交并推 `gh-pages` → Pages 构建完成后核对线上 `huoban/__init__.py` 版本号与仓库一致、`web/manifest.json` 哈希与构建摘要一致，并用普通刷新（不清缓存）验证新 worker 与模块加载。
- 铁律：永不修改用户输入文件；样本、临时字体与输出都留在项目目录内或测试临时目录。

## 已核实的本机与仓库基线

以下结论均为本次在 `kettu/0-7-0`（基于 `main` 提交 `235b3b6`，源码版本 `0.6.1`）实跑或读码核实：

- **解释器与工具**：Kimi 会话里裸敲 `python` 会解析到 Kimi 托管 Python（无 `ruff`），用它跑 `check_complexity.py` 会因找不到 ruff 报 `current=0` 并把所有豁免判为 `STALE_EXEMPTION` 而失败。跑项目门禁与测试统一用开发机 Python：`C:\Users\Ryan\AppData\Local\Programs\Python\Python312\python.exe`（3.12.1，自带 ruff 0.17.6、fontTools、Pillow、pywebview），下文命令中的 `python` 均指它。
- **未改动代码的门禁实测**：ruff `--select F,E9,B` 全过；`check_complexity.py` PASS（注册豁免与现存违规一致）；`check_source_assertions.py` PASS；`tools/smoke_test.py` 全过（末行输出 `N/M passed` 且 `N=M`）。
- **未改动代码的测试实测**：除 `test_gui.py` 外全部测试脚本退出码 0。既有 skip 来源：本 worktree 没有 `fonts/` 目录，`test_fonts.py` 中依赖思源/Noto 母版的用例跳过；`test_clean_baseline.py` 的棘轮自证用例因本 worktree 缺 `backups/clean-baseline-050` 跳过（主仓库 `G:\wish_project\txt2epub\backups\clean-baseline-050` 有数据，需要时可复制到本 worktree 同名忽略目录）。`test_kf8.py` 较重，单次可能跑一分钟以上，超时要给足。
- **浏览器场景本机受限**：本机无 Chrome / CentBrowser，`CHROME` 环境变量未设；`test_gui.py` 浏览器用例当前因找不到浏览器而失败（报 `The command line is too long.`），`tools/e2e_ui.py` 不带 `--chrome` 直接报「找不到浏览器」。本机有 Edge（`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`），但试跑 `tick` 未在限定时间内产出结果，**Edge 可用性尚未验证**。测试轨道须先实测 `CHROME` 指向 Edge 是否可行，或向开发者确认可用 Chromium 路径；在解决前，浏览器项只能如实记「本机未验，待 CI `browser-e2e` 或开发者实测」，不得写成通过。
- **worktree 外的只读资料位置**（worktree 里未检出，勿误判为不存在）：
  - 需求清单：`G:\wish_project\txt2epub\todo\0.7.0.md`（只读）。
  - 决策笔记：`G:\wish_project\huoban-notes\notes\epub-eink-css-safe-subset.md`、`merge-leading-punctuation-lines.md`（主仓库 `docs/notes` 是指向该目录的软链接，worktree 里没有这个链接）。
  - 调研与照片/参考 EPUB：主仓库 `issue/0.7.0/`（未入 git，只读，不追收用户原书）。
  - Pyodide 运行时：主仓库 `G:\wish_project\txt2epub\backups\pyodide-314.0.8`（本地构建网页版用 `--pyodide` 指向它或复制到本 worktree `backups/`；断包完成后 `build_web.py` 不再需要 `fonts/`）。

## 关键风险与跨模块依赖

以下是读码核实、`todo/0.7.0.md` 未逐条展开的实现陷阱，两条轨道都必须避开：

- **wheel 漏打子包（0.6.1 同类事故）**：`pyproject.toml` 的 `[tool.setuptools] packages` 是写死的 `["huoban", "gui"]`，必须加 `"huoban.plugins"`，并在 `test_project_meta.py` / wheel 检查里钉住插件模块随 wheel 分发。改 `pyproject.toml` 和 CI workflow 时同步检查 `test_project_meta.py` 里钉旧 CI 步骤/包清单的用例。
- **核心库纯标准库契约**：CI `cross-platform-linux` job 不装第三方依赖就跑 `import huoban.cli` 和 `tests/test_cli.py`。`huoban/plugins/__init__.py`、`huoban/plugins/fonts.py` 与 `huoban/cli.py` 不得在模块导入期硬 `import fontTools` 或 `PIL`；`fontTools` 必须延迟导入并捕获不可用异常走降级。注意 `huoban/__init__.py` 也应保持轻量。
- **网页子包加载链三处断裂**：`tools/build_web.py` 的 `huoban_module_files` 只 `glob("*.py")` 且 `build_manifest` 的 `modules` 只写 `p.name`；`web/worker.js` 的 `SAFE_PY = /^[A-Za-z_][A-Za-z0-9_]*\.py$/` 直接滤掉带 `/` 的子路径，且写文件前只 `mkdirTree('/huoban')`。子包进网页必须同步改：
  - `build_web.py` 递归收集 `huoban/**/*.py`，`modules` 用相对 `huoban/` 的 posix 路径（如 `plugins/fonts.py`、`plugins/__init__.py`），并检查复杂度门禁（`collect_entries` 曾因复杂度拆过函数）；
  - `worker.js` 放宽 `SAFE_PY` 为安全相对路径（允许字母数字下划线与单个 `/` 层级，显式拒绝 `..`、前导 `/`、反斜杠），写文件前对每个 `dirname` 做 `py.FS.mkdirTree`；
  - 确认 `worker.js` 的 `optionalPackages` 中 `fonttools` 在网页插件启用路径确实被 `py.loadPackage` 加载。
- **缓存击穿参数 vs 可复现构建与 FS 路径**：
  - 查询参数版本值必须来自构建内容的确定性哈希（或源码版本 + 内容哈希），不能用当前时间戳或随机数，否则 `check_web_build.py` 双构建比对必红；
  - `worker.js` 里 `fetch` 用的 URL 与写进 Pyodide FS 的路径必须拆开（URL 带 `?v=...`，FS 路径不能带查询串），且检查 `resolveAsset` / `absUrl` 用 `new URL` 拼接带查询串相对路径时不会把查询串错误拼进子模块目录；
  - 用测试断言响应或请求 URL 带参数时，行为断言优先于源码文本断言。
- **复杂度与源码断言两道棘轮**：
  - `check_complexity.py` 的 C901 / PLR0912 豁免只减不增。`cover.py` 加 `TextBackend` 分支、`clean.py` `_merge_fragments` 加强制并段、`jobs.py` 加配置解析，都要拆成小函数，不能往已豁免的长函数里继续堆分支；
  - `check_source_assertions.py` 对每个 `case_*` 函数源码段匹配正则 `\bin src\b|\bnot in src\b|read_text\(\)`，豁免上限锁死在现有 4 条。新增 CSS/网页契约断言时：变量名用 `css`、`html`、`manifest_text` 等（别叫 `src`），文件读取放到 `case_*` 之外的辅助函数，直接断言函数返回的 CSS 字符串或 zip 内读出的字节。
- **桌面封面确定性与字体查找**：「桌面字节基线不变」指同参数连画两次逐字节一致（`test_cover.py` 现有判据），不是换系统字体后与 0.6.1 随包 Noto 画出的图跨字体逐字节相等（`todo` 已允许系统字体回退）。去掉 `_font_dirs` 随包首项后，保留用户字体目录 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`；`_FONT_FALLBACKS` 末尾的 `simsun.ttc` / `msyh.ttc` 兜底别删。`platform_layer.font_dirs` 同时被 `huoban/fonts.py`、`gui/cover.py` 使用（`gui/launcher.py` 还读 `cover._font_dirs()`），改签名或行为前查全调用方并更新启动自检。
- **CSS 改动的外溢断言**：正文从裸 `<p>` 变 `<p class="para">`、段距与图片规则变化后，不只 `test_epub.py` 受影响——`test_epubread.py`（reflow 回读自家 `<p class="para">` 须当普通正文）、`test_azw3.py` / `test_kf8.py`、冒烟测试与 `test_gui.py` 里按 `<p>` 计数或匹配裸标签的断言都可能红。测试轨道先全局搜 `<p>` / `padding-bottom` / `orphans` / `95vh` 相关断言列成清单，实现轨道按同一份清单一次改全。
- **清洗跨空行弹栈的回滚细节**：强制并段若先弹出 `out` 尾部空行再找 `prev`，一旦找不到合法载体（前面是标题、广告、分隔线或空栈），必须把弹出的空行原样放回（或改为先扫描定位、确认可合并后再移除），否则未合并文本也会丢空行、污染基线并破坏幂等。`merge_breaks` 与 `frozen` 的人工优先语义锁进反例测试。
- **内部桥与公开契约的边界**：封面度量桥与 `compose_cover` 属内部桥，不进 `capabilities.methods`、不向 `ui.html` 暴露；但 `web/protocol.md` 的增量契约说明（以及 `test_web.py` 对 RPC 信封/方法的检查）要同步，别把内部 RPC 加进了对外能力表测试。

## 并行双轨交接与工作边界

Kettu 在本步骤报告 `Done` 后同时启动「开发实现」与「制定测试计划」。两轨以本文件（已提交在 `kettu/0-7-0`）和上述只读资料为共同输入，不需要互相猜测接口。

- **开发实现轨道职责**
  - 负责生产代码、构建与打包脚本、`pyproject.toml`、`build/`、`.github/workflows/windows.yml`、`web/`（含 `worker.js` / `boot.js` / 新增 `cover_canvas.js` / `py/`）、`gui/`、启动自检与 `README.md` / `web/protocol.md` / `web/README.md` / `docs/release-package.md` / `docs/licenses/README.md` / `docs/design-assets.md` 同步。
  - 遵守「测试先行」：自己实现的新规则先写用例确认红再实现；若测试轨道已提供失败用例则直接复用，不重复造同义用例。
  - 不升版本号、不写 CHANGELOG 0.7.0 段、不 push/合 main/打 tag、不改 `todo/`。
- **测试计划轨道职责**
  - 产出 0.7.0 测试计划与用例矩阵：覆盖「需求范围」与「验收标准」全部条目，明确每项的用例落点、fontTools 造字夹具设计、`fsType` 各档样本、桌面配置目录隔离、网页 IndexedDB 注入与损坏注入方法、Canvas 度量桩与真实浏览器核对点、CI 门禁映射。
  - 全局盘点受影响的既有断言（CSS 类名、`<p>` 计数、字体母版、发行字体清单、CI `fetch_fonts`、自检字体断言、网页 `coverFonts`/字体错误码），列出清单并认领测试文件更新；核对开发轨道「修前红」证据与 `clean-baseline-050.json` 差异。
  - 先验证本机浏览器路径（Edge 能否承接 `test_gui.py` / `e2e_ui.py`），把可行命令写进测试计划；不可行则明确 CI / 人工验收分担项。
- **防冲突与协作规则**
  - **先冻结共享契约再分头写**：开工首批对齐——`config.json` 字段与 `HUOBAN_FONT_PLUGIN_DIR` 行为、`font_selection` 类型与返回值/告警结构（角色、文件名、原因、稳定 code）、`textOps` 字段与单位、IndexedDB 库/store/记录字段、内部 RPC 名称。后续若改契约，同步改本文或即时知会另一轨。
  - **同一时刻一个测试文件只有一个写入者**：若两轨在同一工作树并行，禁止同时编辑同一文件；新增插件测试优先放独立文件 `tests/test_plugins_fonts.py`（CI 与两道测试扫描器自动收 `test_*.py`）。既有测试文件的改动以「测试计划轨道列清单、开发实现轨道认领实现耦合断言、测试计划轨道复核」为顺序，交接用 git 提交或明确文件清单，不靠口头状态。
  - **清洗基线 JSON 单点更新**：`tests/clean-baseline-050.json` 只由改 `clean.py` 的写入方在逐条核对 diff 全为预期并段后更新，测试计划轨道独立复核核对结论，另一方不抢先覆盖。
  - **重测试不并发**：`test_kf8.py`、`test_gui.py`、字体子集化测试不在同一工作树并发跑；每次跑测试前确认 `HUOBAN_FONT_PLUGIN_DIR` 等隔离环境变量指向临时目录。
  - **分支与提交**：各步骤只在自己分支提交（本步为 `kettu/0-7-0`），不自行切分支、push 或开 PR（除非该步骤明确授权）；提交前跑对应测试 + 冒烟 + ruff/复杂度/源码断言三门禁，且使用开发机 Python。
