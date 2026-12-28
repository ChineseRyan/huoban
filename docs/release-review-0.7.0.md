# 0.7.0 验收与发版评审

本文汇总 0.7.0 的开发内容、测试结果、遗留问题与正式发布步骤，提交开发者人工评审。
范围与验收口径见 `docs/scope-0.7.0.md`（权威条目为只读 `G:\wish_project\txt2epub\todo\0.7.0.md`），测试细节见 `docs/test-plan-0.7.0.md` 与 `docs/test-report-0.7.0.md`。
本评审步骤未修改业务代码、`__version__`（仍为 `0.6.1`）、`CHANGELOG.md` 与 `todo/`，未 push、未合 `main`、未打 tag。

## 开发者评审结论（2026-12-28 已明确说「发版」）

开发者对评审提出的四项裁决事项逐一回复并明确下达「发版」指令，原话与结论记录如下，后续「发布与记录」步骤可直接据此执行正式发布，无需再问同一授权：

1. **真机项**：开发者回复「接受没在真机测过就发。只能是这样了。我到时候单独联系用户问问吧」。因此允许未做真机复测即发布；测试/发版说明中仍如实保留固定口径（Kobo：清除已知高危诱因，未做用户原书与真机保证；微信读书墨水屏与掌阅 Tango 2S：未经真机复测），开发者自行联系用户回访。`todo/0.7.0.md` 条目的移除与归档仍不在发版窗口代做，留给写条目的窗口按项目流程处理。
2. **清洗基线含历史漂移**：开发者回复「一起认了」。`tests/clean-baseline-050.json` 当前已更新版本直接保留并随发版提交，无需还原历史漂移样本。
3. **发行形式**：开发者回复「没错，就是要纯网页版」。按纯网页版口径执行：打 `v0.7.0` tag、建 Release「活板 0.7.0」、正文取 CHANGELOG 0.7.0 段，不上传 zip / `.sha256` 资产；CHANGELOG 末尾按 0.6.1 口径写纯网页版无 zip 说明，不写桌面试用包包名句。
4. **人工链路项未做**：开发者回复「没关系，可以先发版。后面再接收bug再慢慢改」。允许先发版；`docs/release-link-checklist.md` 第 1、4、6 条的人工半段未验，在发版记录中如实写「这条没验」，不拿机器检查冒充；纯网页版第 7 条记「不适用（纯网页版）」并写明原因。

另：开发者提醒本机有 Calibre，复核确认 Calibre 位于 `G:\software\calibre\`；`calibre-field-sample` 初跑跳过仅因 worktree 缺样本目录，补拷样本后重跑 `tests/test_kf8.py` 已实测 `68/68 passed, 0 skipped`（见 `docs/test-report-0.7.0.md` 订正）。

## 原评审建议与裁决事项（已获开发者答复，存档备查）

**建议：通过验收与测试评审，进入「发布与记录」**——前提是开发者对下列事项给出明确裁决，并在确认后明确说「发版」再执行正式发布动作：

1. **真机项口径**：三项阅读器修复均未做用户真机复测，需开发者接受下述固定口径（或自行真机体验后验收）；未验收前 BUG 不关闭、`todo/0.7.0.md` 条目不删不归档。
2. **清洗基线 JSON 更新范围追认**：`tests/clean-baseline-050.json` 已更新到当前代码输出，`clean_baseline.py check` 现报全一致；但相对 0.5.0 存档的变化里除行首禁则标点并段外，**也一并更新了修前已存在的 0.5.0 历史漂移样本**。`docs/test-plan-0.7.0.md` 原约定这类历史漂移顺手更新须先问开发者。请开发者评审时明确：追认当前基线 JSON，或退回只保留纯并段样本、还原历史漂移样本。
3. **发行形态**：沿用 0.6.1 **纯网页版**口径——打 tag、建 Release「活板 0.7.0」（正文取 CHANGELOG 0.7.0 段），**不上传 zip / `.sha256` 资产**；若需桌面 zip 资产须开发者临时明示。
4. **发版授权与推送通道**：正式发布前须开发者明确说「发版」。另实测当前本机到 `github.com` 的 SSH 22 与 HTTPS 443 直连均超时（`gh api` 走 `api.github.com` 正常），发版步骤开始动 Git 推送前须先复测 `git push` 通道，必要时由开发者解决代理/网络。

决策笔记：不写（本步骤仅做验收汇总与发布风险核对，不新增判定规则；阅读器三项修复的决策笔记 `epub-eink-css-safe-subset.md`、`merge-leading-punctuation-lines.md` 已存在，测试期代码修复不改判定规则）。

## 开发内容汇总

当前工作分支 `kettu/0-7-0`（基于 `main` 的 `235b3b6`），主要提交：`7a78643`（范围基线）、`78102ee` / `39c5a05`（测试计划与工具）、`96df0e8`（开发实现，经 `e5db26e` / `f76d48a` 合入本分支）、`3579e2e`（测试验证修复与测试报告）。

- **内部字体插件（界面零新增入口）**
  - 新增 `huoban/plugins/__init__.py` 与 `huoban/plugins/fonts.py`：受管副本目录（`config.json` + `files/<sha256>.<ext>`，原子写、`HUOBAN_FONT_PLUGIN_DIR` 覆盖、路径穿越拒绝、哈希校验），角色固定 `body` / `heading` / `kai` / `extb`。
  - `huoban/fonts.py` 收敛为显式 `roles` 映射驱动：废除 OFL 家族白名单，只按格式、`cmap`、大小上限（128 MiB）与 `fsType & (0x0002|0x0100|0x0200)` 校验；单角色失败只降级该角色并出一条人话告警；`fonts=False` 或 `fonts=True` 空选择产物与无字体版逐字节一致且无字体告警；`fontTools` 缺失降级出无字体 EPUB。
  - `@font-face` 只写 `url(...)`，去写死 `local()` 链；同一文件多角色只子集化一次、包内一份字体文件、各角色各一条 `@font-face`。
  - 接线：`epub.py` 增 `font_selection`；CLI 增 `--font-body/--font-heading/--font-kai/--font-extb`（默认不自动挑系统字体）；`gui/jobs.py` 按偏好解析插件配置；缺字复核只在 `fonts` 为真且有可读 `body` 时追加第 5 组；`gui/api.py` 告警 code 稳定且不重复；`prefs.json` 不新增键不改写；`pyproject.toml` 补 `huoban.plugins`。
  - 网页端：worker 在 `withFontLock` 内把 IndexedDB（`huoban-plugin-fonts` / `fonts`）记录校验 sha256/字节数/大小后写入 `/work/_plugin_fonts/`，不拉 `/fonts/` 或外网；IDB 不可用/损坏仅降级告警；`web_api` 移除 `fonts_embed_failed` / `fonts_fetch_failed` 硬错误口径并保证复核缓存随字体注入失效。
- **断随包字体与缓存击穿**
  - `gui/ui.html` 去内嵌 `@font-face` 与 `data-font-status` 依赖，走系统字体栈；`#pf-fonts`「内嵌字体」开关文案/位置/交互不变。
  - 桌面封面 `PillowBackend` 只查系统与用户字体目录（找不到中文字体仍抛 `CoverError`）。
  - `tools/build_web.py` 去掉字体母版与 manifest 字体字段、递归打包 `huoban` 子包（`worker.js` 同步放宽安全路径并 `mkdirTree`）、生成确定性 `buildId` 给 worker/manifest/模块 URL 加 `?v=` 缓存击穿参数（内容哈希派生，双构建可复现）。
  - 桌面发行链：`build/gui.spec`、`build/release_assets.py`、`tools/check_package_assets.py`、`.github/workflows/windows.yml`（去 `fetch_fonts.py`）、`gui/launcher.py` 自检同步断包字体；`_internal/fonts/` 不存在；字体许可证原文只留仓库 `docs/licenses/` 作历史存档。
- **网页封面 Canvas 文字层（甲方案）**
  - `gui/cover.py` 抽象 `TextBackend`：`PillowBackend`（桌面）与 `PlanBackend`（网页只产 `textOps`）；版式/配色/队列/封底不变，对比度审计沿用。
  - 新增 `web/cover_canvas.js`：主线程 Canvas 批量 `measureText` 度量桥（带缓存、失败回退估算并留降级标记）与 `composeCoverText`（系统字体栈绘制文字层）；度量与合成内部桥不进 `capabilities.methods`、不暴露给 `ui.html`。
  - 封面预览对外契约与 `showCoverImage` 不变；打包时合成 PNG 写入会话目录进 EPUB，`cover_png_sha256` 对应最终合成图；Canvas 失败回退无封面照常出书。
- **阅读器兼容三项修复**
  - EPUB：普通正文输出 `<p class="para">`（`front-title` 特判优先），`.para` 单边段距 `margin: 0 0 0.5em` 且不写 `line-height`/`orphans`/`widows`，删裸 `p` 正文规则；`body` 保留 `line-height: 1.8` 并去 `padding-bottom: 2.5em`；插图去 `max-height: 95vh`，全 CSS 无 `vh`/`vw` 数值单位，保留浅色 `@media`。
  - `README.md` 新增无序号二级标题 `## 阅读器兼容提示`（位于「设计原则」前），含 Kobo `.kepub.epub` 真正转换与备份提示、微信读书调小行距、掌阅调小段间距/页边距三条。
  - 清洗：`clean.py` 对窄表 `，。、；：？！”’」』）】》` 起头行强制并回合法正文载体，人工断开/冻结/标题/广告/分隔线/段首占位绝对优先，跨空行找不到载体不丢空行节点；并段不计入 `wrap_rejected`，保持幂等与 EPUB 单 `<p>`。
- **测试期修复**：拆 `resolve_selection` 复杂度、统一网页阶段标识为 `1f` 并补断言、worker 复核前调 `invalidate_reviews`、修 `clean_baseline.py` 同名 `out.epub` 临时 TXT 覆盖竞态（按路径哈希隔离）、更新 `e2e_ui.py` `buildargs` 旧判据、补字体插件默认目录与路径穿越用例。

## 测试结果与本步独立复核

`docs/test-report-0.7.0.md` 记录的最终代码验证结果：

- `tests/test_*.py` 逐个直跑全部退出码 0：`test_gui.py` 含浏览器场景全过无 skip；`test_kf8.py` 初跑仅 `calibre-field-sample` 跳过（后经本评审复核，原因是 worktree 缺样本文件而非未装 Calibre，见下方订正）；冒烟全过。
- **Calibre 与 `test_kf8.py` 订正（2026-12-28 开发者提醒后复核）**：本机装有 Calibre，工具位于 `G:\software\calibre\`（测试写死的 `ebook-meta.exe` / `ebook-convert.exe` 均存在，用它们的读回用例此前已真跑通过）；`calibre-field-sample` 跳过是因为本 worktree 忽略目录缺样本 `backups/azw3-20261027/t3/书_gui/测试书.azw3`，跳过原文是「本机没有 Calibre 样本」。本步已从主仓库只读复制该样本目录到本 worktree `backups/` 并重跑 `python -B tests/test_kf8.py`：退出码 0，末行 `68/68 passed, 0 skipped`。测试报告原文中「因本机未安装 Calibre 跳过」的表述一并据此订正。
- ruff `F,E9,B`、复杂度与源码断言棘轮、`check_version.py`（开发期 `0.6.1`）、`check_portable_paths.py` 全过。
- 真实 Chromium + Pyodide + IndexedDB + Canvas 实测：空配置/空 IDB 降级、三角色注入嵌入、删角色与伪造 sha256 单角色降级、同文件多角色去重、IDB 不可用降级、4/5 复核组随注入切换、封面改标题像素变化、EPUB 封面图 sha 与合成 PNG 一致、Canvas 失败回退无封面、跨代构建带旧缓存普通刷新无混代、全程无 `/fonts/` 与外网请求。
- wheel 构建/资产检查/隔离安装后 `--help`、PyInstaller onedir 构建与自检（含移走 `ui.html` 反向自检失败）全过。

**本评审步骤在 `kettu/0-7-0`（`3579e2e`）上重新实测**（均用开发机 Python `C:\Users\Ryan\AppData\Local\Programs\Python\Python312\python.exe`，PATH 前置 `G:\software\nodejs`）：

- `ruff check --select F,E9,B .`、`check_complexity.py`、`check_source_assertions.py`、`check_version.py`（输出 `版本一致：0.6.1`）、`check_portable_paths.py` 全部通过；`tools/smoke_test.py` 末行 `9/9 passed`。
- `tools/clean_baseline.py check` 实跑约 207 秒，输出 `一致 448 本 / 变化 0 本 / 出错 0 本（共 448）`。
- `tools/build_web.py --out dist/web --pyodide G:/wish_project/txt2epub/backups/pyodide-314.0.8` 成功：68 个文件、共 18,991,556 字节（含 Pyodide 运行时，已不含约 80 MiB 字体母版）；无任何 `.otf/.ttf` 字体文件；`huoban/plugins/__init__.py` 与 `fonts.py` 均在产物中；manifest 无 `fonts`/`fontBase`/`coverFonts` 键，`buildId` 正常生成。
- 只读查询远端状态（`gh api` / `gh release view`）：最新 Release 为 `v0.6.1`（`targetCommitish: main`、`assets: []`）；远端 `main` 为 `235b3b63d2d74312a9d41f0a8f52062d8cd71f41`（与本地 `main` 相同）；`gh-pages` 分支存在，Pages 为 `legacy` 构建、源为 `gh-pages` 根目录 `/`、站点地址 `https://chineseryan.github.io/huoban/`。

## 遗留问题与已知限制

**需开发者验收拍板**

- **阅读器真机未复测（固定汇报口径）**：
  - Kobo：**清除已知高危诱因，未做用户原书与真机保证**。
  - 微信读书墨水屏：**未经真机复测**。
  - 掌阅 Tango 2S：**未经真机复测**。
  - 按 `docs/bugfix-workflow.md` 与 `docs/test-plan-0.7.0.md`，开发者明确验收通过前不算 BUG 关闭；`todo/0.7.0.md` 条目移除与归档只能由写条目的窗口在验收后执行，发版窗口不自行删改 `todo/`。
- **清洗基线含历史漂移更新**：相对 `main` 上 0.5.0 基线 JSON，`tests/clean-baseline-050.json` 共有 142 个样本指纹变化，其中 `merged_fragments` 变化 126 项、`total_chars` 变化 21 项、`chapters` 与 `title_list_hash` 变化各 2 项（部分样本同时变多个字段）。开发实现汇报已注明包含 0.5.0 历史漂移，但未见开发者单独授权记录。另 `tools/clean_punct_diff.py verify` 的修前/修后快照与报告位于忽略目录 `backups/test-0.7.0/`，当前 worktree 未留存该报告，本步骤未重跑全语料逐段双指针 `verify`（该工具 `selftest` 7/7 与反证结论见测试计划轨道记录）。
- **发版前七条链路的人工半段**：`docs/release-link-checklist.md` 第 1 条（人拖）、第 4 条（人看弹窗长相）、第 6 条（Kindle KPW3 实传）只能人验；未做就必须明说「这条没验」，不许拿自动检查绿冒充。纯网页版第 7 条按清单规则记「不适用（纯网页版）」并写明原因。

**非阻断既有债务 / 边界说明**

- `test_kf8.py` 的 Calibre 相关用例现已全部真跑通过、0 跳过（见上文订正）；远端 CI 结果仍以推送后实际运行各 job 为准。
- `tools/e2e_ui.py` 的 `atoms` 场景（右缘 2px 差异）在未改代码的 `main` 基线同样失败，属既有界面量测债务，不在 CI `browser-e2e` 必需场景内，建议另开条目处理。
- 网页 Pyodide + IndexedDB + Canvas 真实浏览器链路本次用临时 Playwright 脚本验证，未新增入库的 `tools/e2e_web.py`，也未挂 CI 网页真浏览器 job；建议后续版本固化，避免只能靠人工脚本防回归。
- 因 EPUB CSS 与 `<p class="para">` 修复，0.7.0 普通书 EPUB 与 0.6.1 参考 sha 必然不同，已按测试计划「同构建等价判据」核验，不按旧 sha 判回归。
- 本机 worktree 的 `dist/huoban/` 留着测试期 PyInstaller 构建（内嵌版本号为开发期 `0.6.1`）。`tools/check_release_links.py` 第 7 条检测到 `dist/huoban/huoban.exe` 就会去跑它的自检——发版升版本号后**勿把这份旧构建的自检绿当成 0.7.0 桌面新构建已验**；纯网页版发版不依赖它（可移走或在发版提交上重新构建自验）。

## 发布步骤与已核实的避坑点

以下动作**只在开发者验收通过、明确说「发版」之后**由发版步骤执行（push / `main` / tag / Release / Pages 均需发版步骤授权）。命令中的 `python` 指开发机 Python；`gh` 可执行文件在 `C:\Program Files\GitHub CLI\gh.exe`（`tools/check_env.py` 能从 `host-env.md` 解析到它，但本机 Bash 默认 PATH 里没有 `gh`，手敲命令用全路径或先把目录加进 PATH）。

### 发布前通道与合并

1. **先验 `git push` 网络通道**：本次评审实测 `git ls-remote` 走 SSH（`github.com:22`）与 HTTPS（`github.com:443`）直连 `github.com` 均超时，而 `gh api`（访问 `api.github.com`）正常。推送 `main`、`v0.7.0` tag、`gh-pages` 都依赖 `git push` 到 `github.com`；若届时仍不通，先让开发者配置可用代理/网络或可达的 SSH/HTTPS 通道，**不许**在未推 `main` 与 tag 的情况下直接 `gh release create`（否则 GitHub 端会按默认分支 HEAD 自建 tag，可能指向非预期提交）。
2. **把 `kettu/0-7-0` 合入 `main`**：`main` 当前在主仓库工作区（`G:\wish_project\txt2epub`）检出，本 worktree 不能切到 `main`。可在主仓库工作区合并 `kettu/0-7-0`（或按开发者指定方式合入），确认无冲突、合并后 `__version__` 与 CHANGELOG 按下节同提交升级。

### 版本号与 CHANGELOG 同提交切换

3. 同一提交内修改：
   - `huoban/__init__.py` 的 `__version__` 改为 `"0.7.0"`；
   - `CHANGELOG.md` 顶部（`## [0.6.1]` 之前）新增 `## [0.7.0] - <实际发版日期>`（`tools/check_version.py` 强制两者相等，拆开必红）。
4. CHANGELOG 只写用户能感知的内容（不写站点名、渠道名、公众号名，不写内部类名/契约版本号）：
   - 字体内嵌改为内部字体插件试点：不再随包分发字体母版；偏好页仍只有原「内嵌字体」开关，未配置插件字体时走系统字体回退、书照常出；
   - 网页封面文字改用浏览器系统字体绘制（预览与「换一个」体验不变）；
   - 修复网页版发版后 10 分钟内普通刷新仍加载旧版的问题（缓存击穿）；
   - 阅读器兼容与清洗按既定文案口径写入「修复」：「修复部分阅读器上段间距过大、页底留白过大及插图排版导致的加载卡顿」「修正断句处以逗号开头被误分为两段」；
   - 测试期的内部工程修复（`1f` 阶段号、复核缓存刷新、基线核对工具临时文件名）不属用户可感知现象，不必进 CHANGELOG；
   - 末尾按 0.6.1 格式附一行：`> 纯网页版版本，没有桌面 zip 资产；发版链路第 7 条「打包完整性」不适用（网页版走构建可复现自检）。`（**不写**桌面试用包文件名那句，除非开发者要求附桌面 zip）。
5. 提交前在发版提交上重跑门禁：ruff、复杂度、源码断言、`check_version.py`（应输出 `版本一致：0.7.0`）、全量测试与冒烟、wheel 构建 + `check_package_assets.py --wheel-dir` + 安装后 `python -m huoban --help`、PyInstaller onedir 自检与 `check_web_build.py` 双构建一致。确认 `git status` 干净（忽略项除外）。

### 推送 main、等远端 CI、打 tag 与 Release

6. 推送 `main` 到 `origin`，然后跑 `python -B tools/check_remote_ci.py`：远端本次运行**所有 job**（`test` 矩阵、`cross-platform`、`browser-e2e`、`build-windows`）全绿才允许继续；红或进行中一律等/修，不带红打 tag。
7. 跑 `python -B tools/check_release_links.py`：自动项无红；人工项与纯网页第 7 条在发版说明/记录里按上述口径写明（第 7 条若因本地残留 `dist/huoban` 显示绿，记录时注明其为本地测试构建，纯网页发布仍标「不适用（纯网页版）」）。
8. **打 tag 的三个实测要点**（已读 `tools/cut_tag.py` 源码并跑 `--help` 核实）：
   - `cut_tag.py` 强制核对**本地 HEAD == 远端 `origin/main` 最新 sha**（通过 `gh api` 查 HTTPS）。必须在本地 `main` 工作区、`HEAD` 与远端刚跑绿 CI 的提交完全一致时执行，不能在 `kettu/0-7-0` 分支 HEAD 上打。
   - 正确命令是 `python -B tools/cut_tag.py --dry-run`，通过后 `python -B tools/cut_tag.py`——**不要传位置参数 `0.7.0`**（脚本无位置参数，传了 argparse 直接退出码 2；部分旧计划文档里写 `cut_tag.py 0.7.0` 是笔误）。
   - `cut_tag.py` 只在**本地**创建 annotated tag `v0.7.0`，**不会 `git push`**。建完用 `git rev-parse v0.7.0^{commit}` 与 `git show v0.7.0:huoban/__init__.py` 核对 tag 指向 `__version__` 恰为 `0.7.0` 的提交，再执行 `git push origin v0.7.0`。
9. **建 GitHub Release（纯网页版无资产）**：用 `gh` 建 `v0.7.0` 的 Release，标题「活板 0.7.0」，正文取自 `CHANGELOG.md` 的 0.7.0 小节（含末尾纯网页版说明引用块，去掉 `## [0.7.0] - ...` 标题行本身），**不传任何 zip / `.sha256` 文件**。建后核验：
   - `gh release view v0.7.0 --json tagName,targetCommitish,assets`：`assets` 为空数组（0.6.1 实测同口径）；
   - tag 在远端的指向提交内 `__version__` 为 `0.7.0`（可用 `gh api repos/ChineseRyan/huoban/contents/huoban/__init__.py?ref=v0.7.0` 核对）。

### 发版后同步 GitHub Pages 与线上核验

已核实 Pages 现状：`gh-pages` 分支根目录即站点根（`legacy` 构建，推分支即触发部署），站点前缀为 `/huoban/`。现有 `gh-pages` 根下仍残留旧 `fonts/` 目录。避坑与顺序如下：

10. **不要在 `gh-pages` checkout 里跑 `--out dist/web`**：`gh-pages` 的站点根就是分支根（`index.html` 在分支根），写进 `dist/web` 子目录不会更新线上根页面。
11. **构建到干净临时目录，再整体替换站点目录内容**：
    - 给 `gh-pages` 建独立 worktree（保留其 `.git`）；
    - 用干净临时输出目录跑 `python -B tools/build_web.py --out <干净临时目录> --pyodide <Pyodide 目录>`（`--base` 缺省用相对路径，子路径 `/huoban/` 可用，与当前线上口径一致；先跑 `check_web_build.py` 确认双构建一致）；
    - `build_web.py` 只覆盖写入、**不清理输出目录旧文件**，所以先把 `gh-pages` 工作区里旧的站点条目（尤其残留的 `fonts/`，以及 `gui/`、`huoban/`、`pyodide/`、`web/`、`index.html`、`platform_layer.py`、`.nojekyll`、`favicon.ico`）用 git 移除/替换后拷入新构建的全部内容，确保旧 `fonts/` 与废弃模块不残留在分支上；核对 `git status` 只含预期的站点文件变化。
12. 提交并推送 `gh-pages`，等 Pages 部署完成：用 `gh api repos/ChineseRyan/huoban/pages/builds/latest --jq .status` 查到最新一次构建为 `built`（且无失败记录）。
13. 线上验收（`https://chineseryan.github.io/huoban/`）：
    - 线上 `huoban/__init__.py` 的 `__version__` 为 `0.7.0`；线上 `web/manifest.json` 内容 sha256 与本地构建一致，且 manifest 无字体字段；
    - 浏览器用已访问过旧版的 profile 在 `max-age=600` 缓存期内做**普通刷新**（不清缓存、不 `ignoreCache`）：页面与 worker 都加载新版（显示/返回 `0.7.0`），无新旧混代；
    - 上传合成小书正常出 EPUB，封面预览与自动封面中文可见，全程网络日志无 `/fonts/` 请求、无外网字体请求。
14. **收尾提醒**：向开发者汇报发版结果与 Release / Pages 核验证据；`todo/0.7.0.md` 已完成条目的移除与归档提醒写条目的窗口在开发者 BUG 验收后办理，发版窗口不代删。
