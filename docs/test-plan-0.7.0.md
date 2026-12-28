# 0.7.0 测试计划

本文是 0.7.0「执行测试验证」与开发实现轨道共用的测试计划、关键用例矩阵、既有断言回归清单与通过标准。
范围与权威需求以 `docs/scope-0.7.0.md` 和本机只读文件 `G:\wish_project\txt2epub\todo\0.7.0.md` 为准；阅读器三项修复的判定口径以决策笔记 `epub-eink-css-safe-subset.md` 与 `merge-leading-punctuation-lines.md`（`G:\wish_project\huoban-notes\notes\`）为准。
本文遵守 `AGENTS.md`「文档约定」：定位写文件名、标题名、`case_*` 函数名或选择器，不写行号；基线写「怎么跑、看什么输出」，不写会失效的测试条数；标题不带序号。

## 测试目标与判定总原则

- **插件坏了，书不能坏**：任何字体插件/配置/字体文件/子集化/网页 IDB/Canvas 度量失败，都只能退化为「该角色或全部字体走系统回退链 + 人话告警」或「无封面」，EPUB（及所选 AZW3）必须合法产出，绝不抛未捕获异常或返回硬错误页。
- **界面零新增入口**：偏好页仍只有原「内嵌字体」开关（`#pf-fonts`），文案、位置、交互不变；不开放插件 UI、公开 API、`js_api` 方法或 `capabilities.methods` 条目；不迁移、不改写 `prefs.json` 的 `fonts` 值。
- **引擎只吃显式选择**：不再用 `available_fonts()` / `_font_dirs()` 在字体插件生产链里替用户自动挑字体；`fonts=False` 完全忽略一切配置。
- **先红后绿**：新增判定规则与 bug 修法都在对应 `tests/test_<模块>.py`（新插件模块优先独立文件 `tests/test_plugins_fonts.py`）有回归用例；未实现代码上确认失败（修前红），实现后转绿。只会通过的用例不算证据。
- **不许拿 skip 当绿**：skip 必须逐条说明客观原因；0.7.0 完成后，本机与 CI 均不得再因「缺随包 Noto 母版」跳过字体用例或界面量测用例。
- **同代码两次结果不同不许当绿**：连跑到失败为止、每次保存完整输出，抓到红再修（重点盯字体子集时间戳、封面 PNG 编码、缓存击穿哈希、跨进程基线核对）。
- **铁律**：永不修改用户输入文件与真书/EPUB 样本；所有样本复制件、临时字体、受管目录、输出、快照只放测试临时目录或当前 worktree 的 `backups/`、`build/` 忽略目录；`tests/clean-baseline-050.json` 含真书统计只由改 `clean.py` 的写入方按核对结论单点更新，含正文段落的快照绝不提交 git。

## 测试环境与已验证的本机路径

### 解释器、静态工具与 Node

- **统一用开发机 Python**：`C:\Users\Ryan\AppData\Local\Programs\Python\Python312\python.exe`（3.12.1，自带 ruff、fontTools、Pillow、pywebview）。
  - 会话裸敲 `python` 会落到 Kimi 托管 Python（无 ruff），跑 `check_complexity.py` 会误报 `STALE_EXEMPTION`。下文命令里的 `python` 均指上述开发机 Python。
- **Node 必须用真实 `node.exe`，避开 `.CMD` shim**：
  - 本机 PATH 里靠前的 `G:\KimiData\daimon-share\daimon\command-process-owner\bin\node.CMD` 是 cmd 批处理 shim。`tests/test_gui.py` 的 `_rendered_dom` 用 `node -e <长内联脚本>` 调用，经 `.CMD` 转发会撞上 Windows cmd 约 8191 字符命令行上限，报 `The command line is too long.`——这是此前 `test_gui.py` 失败的真正原因，不是缺浏览器。
  - 已验证可用的真 Node：`G:\software\nodejs\node.exe`（v24.13.0）。每次跑测试前把它所在目录放到 PATH 最前：

    ```bash
    export PATH="/g/software/nodejs:$PATH"
    ```

    PowerShell 等价写法：`$env:Path = "G:\software\nodejs;" + $env:Path`。

### 浏览器路径实测结论（本步已实跑验证）

- **首选：Playwright Chromium**：`C:\Users\Ryan\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe`。
  - 实测 `python -B tools/e2e_ui.py --only tick --sample samples/messy.txt --chrome <此路径>` 通过（输出 `✓ 全部通过`）。
  - 实测 `tests/test_gui.py` 内联 CDP 脚本 `_rendered_dom(...)` 配合 `G:\software\nodejs` PATH 前缀正常返回 DOM JSON。
- **备选：CentBrowser**：`D:\software\CentBrowser\Application\chrome.exe`。
  - 文件真实存在，且已写在 `tests/test_gui.py` `_BROWSERS` 默认列表首项；不设 `CHROME` 时 `_browser_path()` 直接选它，`_rendered_dom` 实测可跑通。
- **Edge 不可用，不要再用 Edge 跑浏览器验证**：
  - `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` 无论 `--version`、`--headless`、`--headless=new`、`--dump-dom` 均立即以退出码 0 退出且无输出、无调试端口；同目录存在 `msedge_IFEO.exe` 符号链接，注册表 IFEO `msedge.exe` 带 `UseFilter=1`。`e2e_ui.py` 用 Edge 只能等超时。
- **本 worktree 浏览器测试推荐环境变量（bash）**：

  ```bash
  PY="C:/Users/Ryan/AppData/Local/Programs/Python/Python312/python.exe"
  export PATH="/g/software/nodejs:$PATH"
  export CHROME="C:\\Users\\Ryan\\AppData\\Local\\ms-playwright\\chromium-1228\\chrome-win64\\chrome.exe"
  export PYTHONIOENCODING=utf-8 PYTHONUTF8=1
  ```

  不设 `CHROME` 时默认走 CentBrowser 亦可；CI `browser-e2e` 用 runner 自带 Chrome（`C:\Program Files\Google\Chrome\Application\chrome.exe`），本机路径只影响本机验证，不要把个人浏览器路径写死进生产代码或 CI。

### 隔离环境变量与 Pyodide 运行时

- 每次跑测试（尤其 `test_gui.py`、`test_prefs.py`、`test_plugins_fonts.py`、`test_web.py` 与任何手动注入脚本）必须在临时目录设齐：
  - `HUOBAN_PREFS_PATH=<tmpdir>/prefs.json`（绝不读写真实桌面 `prefs.json`）；
  - `HUOBAN_WORK_ROOT=<tmpdir>/work`；
  - `HUOBAN_FONT_PLUGIN_DIR=<tmpdir>/font-plugin`（绝不写真实 `%LOCALAPPDATA%\huoban\plugins\fonts\`）；
  - 临时目录统一用 `tempfile.TemporaryDirectory()` 或当前 worktree 下忽略目录，测试结束自动清理。
- **Pyodide 运行时**：本 worktree `backups/` 下没有 Pyodide，已核实主仓库 `G:\wish_project\txt2epub\backups\pyodide-314.0.8` 完整可用（含 Pillow/fontTools wheels）。
  - 本地构建：`python -B tools/build_web.py --pyodide G:/wish_project/txt2epub/backups/pyodide-314.0.8`。
  - 也可把 `pyodide-314.0.8` 复制到本 worktree `backups/pyodide-314.0.8/` 让默认参数与 `check_web_build.py` 直接可用（`backups/` 已 gitignore）。CI 用 `tools/fetch_pyodide.py` 下载校验，勿把本机路径写进测试断言。
- **清洗基线数据**：真书根 `E:\文档\txt\小说` 本机存在；批次二 EPUB 原文件在 `D:\` 等原路径（本机抽查列表内 349 项中 318 项存在）。`tests/test_clean_baseline.py` 的棘轮反证只要求本 worktree 存在可写目录 `backups/clean-baseline-050/`——在 worktree 根执行 `mkdir -p backups/clean-baseline-050` 即可消除该项 skip，无需复制主仓库 412 MB 临时目录，也不要用目录联接（junction）指向主仓库（`clean_baseline.py` 会往 `backups/clean-baseline-050/reflow-txt` 写临时文件，junction 会写进主仓库目录）。

### 未改动基线实测结果（0.6.1 源码）

- 开发机 Python 下，`tests/test_*.py` 全部脚本直跑退出码均为 0；冒烟 `python -B tools/smoke_test.py` 通过（末行 `N/M passed` 且 `N=M`）；`check_version.py`、`check_source_assertions.py` PASS；ruff `--select F,E9,B` 通过（`docs/scope-0.7.0.md`「已核实的本机与仓库基线」同口径）。
- 修前 skip 来源只有三类客观缺失：字体母版/子集化样本缺失（本 worktree 无 `fonts/`）、Calibre 未安装（`test_kf8.py` 对照样本）、以及 worktree 缺 `backups/clean-baseline-050` 目录（本地 mkdir 后 `test_clean_baseline.py` 已无 skip）。`test_gui.py` 在配置好真 node 与 Chromium 后退出码 0，当时仅有的 2 条 skip 为 `inkmeta`/`inkchev` 的「缺字体，无法精确量测」——这两条在 0.7.0 改为系统字体栈后必须变成真跑判据，不能继续 skip。
- `test_kf8.py`、`test_gui.py` 在本机直跑均不超时；仍按 scope 约定不与其它重测试并发跑。`test_kf8.py` 给足 180 秒超时，`test_gui.py` 给足 300 秒超时。
- 清洗基线指纹快照工具已建好并在未改 `clean.py` 上抓取修前快照（见「清洗基线核对方法」）：`tests/clean-baseline-050.json` 有 18 个样本在未改代码的当前 HEAD 上就与其存档指纹不一致（已用官方 `clean_baseline._current_fp` 复核全部不一致，非本工具误差）。因此 0.7.0 的基线核对必须以「0.7.0 开发前代码快照」为锚，不能拿 0.5.0 存档 JSON 的 `check` 退出码直接当 0.7.0 回归结论。

## 开工首批必须冻结的共享契约

以下接口与单位若开发轨道中途改动，须同步更新本文并通知测试轨道，测试断言以冻结契约为准。每条同时给出建议冻结值与必须避开的坑（均已读码核实）。

### 角色、包内文件与 `plan_fonts` / `font_selection`

- 角色顺序固定 `body → heading → kai → extb`：
  - `body` → family `huoban-serif`、文件名主干 `serif`；
  - `heading` → family `huoban-sans`、文件名主干 `sans`；
  - `kai` → family `huoban-kai`、文件名主干 `kai`；
  - `extb` → family `huoban-extb`、文件名主干 `extb`，且 `@font-face` 的 `unicode-range` 保持 `U+20000-2A6DF` 不变。
- 包内路径 `OEBPS/Fonts/<stem><ext>`；CSS 中 `url("../Fonts/<stem><ext>")`（沿用 `huoban/fonts.py` `_pkg_url` 相对 `OEBPS/Styles/` 上一级），OPF href 为 `Fonts/<stem><ext>`。
- `huoban/plugins/fonts.py`（内部插件层）建议暴露：
  - 角色常量/集合（如 `ROLES`）与 `MAX_FONT_BYTES`（默认 `128 * 1024 * 1024`，测试直接钉默认值，超大测试用 monkeypatch 调小上限）；
  - `import_font(path, role, plugin_dir=None)`（校验→复制到 `files/<sha256>.<ext>`→原子写 `config.json`；失败返回错误或抛明确异常但**不改坏旧配置**）；
  - `load_config(plugin_dir=None)` / `resolve_selection(plugin_dir=None) -> tuple[dict[str, str], list[str]]`（返回 `{role: 受管副本绝对路径}` 与人话告警列表，绝不抛异常）；
  - `config_dir()` 解析顺序：`HUOBAN_FONT_PLUGIN_DIR` 环境变量非空时整目录覆盖 → 否则 `platform_layer.local_app_data()` 下 `huoban/plugins/fonts`（`LOCALAPPDATA` 缺失时的回退路径也走 `platform_layer` 逻辑，不硬编码盘符）。
- `epub.build_epub` / `epub.write_epub` 显式签名：`fonts: bool = False`、`font_selection: Mapping[str, str | Path] | None = None`。
  - 建议冻结：`font_selection=None` 在引擎层视为空选择；受管配置解析统一由调用方（`gui/jobs.py`、CLI、`web_api`、缺字复核或插件辅助函数）先调 `huoban.plugins.fonts.resolve_selection()` 再把显式映射传给 `epub.py`。理由：`todo` 明确「引擎只吃显式选择」，`epub.py` 隐式读环境目录会让库函数携带全局状态。
  - `plan_fonts` 收敛为接收显式角色映射（建议 `plan_fonts(chars, roles: Mapping[str, str | Path] | None = None)`，去掉自动挑字参数或令旧 `body_font`/`heading_font` 不再触发 `available_fonts()`；调用方一律传 `roles` 关键字）。生产链不再调用 `available_fonts()`。
  - `fonts=False` 时即使传了非空 `font_selection` 也必须完全忽略：产物与无字体版逐字节一致、无 `font_plan`、无 `@font-face`、无字体告警。
  - `fonts=True` 且显式选择为空（或解析受管配置后为空）：产物与 `fonts=False` 逐字节一致、无 `font_plan`、无 `@font-face`、**无字体告警**。注意 `huoban/epub.py` 当前在 `plan is None` 时会往 `warnings` 塞「没找到可内嵌的开源中文字体（思源/Noto）……」，这条旧告警在 0.7.0 空选择路径必须去掉；而 `fontTools` 不可用降级允许有一条明确告警。
- `missing_chars`：只读显式选择里的 `body` + `extb`（建议 `missing_chars(chars, *, font_selection: Mapping | None = None)` 或显式 `body`/`extb` 参数），不读 `font_dirs`/`available_fonts()`；无可读 `body` 时返回 `([], "")`（与旧「没字库不算缺字」口径一致）；有 `body` 时 `covered = cmap(body) ∪ cmap(extb)`，返回 `(sorted(_normalize_chars(chars) - covered), body显示名)`。

### 告警结构、去重与稳定 code

- 分层断言（不要把两层的「一条」混为一谈）：
  - `plan_fonts` / `FontPlan.warnings` 与 `build_epub` 的 `result.warnings`：单角色失败对应 **1 条字符串告警**，文本里含**原文件名/受管名、角色或可读角色说明、具体原因**（例如「正文」「标题」「楷体」「补字」或 role 名）；失败角色不出现在字体条目里，其它角色照常。
  - `gui/api.py` `_build_alert_items`：每条映射到稳定 `code`（复用 `font_absent` / `font_not_ofl` / `font_subset`，或为 `font_file_too_large` / `font_config_invalid` 等新 code 补齐 `_ALERT_BRIEF` 短句，避免 `_merge_alerts` 落到无短句分支）。若改 `_BUILD_ALERT_RULES` 关键词，新告警文案必须命中对应关键词且排在通用规则之前。
  - `_merge_alerts` 会把相同 `code` 合并成一条带计数的汇总：测试「单一失败不重复」时同时断言原始 `warnings` 只有 1 条、映射后单失败 `alerts` 只有 1 条对应项，不要把两个不同角色的两次失败误断言为「合并后 2 条」。
- `config.json` 固定结构：`{"version": 1, "roles": {"body": {"name": "<原文件名>", "sha256": "<64位小写hex>", "file": "<64位小写hex>.<小写ext>"}}}`；`files/` 存受管副本；原子写（同目录临时文件 + `os.replace`）；导入失败不破坏既有 `config.json`。
  - 防路径穿越：`config.json` 里 `file` 若含 `..`、正反斜杠、盘符或不是纯 basename，或 `sha256` 格式非法、文件内容哈希不符 → 该角色拒绝读取并降级告警，绝不拼路径读到 `files/` 之外。

### 网页 IndexedDB 与 worker 落盘契约

- 建议冻结（与 `todo` 一致）：库 `huoban-plugin-fonts`、版本 `1`、store `fonts`、keyPath 为 `role`；记录字段 `{role: string, name: string, sha256: string, bytes: number, data: ArrayBuffer | Blob}`。
  - **`bytes` 是字节数整数，`data` 才是二进制内容**（命名易混，写测试注入时别写反）。
- worker 在 `withFontLock` 内，于每次 `prefs_sync` / `build` / `review`（含 `review_more` 若依赖组）前：
  - 用 `crypto.subtle.digest('SHA-256', buf)` 校验 `sha256` 与 `bytes`、大小 ≤ `MAX_FONT_BYTES`；通过才写 `/work/_plugin_fonts/files/<sha256>.<ext>`，并生成 `/work/_plugin_fonts/config.json`（只含本次有效角色）；在 Python 调字体/复核前设 `HUOBAN_FONT_PLUGIN_DIR=/work/_plugin_fonts`（进程环境变量，保证 `gui.review` 也读得到）。
  - 清掉/不引用上一次运行残留的旧角色配置：测试「先注入 3 角色 → 删除其中 1 个 IDB 记录 → 再 build」验证只嵌剩余 2 角色，不沿用缓存。
  - `withFontLock` 内做 IDB/校验异常也必须 `finally` 释放 Promise 锁（`withFontLock` 现有实现靠 Promise 链不中断，但 `fn` 内抛错不能变成主线程未处理 rejection）。
- 网页 `build` 返回字段（`web/py/web_api.py` `_complete_build` 已在摘要合并后把 `result["fonts"]` 盖回布尔）：
  - 顶层 `fonts` 是**本次是否请求内嵌的布尔值**，`font_files` 是包内字体路径数组，`font_files_count` 是数组长度；0 条目时 `fonts` 仍可为 `True`，`font_files_count == 0`。
  - `font_details` 改记本地插件明细（`{role, name, bytes, sha256, source: "indexeddb"}` 等），`fonts_transfer_size == 0`（`worker.js` 目前会在顶层写 `font_details` 与 `timings.fonts_transfer_size`，两边都要同步改）；`timings.fonts_plan_ms` 与 `fonts_plan_calls` 保留（实际子集化时 `fonts_plan_ms > 0`）。注意 `_call_epub_build` 临时包裹 `epub.plan_fonts` 的计时必须兼容新签名（`*a, **kw` 转发）并在异常时 `finally` 还原。

### 封面 `textOps`、度量桥与合成桥契约

- `textOps` 每项固定 12 个键：`{kind, text, x, y, size, weight, family, fill, tracking, stepRatio, align, deco}`。
  - `kind`：`'h' | 'v'`；`family`：`'serif' | 'sans'`；`weight`：数字字重（如 400/700）；`size`：画布像素 px 字号。
  - `x`/`y`：画布像素坐标；`tracking`：像素字距加值（对应 Pillow `draw_h` 的 `tr`）；`stepRatio`：竖排步距相对 `size` 的比值（对应 `draw_v` 的 `step_ratio`，默认约 1.05）；`deco`：布尔，装饰性重影为 `True` 且不进 `_audit`。
  - **`fill` 建议冻结为 CSS 颜色字符串**（如 `"rgba(51,48,46,1)"` 或带透明度换算后的 `rgba(r,g,b,a)`）：现有 Python 侧 `cv.C(...)` 产出的是 `(r,g,b,a)` 元组，Canvas `ctx.fillStyle` 不能直接吃数组，转换格式必须在 Python `PlanBackend` 一次完成并写进契约。
  - **对齐只偏移一次（高危双偏移坑）**：Pillow `draw_h` 是在 Python 里用 `w = tw(f, s, tr)` 把 `x` 平移后再画，`x` 已是左边缘；而 Canvas 原生支持 `ctx.textAlign = 'left'|'center'|'right'`。必须二选一冻结：
    - 推荐方案：`textOps.x` 保持**锚点 x**（与 Python 传入 `draw_h` 的原始 `x` 一致），`textOps.align` 交给合成器设 `ctx.textAlign`，Python 侧不再预扣 `w/2`；`tracking` 非 0 时若逐字绘制须同样按对齐后的总宽起笔（或直接用 `ctx.letterSpacing = f"{tracking}px"` 一次绘整串，并保证居中锚点不再手算重复偏移）。
    - `y` 基准须与合成器 `ctx.textBaseline` 配套冻结（Pillow `d.text((x,y))` 默认 `la` 顶部/上伸线基准，建议 Canvas 设 `textBaseline='top'` 或 `'hanging'` 并在度量桩一致性测试中锁定偏移量，避免整行字上下漂移出框）。
- **度量桥（批量、不逐 token 往返）**：模块 worker 无法同步调用主线程 Canvas，而 `wrap`/`tw` 是同步 Python 循环。建议实现为「两阶段排版」：第一遍用记录型估算器跑出本次需要的 `(text, size, weight, family)` 键集合（或预收集候选串），worker 一次桥接主线程批量 `measureText` 拿回宽度字典并缓存到 worker 内存，第二遍用完整缓存重排版；缓存仍缺的键回退 CJK 全宽估算（汉字/全角标点按 `size`，ASCII 按约 `0.5*size`）并在内部结果留降级标记（不挡出书、不报错页）。测试断言「批量桥调用次数 ≤ 1 次/次封面计划、请求为数组而非单串、二次同参封面命中缓存不再批量拉」。
- **worker→主线程内部桥信封（防与 `rpc()` 响应串包）**：`web/boot.js` 的 `w.onmessage` 目前对无 `m.event` 且 `m.id` 存在的消息直接查 `state.pending` 当 RPC 响应处理。内部桥若直接发 `{id, method}` 会被静默吞掉。必须冻结独立信封（推荐 `{v:1, bridge:'measure_text'|'compose_cover', breqId:<worker侧递增序号>, params:{...}}`，主线程回 `{v:1, bridge, breqId, ok, result|error}`，在 `boot.js` `w.onmessage` 里**先于** `m.id` 分支处理，并把同一 envelope 接进模块 worker 请求分发）。
  - 这两个桥是内部桥：不进 `capabilities.methods`，不挂到 `window.pywebview.api`，不在 `web/protocol.md` 能力表 method 列表里（只在增量契约里注明内部桥与覆盖旧口径）。
- 合成与打包契约：`web/cover_canvas.js` 暴露 `composeCoverText(basePng, textOps, width, height)`，系统字体栈固定：
  - `serif` → `'Noto Serif SC', 'Songti SC', 'SimSun', serif`；
  - `sans` → `'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif`。
  - `compose_cover` 合成后的 PNG 字节写回 `/work/<sid>/cover.png` 交既有 `_cover_for_build`；`cover_artifacts.cover_png_sha256` / `cover_png_bytes` 必须等于**合成后最终 PNG**（且与 EPUB 内封面条目一致），`look` 与预览 `look`/`coverLook` 指向同款；封底 `make_back_cover` 继续纯 Pillow 零改动。Canvas 合成异常/不可用 → 回退「无封面」照常出书。
- `PillowBackend` 桌面确定性口径：同一系统字体环境下同参数连画两次 PNG 字节一致（既有 `case_make_cover_deterministic_bytes` 语义）；**不要求**删掉随包 Noto 后与 0.6.1 跨字体的 PNG 字节相等。

### 缓存击穿与子包加载契约

- 缓存参数 `v`（或等名参数）必须由构建内容确定性哈希派生（如 manifest/模块内容 sha256 截段），**禁用 `Date.now()`/随机数**；同一源码两次构建产物逐字节一致。
- 三处 URL 与 FS 路径拆开：
  - `index.html` 注入的 worker URL（`boot.js` `buildWorkerUrl` 已用 `u.searchParams.set(...)` 设置 `pyodideBase`、`manifestUrl`，追加版本参数必须用 `searchParams.set` 而非字符串拼接 `?`，否则会与已有查询串冲突）；worker 内 `new URL(self.location.href).searchParams` 读参数时不受影响。
  - `manifest.json` 请求 URL 带 `?v=...`；`resolveAsset(base, name)` 现有实现以目录型 base（`huobanBase` 等以 `/` 结尾）做 `new URL(name, baseAbs)`，只要传相对 `name`（如 `plugins/fonts.py`）且不带查询串，就不会把 `manifest.json` 的 `?v=` 带进模块 URL。
  - 模块请求 `fetchText(resolveAsset(huobanBase, name))` 若靠查询参数击穿缓存，须在 fetch 时拼 `?v=<hash>`（用 `URL` 对象 `searchParams.set`），但写进 Pyodide 的 `f.fs` 必须是干净的 `/huoban/` + `name`（**不含 `?v=`**），并先用 `ensureFsDir(f.fs)`（已有辅助函数）做 `py.FS.mkdirTree`。
- `worker.js` `SAFE_PY` 放宽为安全相对路径（允许 `plugins/__init__.py`、`plugins/fonts.py`；显式拒绝 `..`、前导 `/`、反斜杠 `\`、空段、查询串与绝对 URL）。`build_web.py` 的 `modules` 收集递归到 `huoban/**/*.py` 且写相对 `huoban/` 的 posix 路径（含 `plugins/__init__.py` 和 `plugins/fonts.py`，不含反斜杠）；`guiModules` 仍按现有机制处理。
- `pyproject.toml` `[tool.setuptools] packages` 加 `"huoban.plugins"`；若 `epub.py`/`fonts.py` 用动态 `importlib` 加载插件或 `fontTools`，检查 `build/gui.spec` `hiddenimports` 是否需补 `huoban.plugins` / `huoban.plugins.fonts`（静态 `import` 能被 PyInstaller 自动收集，动态导入必须点名）。

### 确定性基线口径冲突与裁决建议（须向开发者明示）

- `todo` 字体条款（2026-12-26 写）要求「网页 `fonts=false` 无封面小书 EPUB 的 sha 与 0.6.1 基线一致」，但 2026-12-28 拍板的阅读器 CSS 修复会改 `main.css`（`.para`、去 `padding-bottom`、去 `95vh`）并把正文 `<p>` 改成 `<p class="para">`。**任何普通书的 EPUB zip 字节都必然不同于 0.6.1**，旧参考（如 `web/protocol.md` 里的 `147,190 B` / `680d4883…` 及下述本机实测值）在 0.7.0 不可能也不应该继续相等。
- 本机实测 0.6.1 参考值（仅存档说明，**禁止**直接当 0.7.0 断言目标）：固定小书（标题「基线小书」、作者「测试作者」，两章各两段，含一个生僻字「㑇」，`modified="2026-12-19T00:00:00Z"`、`fonts=False`）在 0.6.1 产出 8,995 B、sha256 `ebf08a899c0ffb0cf0b2fa65cb101d334b4f6db3313777e6e55d965e3c25517c`。
- 0.7.0 可严格执行的替代判据（测试轨道按此写用例，并在验收汇报里向开发者说明上述冲突原因）：
  1. 同一 0.7.0 构建内：`fonts=True` 空选择产物与 `fonts=False` 逐字节一致（无 `font_plan`、无 `@font-face`、无字体告警）；
  2. `fonts=False` 时，无论受管目录里有没有好字体/坏配置，产物与不受管目录存在时逐字节一致；
  3. 网页 `web_api` 与桌面 `build_epub` 在同书、同 `modified`、`fonts=False`、无封面下产出逐字节一致的 EPUB；
  4. 桌面封面 `PillowBackend` 同参连画字节一致；网页封面改核 `look` / `textOps` / 文字内容 / 对比度审计与无 `/fonts/` 请求，不跨端比 PNG 哈希。

## 测试数据与 fontTools 夹具设计

### 原则：不依赖 `fonts/` 母版、不依赖 `available_fonts()`

`tests/test_fonts.py` 全面废弃「本机没有思源/Noto 就 skip」与 `_HAVE_FONTS` 门控；`tests/test_cover.py` 字体路径用例不再依赖 `ROOT/fonts` 或「随包目录存在」。所有字体夹具在测试临时目录内用 fontTools `FontBuilder` 现场生成，模块顶层**不 import fontTools**（保证纯标准库环境下 import 测试模块不炸；需要 fontTools 的子集化用例在 `case_` 内延迟 import 并捕获缺失转明确 `_SkippedCase` 或按模块既有 skip 机制处理——在 CI Windows `test` job 装了 `.[dev]` 必须真跑）。

注意现有 `tests/test_fonts.py` 的 `_write_font_stub` 只写 `.notdef`、cmap 为空 `{}`，只能验表头不能验子集化覆盖。0.7.0 需要新的完整造字辅助函数 `_make_test_font(path, ...)`（放在 `tests/test_plugins_fonts.py` 或 `test_fonts.py` 公共辅助区），参数与配方如下：

- **真字形与 cmap（TTF）**：`FontBuilder(1000, isTTF=True)`；`glyphOrder` 含 `.notdef` 与每个被映射字符的 glyph 名（如 `uni4E2D`）；`setupCharacterMap` 用 `codepoint: glyph_name` 映射（含 `ord(ch) > 0xFFFF` 时 fontTools 自动生成 cmap format 12）；每个字符用 `TTGlyphPen(None)` 画一个实心矩形轮廓（`moveTo/lineTo` 画一个 50×50 以上的方块再 `closePath`），避免全空轮廓被 subset 裁掉；`setupHorizontalMetrics` 给非零 advance（如 `500` 或 `1000`）；补齐 `setupHorizontalHeader`、`setupOS2(..., fsType=fs_type)`（必须传 `fsType`，别依赖默认值）、`setupNameTable`、`setupPost`。
- **常用测试字符池**：正文常用字（如「他站在门口望着远处的灯火」）+ 标题字 + 诗字符 + 一个**不在 body cmap 但在 extb cmap 里的扩展 B 字**（如 `chr(0x20000)`，码位落在 `_EXTB_UNICODE_RANGE` 内）+ 一个**任何字体都不含的 BMP 生僻字**（如 `chr(0x9FA5 + 1)` 前先断言不在 body cmap）用于缺字组 `num > 0` 测试。给 body 字体也映射 ASCII 可见字符，避免 `_normalize_chars` 补的 ASCII 全被判成缺字干扰计数。
- **格式与许可参数矩阵**：

| 夹具名（建议） | 格式 | 家族名 / nameID 0,13 | `fsType` | 预期判定 |
|---|---|---|---|---|
| `commercial_ttf` | `.ttf` | 商业家族名（不含任何 OFL 标记），许可写 `All rights reserved` | `0x0000` | **接受**（证明废除 OFL 家族/许可白名单） |
| `edit_ttf` | `.ttf` | 任意 | `0x0008`（可编辑嵌入） | 接受（掩码只拒 `0x0002 \| 0x0100 \| 0x0200`） |
| `restricted_ttf` | `.ttf` | 任意（甚至叫 `Noto Serif SC`） | `0x0002` | 拒绝：受限嵌入 |
| `preview_ttf` | `.ttf` | 任意 | `0x0004`（预览打印嵌入） | 接受（不在禁用位掩码内） |
| `nosubset_ttf` | `.ttf` | 任意 | `0x0100`（可叠加 `0x0008` 测按位与而非相等比较） | 拒绝：禁止子集化 |
| `bitmap_ttf` | `.ttf` | 任意 | `0x0200` | 拒绝：仅位图嵌入 |
| `cmap_otf` | `.otf`（CFF） | 商业或任意非 OFL 名 | `0x0000` | 接受且可子集化为 OpenType |
| `cmap_ttc` | `.ttc` | `TTCollection` 第 0 面放可嵌字体、第 1 面放另一字体 | `0x0000` | 按第 0 面读取/子集化成功 |
| `ttc_bad_face0` | `.ttc` | 第 0 面 `fsType=0x0002`、第 1 面 `fsType=0` | 混合 | 只认第 0 面 → 明确拒绝，绝不偷偷读第 1 面 |
| `zero_byte` | `.ttf` | 0 字节空文件 | — | 拒绝：零字节/非字体 |
| `not_font` | `.ttf`（内容纯文本） | — | — | 拒绝：`fontTools` 打不开 |
| `no_cmap` | `.ttf` | 有效字体保存前 `del font["cmap"]` | `0` | 拒绝：无 `cmap` |
| `no_os2` | `.ttf` | 有效字体保存前 `del font["OS/2"]` | — | 拒绝或按契约明确告警跳过，绝不抛穿打包 |
| `extb_only` | `.ttf` | 家族名随意 | `0` | cmap 故意同时含 ASCII 与 `U+20000`，不含正文汉字（专测「书内无扩展 B 字符时不因 cmap 含 ASCII 而误嵌 extb」） |

- **CFF `.otf` 配方**：`FontBuilder(1000, isTTF=False)`，用 `T2CharStringPen` 或矩形轮廓生成 CharString，调 `fb.setupCFF(psName, {}, charStrings, privateDict)` 替代 `setupGlyf`，其余表同 TTF；测试断言子集产物扩展名与 media-type 对应正确。
- **超大字体测试（既快又钉真默认值）**：
  - 一条用例断言插件大小上限常量 `MAX_FONT_BYTES == 128 * 1024 * 1024`（若开发者拍板其它值以拍板为准），防「补丁调小上限后忘了真上限」；
  - 另一条把上限 monkeypatch 成略小于合法小字体字节数（如 `len(data) - 1`），断言导入/打包前按大小拒绝、报错原因含「大小/过大/MB」且该角色不写进配置、不进入子集化（可用计数桩证明没调子集化）。
- **缺 `fontTools` 模拟**：在插件/字体模块里 monkeypatch `_TTFont` 或延迟 import 辅助函数抛 `ImportError`，并临时从 `sys.modules` 遮蔽 `fontTools`（用 monkeypatch 在 `finally`/上下文管理器里恢复）；断言 `import huoban.cli` 与 `import huoban.plugins.fonts` 在无 fontTools 时成功，`fonts=True` 出合法无字体 EPUB 且带降级告警。

### 测试文本与源文件只读夹具

- 清洗正例基准句：`"在意识到这个信息的时候"` + 空行或换行 + `"，距离她最近的两个番僧当即就想退。"`（来自复现根因的合成片段；自带上下文避免被启发式判成标题）。
- 清洗测试文本统一用带章节首行（如 `第一章 起\n\n...`）的输入走 `clean_text(text, source="合成样本.txt", adjust=...)`，避免无标题短文本走 `whole_book_in_one_line` 或前言分支导致行号语义漂移；行号 `it.no` 按输入原始 `splitlines()` 的 1 基行号算（空行也占行号）。
- 凡断言「输入未被修改」的场景，测试前后对临时输入文件算 `sha256` 比对一致；绝不把真实用户路径写进测试。

## 关键用例矩阵

下面「修前红」列写明在未实现 0.7.0 代码上预期失败的具体断言点。独立新文件 `tests/test_plugins_fonts.py` 建议把 `from huoban.plugins import fonts as plugin_fonts` 放在各 `case_` 内部或辅助函数内 import，使修前跑整个脚本时表现为每条新用例 `FAIL`/`ERROR` 且末行汇总非零，而不是模块顶层 `ImportError` 让同文件所有用例一次性崩掉。

### 字体插件内核、校验、降级与受管副本（`tests/test_plugins_fonts.py` 新增）

| 用例名（建议） | 关键断言 | 修前红原因 |
|---|---|---|
| `case_import_does_not_require_fonttools_or_bundled` | 模拟无 `fontTools` 可 `import huoban.plugins.fonts`；`config.json` 模块无硬编码 C 盘路径 | 模块不存在 |
| `case_fs_type_and_non_ofl_matrix` | 按上表逐一断言接受/拒绝；商业名 + `fsType=0` 接受且家族名不带 OFL 字样；`0x0008|0x0100` 组合值仍因 `0x0100` 被拒；OFL 名字 + `0x0002` 仍被拒 | 旧 `_allow_embed` 因无 OFL 标记拒绝 `fsType=0` 商业字体 |
| `case_rejects_zero_nonfont_no_cmap_no_os2_oversize` | 各坏样本导入或解析返回明确拒绝；不写入 `config.json` 对应角色、不引用不存在文件；默认上限常量等于 128 MiB；调小上限测试超大在子集化前被拒 | 旧逻辑无大小上限与 cmap 显式拒绝 |
| `case_ttc_face_zero_supported_or_rejected` | 合法 `.ttc` 第 0 面成功；第 0 面受限 `.ttc` 在导入落盘前明确拒绝；`plan` 内嵌走 `fontNumber=0` | 新插件接口不存在 |
| `case_managed_import_creates_copies_and_atomic_config` | 导入后 `files/<sha256>.<ext>` 存在、`config.json` 结构与字段名/小写后缀严格匹配（不含路径、`version` 字段外无 UI 状态）；同一文件重复导入幂等不重复膨胀 `files/` | 插件层不存在 |
| `case_managed_original_deleted_and_copy_missing_or_corrupt` | 导入后删除原文件 → `resolve_selection` 仍给出受管副本路径且 `build_epub` 内嵌成功；删掉受管副本 → 该角色空选择 + 1 条告警；把副本改成别的字节（哈希不符）→ 同样单角色降级；恢复坏配置 `config.json`（截断 JSON、错误 `version`）→ 不抛异常、返回空/部分选择与告警；坏 `file` 路径穿越字符串 → 不读目录外文件 | 插件层不存在 |
| `case_config_env_override_and_default_dir` | `HUOBAN_FONT_PLUGIN_DIR` 指向 A 时只读 A；删掉该变量并设临时 `LOCALAPPDATA` 时解析到 `<LOCALAPPDATA>/huoban/plugins/fonts`；绝不触碰真实 `%LOCALAPPDATA%\huoban` | 默认目录逻辑不存在 |

### 角色契约、子集化与 EPUB 结构（`tests/test_fonts.py` 重写夹具 + `test_plugins_fonts.py`）

| 用例名 | 关键断言 | 修前红原因 |
|---|---|---|
| `case_plan_fonts_explicit_roles_only` | `plan_fonts` 只按传入 `roles` 映射选字；传空映射时 monkeypatch `available_fonts` 抛错/计数为 0 证明从未调用自动探测；不选 `body` 只选 `heading` 时只嵌 `heading` | 旧 `plan_fonts` 无参自动 `available_fonts()` 扫描 |
| `case_roles_package_contract_and_order` | 四角色分别选 4 份不同字体（`kai` 与 `heading` 也可选同/不同文件分开测）：EPUB 含 `serif.*`、`sans.*`、`kai.*`、`extb.*`（有扩展 B 字时）4 个字体条目；全部 `compress_type == zipfile.ZIP_STORED`；`mimetype` 仍第一个且 STORED；字体条目顺序在 `main.css` 之后、封面图之前且按 `body → heading → kai → extb`；OPF `manifest` 对应条目齐全且顺序一致 | 旧插件/显式 `roles` 接口不存在 |
| `case_font_face_url_only_and_fallback_chain` | `main.css` 中每条 `@font-face` 的 `src` 含 `url("../Fonts/...")` 且整个 CSS 不含 `local(`；不含写死的 `NotoSerifCJKsc` / `LXGWWenKai` / `HanaMinB` 文件名；`body` 选择器 `font-family` 首位为 `"huoban-serif"`，标题选择器首位 `"huoban-sans"`，诗词/楷体选择器首位 `"huoban-kai"`；`huoban-extb` 块含 `unicode-range: U+20000-2A6DF` 且排在正文之后，原有系统回退字体名仍在其后 | 旧 `_font_face_css` 输出 `local(...)` |
| `case_same_file_multi_roles_one_copy_each_face` | 同一字体路径同时给 `body` 和 `kai`（以及再测 `body`+`heading`）：包内 `OEBPS/Fonts/` 只有 1 个文件、OPF 字体 item 只有 1 条、文件字节与该单角色子集一致；CSS 有 2 条 `@font-face`（family 分别为 `huoban-serif`、`huoban-kai`）指向同一 `url(...)`；`body` 与 `p.verse`（或楷体占位选择器）的 `font-family` 首位分别是 `"huoban-serif"` 与 `"huoban-kai"` | 读码已发现 `FontPlan.fonts` 去重只留首个 family，`_font_css` 只填首个占位符，此断言在现有去重逻辑下会失败 |
| `case_extb_only_when_book_has_extb_chars` | 普通无扩展 B 字的书即使选 `extb` 也不嵌 `extb.*`（用 cmap 含 ASCII 的 `extb_only` 夹具防误判）；含 `chr(0x20000)` 且字体覆盖时嵌 `extb.*`，子集只含用到的扩展 B 字；书有扩展 B 字但所选 `extb` 不覆盖时不嵌 | 旧接口走 pool 自动挑字，无法验证显式选择覆盖边界 |
| `case_missing_chars_uses_explicit_body_and_extb` | `missing_chars` 只读显式 `body`+`extb`；只有 `extb` 没有 `body` 返回 `([], "")`；`body` 缺某汉字但 `extb` cmap 覆盖该字时不报缺；两者都不覆盖的 BMP 字报缺；不再调用 `available_fonts` | 旧签名读 `font_dirs`/`available_fonts()` |

### EPUB/AZW3 接线与降级铁律（`tests/test_fonts.py`、`tests/test_azw3.py`、`tests/test_kf8.py`）

| 用例名 | 关键断言 | 修前红原因 |
|---|---|---|
| `case_fonts_false_ignores_config_and_selection` | `HUOBAN_FONT_PLUGIN_DIR` 里放有效配置和好字体，调用 `fonts=False, font_selection=<非空>`：产物与干净环境 `fonts=False` 逐字节一致（固定 `modified`），无字体告警、无 `font_plan`、无 `OEBPS/Fonts/` 条目 | 新 `font_selection` 参数不存在 |
| `case_fonts_true_empty_selection_byte_identical` | `fonts=True, font_selection={}` 与 `fonts=False` 的 EPUB `data` 逐字节相等，`warnings` 里无字体告警，无 `font_plan` 和 `@font-face` | 旧代码 `fonts=True` 会自动挑系统字体或报「没找到思源/Noto」告警 |
| `case_single_role_failure_only_one_warning_and_rest_embedded` | 参数化单角色失败方式：文件不存在/文件损坏/`fsType` 拒绝/超大/子集化抛错（monkeypatch 子集函数对指定路径抛异常）：每种子情形 `fonts=True` 正常返回 EPUB，坏角色不在包内，其余角色在包内，`warnings` 中关于该角色失败的告警恰好 1 条且含文件名与原因，`_build_alert_items` 后对应告警也只有 1 条 | 旧逻辑对自动池挑字与单角色显式失败口径不符 |
| `case_all_roles_fail_produces_valid_fontless_epub` | 四个角色全传坏文件/坏配置：`build_epub` 与 `write_epub` 均不抛异常，产出 zip 合法、XML 全部可解析（沿用 `_manifest`/章节解析辅助）、`mimetype` 正常、无 `OEBPS/Fonts/` 条目、无 `@font-face`，告警不静默丢失 | 新显式 `font_selection` 不存在 |
| `case_fonttools_missing_degrades_with_warning` | 模拟 `fontTools` 不可用：`fonts=True` 带显式好路径仍出合法无字体 EPUB + 降级告警；`fonts=False` 无任何字体告警 | 新插件入口不存在 |
| `case_azw3_with_and_without_plugin_fonts` | 同一份带插件字体的 EPUB 继续走 AZW3：AZW3 内嵌字体记录与 `FONT` 标志在有字体时生效、无字体/空选择时正常不带内嵌（复用 `test_kf8.py` 现有 `case_font_face_urls_become_kindle_embed`、`case_book_without_fonts_has_no_override_flag` 并补显式插件 EPUB 输入）；`epub.build_epub` 不被改成默认内嵌 | 需开发接入后跑实证 |

### 桌面 jobs、偏好、复核组与 CLI（`test_gui.py` / `test_prefs.py` / `test_format.py` / `test_cli.py`）

| 用例名与落点 | 关键断言 | 修前红原因 |
|---|---|---|
| `test_prefs.py`：`case_fonts_key_unchanged_by_plugin_config` | 存在受管 `config.json` 时 `prefs.load()`/`save()`/`resolve()` 不新增任何插件键，`DEFAULTS` 键集合不变；旧 `prefs.json` 含 `fonts: true` 加载/保存往返后仍是 `True` 且原文件不被重写迁移；桌面默认 `fonts` 仍 `True`、网页 `web_boot.WEB_PREFS_DEFAULT` 与 `boot.js` `WEB_PREFS_DEFAULTS` 仍 `False` | 若开发误改 `prefs.py` 默认或加键则红（保护性用例） |
| `test_gui.py`（纯后端部分）：`case_jobs_build_passes_explicit_font_selection` | `HUOBAN_PREFS_PATH` 写 `fonts:true`、`HUOBAN_FONT_PLUGIN_DIR` 导入字体 → spy `write_epub` 收到 `fonts=True` 且 `font_selection` 含对应 `body` 路径；配置缺失时收到空选择且出包成功；配置损坏/单角色坏时 `_run_build` 成功落盘且 job 告警非硬错误；`fonts:false` 时插件解析函数不被调用（打桩计数为 0） | `jobs.py` 尚未传 `font_selection` |
| `test_gui.py`：`case_review_font_group_requires_body_and_switch` | 四种组合：① `prefs.fonts=False` + 有 body → 4 组无 `font`；② `prefs.fonts=True` + 无 body 选择 → 4 组且页面/review payload 正常打开无错误；③ `prefs.fonts=True` + body 文件损坏/丢失 → 4 组不报错；④ `prefs.fonts=True` + 可读 body → 5 组且 `font` 组结构/note 与旧口径一致。`gui/api.py` `review_detail` 对 4 组正常，对 5 组 `key="font"` 正常返回 | 旧 `_review_groups` 只看 `prefs.fonts` 不看 body，组合②③会多出 `font` 组 |
| `test_gui.py` 或 `test_plugins_fonts.py`：`case_alert_codes_stable_and_no_duplicate` | 直接调 `_build_alert_items(warnings, [])` 喂各类插件告警原文：每条都有非空稳定 `code`（`font_absent`/`font_subset`/`font_not_ofl` 或新登记 code）且 `_ALERT_BRIEF` 有对应短句（若有合并）；单一失败经 `_alerts`/`_merge_alerts` 后只出现 1 次对应条目 | 新告警文案若不命中旧关键词会落到 `code=""` 分支 |
| `test_format.py`：`case_fonts_untouched_uses_prefs_in_the_real_build`（既有保留） | 原断言 `write_epub` 收到 `fonts=False` 保留；建议同步 spy `font_selection`：偏好关闭时不传非空选择（或引擎忽略） | 保护性回归 |
| `test_cli.py`：`case_epub_cli_default_no_auto_pick_and_font_flags` | `python -m huoban epub <txt> --out <dir>`（不带 `--font-*`）退出码 0，stdout 含「未内嵌，只写系统字体回退链」，包内 0 字体条目；`--font-body <f1> --font-kai <f2>` 退出码 0，包内字体文件数与摘要「字体 内嵌 N 套」的 N 一致（N 按实际包内条目计），正文/楷体 family 对应正确；`--font-body <不存在路径>` 仍退出码 0 出包并打印告警；`--font-body <坏路径> --no-fonts` 退出码 0、不嵌字体；参数解析新增四个 `--font-*` 选项 | 旧 CLI 默认从系统挑 OFL 字体或摘要/告警口径不符 |
| `test_cli.py` 纯标准库兼容（CI `cross-platform-linux` 只跑本脚本、不装 fontTools） | 顶层 `import huoban.cli` 不引 `fontTools`；默认无字体、`--no-fonts`、显式不存在路径用例在无 `fontTools` 下也必须直接通过；凡需真实造字/子集化的用例在 `case_` 内检测 `fontTools` 不可用走显式 skip 计数（末行 `N/M passed, K skipped` 明示，CI Windows job 全跑不 skip） | 若顶层硬 import fontTools，Linux 纯标准库 job 当场红 |

### 断包字体、发行链、启动自检与构建（`test_web.py` / `test_project_meta.py` / `test_launcher.py`）

| 用例名与落点 | 关键断言 | 修前红原因 |
|---|---|---|
| `test_web.py` `case_build_web_is_reproducible_and_complete`（改写假工程） | `_fake_project` 不再写 `FONT_MASTERS`、不往假 `ui.html` 放 `@font-face`，假 `huoban/` 树里放 `plugins/__init__.py` 与 `plugins/fonts.py`；两次 `build()` 的 `manifestSha256`、文件数与字节数一致；产物无 `fonts/` 目录；`index.html` 无字体 `@font-face` / 无 `fonts/` 资源 URL；manifest 无 `fonts`/`fontBase`/`coverFonts` 键；manifest `modules` 含 `"plugins/__init__.py"`、`"plugins/fonts.py"`（posix 斜杠相对路径）；若独立 `web/cover_canvas.js` 存在则产物与 manifest `files` 都含它 | 当前 `build_web.py` 强制要求 `fonts/` 三母版否则 `SystemExit` |
| `test_web.py`：`case_web_cache_bust_version_deterministic` | 解析构建出的 `index.html` / `web/manifest.json` / worker 配置：worker 入口 URL、`manifestUrl` 或模块请求规则带内容哈希参数（行为级断言优先：用 `URL` 解析确认参数存在且非纯时间戳——两次同源码构建参数值完全相同；改动假工程里任一 `huoban/` 模块内容后第三次构建对应参数值改变，未改的源码或哈希口径按契约变化） | 旧 `build_web.py` 无内容哈希参数 |
| `test_web.py`：`case_worker_safe_py_and_subpackage_fs_paths` | 行为级测试 `worker.js` 的模块路径过滤（建议抽成纯 JS 函数或用 Node 执行模块过滤函数片段——把源码读取放 `case_` 外的 `_worker_module_list()` 辅助函数，变量名不用 `src`，避开源码断言门禁正则）：接受 `plugins/fonts.py`、`plugins/__init__.py`、普通模块名；拒绝 `../x.py`、`/abs.py`、`a\\b.py`、`plugins//x.py`、`plugins/x.py?v=1`、`a..b/x.py`（若拒绝多点）等 | 旧 `SAFE_PY` 正则不收带 `/` 的子路径 |
| `test_project_meta.py`：`case_release_assets_exclude_fonts_and_licenses`（改写 `case_release_licenses_and_fonts_are_mandatory` 与 `case_package_asset_checker_*`） | `release_assets` 的 `DIST_ASSETS` 与 `missing_assets()` 不含任何 `fonts/` 字体或字体许可证；无 `fonts/` 目录的假源码树 `missing_assets` 只检查 LICENSE/第三方许可/GUI 资源并通过；假 dist 不含 `_internal/fonts` 时 `check_package_assets.py --dist` 退出码 0；若 `check_package_assets.py` 增加「禁止随包字体」反向检查，则放 `_internal/fonts/Noto...otf` 的假 dist 必须退出码非零；`gui.spec` 不含 `fonts` `datas`；`.github/workflows/windows.yml` 命令不含 `tools/fetch_fonts.py`（注意读 workflow 文本的辅助函数放 `case_` 外） | 旧 `release_assets` 强制要求 `REQUIRED_FONTS` 与四份字体许可 |
| `test_project_meta.py`：扩展 `case_pyproject_package_data_covers_gui` 或新增 `case_wheel_ships_fonts_plugin_subpackage` | `pyproject.toml` `packages` 含 `"huoban.plugins"`；`release_assets.WHEEL_ASSETS`（或 wheel 检查辅助函数）要求含 `huoban/plugins/__init__.py` 与 `huoban/plugins/fonts.py`；构造缺这两个文件的假 wheel 跑 `check_package_assets.py --wheel` 退出码非零，含齐时退出码 0（同时保留 `_write_complete_wheel` 与真实 wheel 一致性） | 当前 `packages = ["huoban", "gui"]` 漏子包，重演 0.6.1 漏包事故 |
| `test_launcher.py`：`case_frozen_selftest_requires_bundled_fonts` 改写为 `case_frozen_selftest_does_not_require_bundled_fonts` 及 `case_pipeline_selftest_covers_font_embedding` 更新 | `sys.frozen=True` 下 `s_fonts` 不再要求 `RELEASE_FONTS`（按其新 detail 契约断言，detail 结构先冻结）；`s_pipeline` 在临时 `HUOBAN_FONT_PLUGIN_DIR` 下用临时造字体验证「有插件字体真嵌入 + 无选择时 `fonts=True` 正常降级出包」；`_step_is_ok("pipeline", ...)` 反向自证更新：缺 `fonts` 键仍 False、有 fontTools 时临时字体该嵌却没嵌仍 False，而「无选择降级成功」分支必须判 True | 旧用例直接断言 frozen 缺字体必失败、旧 `available_fonts()` 分支 |
| 文档口径检查（放 `test_project_meta.py` 辅助函数读取 README/docs） | `docs/release-package.md`「可用性自查」改为 `_internal/fonts/` **不应出现**；`README.md`、`docs/licenses/README.md`、`docs/design-assets.md` 不再声称「发行包中包含三份字库 / 许可证打进 `_internal/fonts/`」；仓库里许可证原文文件保留不动 | 当前 README「致谢」明确写发行包含三份字库 |

### 阅读器三项修复之 CSS、KF8、回读与 README（`test_epub.py` / `test_epubread.py` / `test_kf8.py`）

建议新增主用例 `tests/test_epub.py` 的 `case_body_para_class_and_single_side_margin`（测试先行，修前红），辅助 CSS 块解析函数 `_css_rule_body(css, selector)` 写在 `case_` 之外、返回规则块字符串；`case_` 内断言变量名用 `css`、`rules` 等，**不要**出现名为 `src` 的变量或 `read_text()` 调用（`check_source_assertions.py` 正则锁死豁免上限，见 scope「关键风险与跨模块依赖」）。

| 用例名 | 关键断言 | 修前红原因 |
|---|---|---|
| `test_epub.py` `case_body_para_class_and_single_side_margin` | 造含 `body`（默认 kind）、`heading`（`h2.sub`）、`note`、`verse`、`front-title` 及章标题的 book 打包：普通正文 XHTML 元素为 `<p class="para">`；`note` 仍 `<p class="note">`、`verse` 仍 `<p class="verse">`、书名页 `front-title` 特判优先且**不带** `para`；`_css_rule_body(css, ".para")` 含 `text-indent: 2em`、`text-align: justify`、`text-justify: inter-ideograph`、`word-wrap: break-word`、`margin: 0 0 0.5em`，且不含 `line-height`、`orphans`、`widows`；全 CSS 不存在给正文用的裸 `p { ... }` 规则块（正则匹配选择器恰为 `p` 的规则块，不误伤 `p.verse`/`p.note`），`p:not(.verse) + p.verse` 邻段规则保留；`_css_rule_body(css, "body")` 含 `line-height: 1.8` 且不含 `padding-bottom`；`@media (prefers-color-scheme: light)` 块非空 | 旧 `<p>` 无 class、裸 `p` 有 `0.62em` 双向 margin 与 `orphans/widows`、`body` 有 `2.5em` 底 padding |
| `test_epub.py`（并入上条或独立 `case_no_viewport_units_and_img_css`） | 整个 `main.css` 用正则 `r"\d+(?:\.\d+)?\s*(?:vh|vw)\b"` 匹配为 0 处（避免误伤英文单词）；`_css_rule_body(css, "figure.img img")` 含 `max-width: 100%` 和 `height: auto`，不含 `max-height` | 旧 CSS 有 `max-height: 95vh` |
| `test_epub.py` `case_page_break_and_spacing`（改旧断言） | 删掉 `"padding-bottom: 2.5em" in css`，改断言 `body` 规则无底部 padding、`.para` 为 `margin: 0 0 0.5em`；保留章分页 `break-before: page` / `page-break-before: always` / `h1:first-child` auto / `h1.vol:first-child` / `nav li.vol` / 邻段 verse 规则断言 | 旧断言锁死 `2.5em` 底 padding |
| `test_epub.py` 裸类断言改 `.para`（见下节清单） | `case_heading_and_note`、`case_verse_paragraph`、`case_sep_paragraph` 里筛「普通正文段」从 `p.get("class") is None` 改为 `p.get("class") == "para"`（或 `"para" in (p.get("class") or "").split()`），同时断言 `verse`/`note` 类名准确 | 改 `<p class="para">` 后旧 `is None` 筛出空列表必红 |
| `test_epubread.py` `case_image_ratio_classes` | 删掉 `"max-height: 95vh" in css`，改断言四档 `max-width` 保留、`figure.img img` 无 `max-height`、无 `95vh` | 旧断言锁死 `95vh` |
| `test_epubread.py` 新增 `case_self_roundtrip_para_class_is_body` 并跑既有 `case_self_roundtrip_kinds` | 显式构造 `<p class="para">普通段</p><p class="note">注</p><p class="verse">诗</p>`（及自家 `build_epub` 产物）回读：`<p class="para">` 段落 `kind` 为普通正文（`body`），不误判为 note/verse/sep，标题与正文内容逐字不丢；既有 `case_self_roundtrip_kinds` 全绿 | 验证性用例；若 `epubread` 误把未知类 `para` 当特殊类则修前/实现中暴露 |
| `test_kf8.py` `case_kf8_body_typography_is_left_to_the_device`（保留）+ 新增真实产物检查 | 既有剥 `body` `line-height: 1.8` 断言保留；补一条用 `epub.build_epub` 真产物转 KF8（走 `test_kf8.py` 既有构建辅助），断言 KF8 正文流不含 `line-height: 1.8` 写死正文行高、无其它因 `.para` 引起的 KF8 回归；`test_kf8.py` 整脚本直跑全绿 | 验证性回归（`kf8.py` 预期不改代码） |
| `test_project_meta.py`（或 `test_epub.py` 文件级文档用例，读 README 放辅助函数）`case_readme_reader_compat_section` | 根 `README.md` 有且仅有一个二级标题 `## 阅读器兼容提示`（无 `1.`/`一、` 序号），且出现在 `## 设计原则` 之前；小节正文在下一个二级标题之前结束，含三条用户可读提示：Kobo（提到 `.kepub.epub`、Calibre 或 kepubify 转换工具、先备份原 `.epub`、明确「不要只改文件名后缀/扩展名」之意）、微信读书（调小「行距」档）、掌阅（调小「段间距」或「页边距」档）；小节内**不含** `.para`、`vh`/`vw`、`RMSDK`、CSS 类名/代码细节或行号、不含任何小说网站/获取渠道名 | README 尚无该小节 |

### 阅读器三项修复之清洗行首禁则标点并段（`tests/test_clean.py`）

所有用例走 `clean_text(...)` 公共接口（人工参数走 `adjust`）加必要的 `_merge_fragments` 直接单测（用于精确构造 `it.frozen`/`prev.frozen`、`ad` 标记等内部状态而不被前置删广告/切章规则干扰）。修前运行新用例必须全失败且原因正是「逗号等行首标点行没被并回上一段、生成了 2 个段落/含以标点起头的段」。

| 用例名（建议） | 输入与关键断言 | 修前红原因 |
|---|---|---|
| `case_leading_punct_merges_across_blank_and_indent` | 输入含「甲句前半（非句末标点收尾）」→ 一个或多个空行 → `，`/`。`/`、`/`；`/`：`/`？`/`！`/`”`/`’`/`」`/`』`/`）`/`】`/`》` 各起头的续行（参数化循环 17 个字符全测一遍，另加用户复现原句），续行前加全角缩进 `　　` 或普通空格也要并；断言合并后该书章节 body 段数比未修前少 1、合并段文本等于 `normalize_quotes(normalize_punctuation(_join(a, b)))` 的期望结果（拼接函数直接调 `clean` 内既有函数算期望，不硬抄猜测）、合并段中间**不残留断句内部空段/`sep` 场景分隔线**、合并段**不以逗号等标点起头**；同时断言「未隔行无缩进的原有正常合并」结果与新合并结果文本完全一致（决策笔记幂等/等价要求） | 旧 `_merge_fragments` 要求物理相邻 `prev.last_no == it.no - 1` 且无缩进，跨空行/缩进必分成 2 段 |
| `case_leading_punct_three_piece_chain_and_report_counts` | 三行断句：正文载体行 + 空行 + `，后半` + `。结尾`（注意 `it.no` 因空行不连续）：全部并入同一载体段；`CleanResult.merges` 里对应合并记录条数增加 1 处（该组 `lines` 为 `[首行号, 末行号]`、`pieces` 长度 3 且逐片 `line`/`text` 与原文一致、`result` 为完整合并文本），`report["merged"]["groups"]` 与实际并段组数一致、`report["merged"]["absorbed_lines"]` 因本次多吸收 2 行；对 `_merge_fragments` 直接单测断言返回元组第 5 个元素 `wrap_rejected` 保持 0（本规则并段不计入硬折行碎片拒标题数） | 旧逻辑不合并，`merges`/`absorbed_lines` 均对不上 |
| `case_leading_punct_never_merges_excluded_first_chars` | 首字符分别为 `“` `‘` `「` `『` `（` `【` `《` `—` `…` 的行（同样隔空行、上一行未写完收尾），全部**不**被本规则强并（断言它们保持独立段；若个别因旧 `can_merge` 在无空行无缩进时本来就会并，则统一用「跨空行 + 全角缩进」条件构造使旧规则也不并，精确隔离本规则） | 保护性用例：若开发者误把左引号/破折号/省略号加进表，实现后此用例红（修前先确认基线本身不并、用变异方式自证断言有效，或在实现分支上验证） |
| `case_leading_punct_respects_boundaries_and_manual_breaks` | 逐一构造「跨空行前是章节标题/小标题（`is_title`）、前面是广告行（直接构造 `ad is not None` 的 `_Line` 单测 `_merge_fragments` 或 `protect_lines` 保留下来的广告行）、前面是分隔线 `sep=True`（如 `＊＊＊` 行）、当前行是广告或标题、`it.para_start=True`（源文本用 `????` 前缀，如 `????，这段话...`）、`it.no` 在 `merge_breaks` 中（`clean_text(..., adjust={"merge_breaks": [<行号>]})`）、`it.frozen`（源文本对当前行用 `protect_lines`）与 `prev.frozen`（对上一正文行 `protect_lines`）」：断言**一个都不许并**，相邻段落保持分开、文本不被吞改；对 `merge_breaks` 用例额外断言断开的两段文本与手动断开前各自内容完整 | 旧代码虽不并跨空行，但此用例是「实现新规则后不越界」的硬护栏；为证明护栏能抓错，可对测试做一次内存变异（临时把排除条件关掉重跑辅助逻辑或直接断言 `_merge_fragments` 对合成 `_Line` 的行为）或核对开发先红记录 |
| `case_leading_punct_rollback_keeps_blanks_when_no_prev` | 重点验证跨空行弹栈回滚（防「先弹空行再发现前面是标题导致空行丢失」）：① 文档开头（栈空）紧接空行后以 `，` 起头的行（注意中文段落以逗号开头经 `_scan` 是否保留，直接用 `_merge_fragments` 喂 `[blank _Line, comma _Line]` 精确断言）；② `[标题 _Line, blank, blank, comma _Line]`；③ `[分隔线 sep, blank, comma _Line]`；④ `[广告 ad, blank, comma _Line]`：调用 `_merge_fragments` 返回列表与原 `items` 节点数/空行数完全一致（每个 `blank` 节点一个不少、顺序不变、文本不变），逗号行未被焊进标题/广告/分隔线 | 未实现前返回原样列表（本用例是防实现 bug 的反向护栏；对实现代码用「故意不恢复空行」的内存变异自证用例会红） |
| `case_leading_punct_idempotent_and_single_p` | 含多组「跨空行/带缩进 + 17 字符标点」的合成章节：连续清洗两次 `clean_text(render_txt(res1.book))`（或直接 `clean_text(text)` 两次对同输入幂等，以及对清洗产物 `render_txt` 再清洗一次），段落结构与正文文本完全一致；`epub.build_epub` 输出解 zip 解析章节 XHTML：原断点处只有 **1 个 `<p class="para">`** 且文本不以 `，` 开头，整章该处不残留 `div.sep` | 修前生成 2 个 `<p>` 必红 |
| 基线人工/脚本核对（非单条断言） | 见下文「清洗基线核对方法」 | 防盲改 JSON 凑绿 |

## 既有受影响断言盘点与文件归属

以下清单按「文件 + 用例/辅助函数名」定位（不写行号）。为避免 Kettu 并行分支对同一测试文件双写冲突，**本清单的既有测试文件改动统一由开发实现轨道在实现耦合改动时一次认领改完（`test_fonts.py` 重写与 `test_clean.py`/`test_epub.py` 新规则修前用例若由开发轨道写亦可），测试验证轨道在合入开发分支后逐条复核本清单是否落实、补齐遗漏并做全量验证**。双方绝不同时编辑同一个既有测试文件；测试轨道新增的 `tools/clean_punct_diff.py` 与独立新测试文件不冲突。

| 文件 | 用例 / 辅助函数 | 现有断言或耦合点 | 0.7.0 需要的处理 |
|---|---|---|---|
| `tests/test_epub.py` | `case_heading_and_note`、`case_verse_paragraph`、`case_sep_paragraph` | 用 `p.get("class") is None` 筛普通正文段 | 改为筛 `class` 含 `para`（新正文类），`verse`/`note` 断言不动 |
| `tests/test_epub.py` | `case_page_break_and_spacing` | 断言 `"padding-bottom: 2.5em" in css` | 改为断言 `body` 无底部 padding 与 `.para` 单边段距，其余分页规则保留 |
| `tests/test_epub.py` | `case_css_contract` | 断言 `line-height: 1.8`、`text-indent: 2em`、`margin: 0 auto` 等在 CSS 里且默认无 `@font-face` | `body` 保留 `line-height: 1.8` 故仍可过；注意不要加裸 `p` 选择器断言；建议补查 `.para` 块与裸 `p` 块不存在 |
| `tests/test_epub.py` | `case_nav_and_ncx_flat`、其它 `findall(".//xhtml:p", NS)` 用例 | 按 tag `p` 计数/顺序断言 | `<p class="para">` 标签名仍是 `p`，不受影响；跑整脚本确认即可 |
| `tests/test_epubread.py` | `case_image_ratio_classes` | 断言 `"max-height: 95vh" in css` | 改为断言无 `95vh` 且 `figure.img img` 无 `max-height`（易漏！scope 只点名了 `test_epub.py`） |
| `tests/test_epubread.py` | `case_self_roundtrip_kinds`、`case_roundtrip_with_images`、`case_generated_marker_never_skips_real_body` | 自家 `build_epub` → `read_epub` 回环比对段落 kind | `epubread._kind_of` 只按 `_CLASS_KINDS` 整词映射 `note/verse/sep`，`para` 不在表会落到 `body`；跑全脚本实证，不许靠改测试跳过 |
| `tests/test_kf8.py` | `case_kf8_body_typography_is_left_to_the_device` | 断言 KF8 流不含 `line-height: 1.8` | `body` 仍写 `1.8` 但 `kf8.py` 会剥掉；实跑确认（`test_kf8.py` 字体内嵌用例自带测试字体，不依赖 `fonts/` 母版，本 worktree 无 `fonts/` 时已实测通过） |
| `tests/test_gui.py` | `case_review_groups_cover_five_kinds` | 断言组 key 恒为 `["del","merge","chap","tree","font"]` | 默认无受管 body 选择时应为 4 组；改为断言默认 4 组 + 注入可读 body 后 5 组（两个场景各断言一次） |
| `tests/test_gui.py` | `case_review_empty_book_has_no_rows` | 直接 `_group(payload, "font")` 取 `note` | 无 body 选择时 `font` 组不存在会抛 `StopIteration`；改为默认 4 组下不断言 `font` 组，或注入 body 后再断言 `font` 组字段 |
| `tests/test_gui.py` | `_rendered_dom`（内联 Node 脚本与字体前置检查） | `needs_fonts=True` 默认要求 `Noto Serif SC` 真加载，否则 `SKIP_FONT:` 转 `_SkippedCase`；`HUOBAN_E2E_NO_FONTS` 改写 `../fonts/NotoSerifCJKsc-Regular.otf` URL；过滤 `内置 Noto Serif SC 未加载` 控制台报错 | 删除包内字体加载前置、`HUOBAN_E2E_NO_FONTS` 与 `needs_fonts` skip 分支（或改为 `require_layout=True` 但判据改为「页面无字体加载错误且 DOM 就绪」）；删掉 `data-font-status` 耦合；系统字体下所有原先传 `needs_fonts=True` 的量测必须真跑不 skip |
| `tests/test_gui.py` | `case_ui_context_menu_is_the_apps_own_paper`（`menuFont` 断言） | 断言 `"Noto Sans SC" in got["menuFont"]` | 若 `--sans` 栈仍首列 `"Noto Sans SC"`（scope 要求与封面 sans 栈同口径，封面 sans 栈含 `'Noto Sans SC'`）则字符串仍在；同时补断言不依赖已删除的 `@font-face` 加载状态。若 `--sans` 调整，改成断言 computed font-family 与 `--sans` 变量值一致 |
| `tests/test_gui.py` | `case_ui_font_initial_follows_the_prefs_page`、`case_ui_prefs_fonts_row_is_just_four_words`、偏好页开关场景（`#pf-fonts`） | 断言无 `#m-fonts`、只有 `#pf-fonts`、文案恰为「内嵌字体」、无新增字体说明 | **保留不改**，作为「界面零新增入口」的核心回归护栏；跑浏览器确认全绿 |
| `tests/test_cover.py` | `case_font_dirs_put_bundled_first` | 断言 `_font_dirs()[0]` 是项目 `fonts/` 目录（不存在时跳过实际探测） | 改为「`_font_dirs()`（或 `PillowBackend` 字体目录来源）不含项目 `fonts/`，只含系统与用户字体目录」；即使临时造一个项目 `fonts/` 也不能排第一 |
| `tests/test_cover.py` | `case_font_path_searches_all_dirs`、`case_font_missing_raises_cover_error`、`case_font_sans_falls_back_to_serif` | monkeypatch `cover._font_dirs` 并引用 `bundled` 变量/临时目录模拟目录优先 | 继续 monkeypatch 同一目录 seam（若 `PillowBackend` 改为方法内查 `platform_layer.font_dirs` 需同步打桩点），但夹具目录改为「系统目录桩 + 用户目录桩」，不再模拟包内目录；`CoverError` 兜底保留 |
| `tests/test_cover.py` | `case_font_candidates_prefer_variable_weights` | 检查 `_FONT_CANDIDATES` / 回退名含 Noto/SourceHan 等 | 仅当候选表保留可变字重偏好时有效；若只精简 `_font_dirs` 不动候选表则继续通过，实跑核对 |
| `tests/test_launcher.py` | `case_frozen_selftest_requires_bundled_fonts`、`case_pipeline_selftest_rejects_bad_results`、`case_pipeline_selftest_covers_font_embedding` | frozen 缺字体判失败；`available_fonts()` 决定 `embedded` 断言；`fonts.embedded==0` 一律判 `_step_is_ok` False | 按上文矩阵同步改 detail 契约；注意 `healthy` 字典里 `fonts` 字段若加「无选择降级成功」分支，`_step_is_ok` 实现与测试必须一致，不能出现「无选择正常降级」反被自检判红 |
| `tests/test_web.py` | `_fake_project`、`case_build_web_is_reproducible_and_complete` | 用 `build_web.FONT_MASTERS` 造 `fonts/` 假母版，断言 `index.html` 有改写后的 `src: url("/huoban/fonts/...")` | `FONT_MASTERS` 删除后原样直接 `AttributeError`；按上文矩阵重写夹具与断言 |
| `tests/test_project_meta.py` | `_fake_release_tree`、`case_release_licenses_and_fonts_are_mandatory`、`_write_complete_dist`、`_write_complete_wheel`、`case_package_asset_checker_*`、`case_ci_workflow_runs_the_project_gates` | 假树强制放 `fonts/` 与 `docs/licenses` 字体许可；`_write_complete_dist` 硬编码 7 个 `_internal/fonts/` 文件 | 按上文矩阵改假树与 wheel 清单；增加 `packages` 含 `huoban.plugins`、wheel 含插件模块、workflow 命令不再调 `fetch_fonts.py` 的断言 |
| `tests/test_fonts.py` | 全部 `_HAVE_FONTS` / `_write_font_stub` / `available_fonts` monkeypatch / `plan_fonts` 用例（`case_plan_fonts_*`、`case_extb_font_wiring`、`case_commercial_font_rejected`、`case_font_embedding_uses_metadata_not_filename`、`case_three_bundled_ofl_fonts_pass_metadata_check`、`case_fonts_true_without_fonts_degrades`、`case_kai_family_comes_first_in_css` 等） | 商业字体必拒、白名单 `_OFL_FAMILY_MARKERS` 存在、`plan_fonts` 自动 pool、空池告警「没找到思源/Noto」 | 整体重写夹具与断言：商业 `fsType=0` 接受、无白名单限制、显式 `roles` 映射；保留「子集确定性」「前言字进子集」「XML 良构」「STORED」「`fonts=False` 无告警」等有价值旧契约（`test_epub.py` 的 `case_font_subset_includes_front_matter` 只测 `_collect_font_chars`，保留不动） |
| `tests/test_clean.py` | 合并计数、段落数、章数断言（含大量碎行合并样本） | 行首禁则标点放宽后合并数可能增加、段数减少 | 开发实现后先跑整脚本；逐条检查每个失败项是否确为行首禁则标点并段，不许未核对就改预期 |
| `tools/e2e_ui.py` | `Handler` 的 `/fonts/` 静态路由与 `HUOBAN_E2E_NO_FONTS` 404 分支、`run_ink_measure`/`_print_result` 的 `__skip` 字体跳过路径 | 为 `ui.html` 的 `../fonts/...` 供字体文件，字体 404 时标 `__skip` 返回退出码 0 | 删除 `/fonts/` 特殊路由与 `HUOBAN_E2E_NO_FONTS`（不存在任何 `/fonts/` 请求由测试断言）；去掉「缺内置字体」skip 来源，使量测真跑；`prefsfonts` 场景只测 `#pf-fonts` 开关本身，保持原判据不动 |
| `tools/e2e_ink_capture.js`、`tools/e2e_ink.py` | `e2e_ink_capture.js` 开头「先确认包内 Noto Serif SC 真加载」前置检查（`document.fonts.load('13.5px "Noto Serif SC"')`、`data-font-status`、缺字体写 `skip_reason`）与 `e2e_ink.py` 收到 skip 后退出码 0 的逻辑 | CI `browser-e2e` 跑 `inkmeta`、`inkchev`（`e2e_ui.py` 转发 ink 场景），缺 Noto 时会 `SKIP` 但**退出码仍为 0**（假绿） | 删除包内 Noto 前置检查与 `data-font-status` 读取，改为检查界面字体栈已生效且文字节点非零尺寸；同时建议 CI 脚本检查场景输出不含 `SKIP`（见「CI 门禁映射」防假绿条） |
| `tools/ui_resize_check.js`、`tools/e2e_atoms.py`、`tools/e2e_design.js` 等本地设计/量测工具（非 CI 阻断但本地回归可能用到） | 若有 `data-font-status` / `Noto Serif SC` 硬编码判据 | 本地跑 resize 检查时可能报错或误跳过 | 实现轨道改 `ui.html` 时全局 grep `data-font-status` 与 `Noto Serif SC` 一次清干净 |

### 全局自查命令（实现改完后必跑）

在 worktree 根执行，确认 `ui.html` 的字体加载残留与旧 CSS 断言零漏网（排除 `docs/` 归档与 `backups/`）：

```bash
git grep -n -E "data-font-status|NotoSerifCJKsc-Regular\.otf|max-height: 95vh|padding-bottom: 2\.5em|FONT_MASTERS|coverFonts|fonts_embed_failed|fonts_fetch_failed|fetch_fonts\.py" -- huoban gui web tools tests build .github README.md docs/release-package.md
git grep -n "available_fonts\|RELEASE_FONTS\|_OFL_FAMILY_MARKERS\|_OFL_LICENSE_MARKERS" -- huoban gui build tools tests
```

- 第一条命令里允许出现的剩余命中只能是：历史协议/变更说明里明确标注「已废弃/被 0.7.0 覆盖」的存档文字，或测试里专门断言「不含这些字符串」的反断言本身。
- 第二条命令里 `huoban/` 核心生产链（`fonts.py`、`epub.py`、`cli.py`）不得再调用 `available_fonts()` 自动挑字；`RELEASE_FONTS`、`_OFL_FAMILY_MARKERS`、`_OFL_LICENSE_MARKERS` 若不再有任何生产调用方应删除或明确标为遗留本地工具常量，不得被 `release_assets.py` / `launcher.py` 引用。

## 网页真实浏览器端到端方案（Pyodide + IDB + Canvas）

`test_web.py` 在 CI `test` job 里跑，而该 job **不执行 `fetch_pyodide.py`**，所以 `test_web.py` 必须保持纯标准库、只用假运行时夹具，不能依赖真 Pyodide。真实 Pyodide + IndexedDB + Canvas 链路按下面三层补齐：

### 第一层：CPython 直调 `web/py/web_api.py`（无需浏览器，可入 `test_web.py` 或独立 `test_web_api.py`）

已实测 `web_api` 在 CPython 3.12 下可直接 `import` 并调 `dispatch`。**隔离落盘路径（必做）**：`web_api.py` 把会话目录写死为 `Path("/work/%s" % sid)`（构造 `_Session` 处与 `pick_cover` 等共 3 处 `Path("/work...")` 字面量），Windows CPython 下 `Path("/work/...")` 会落到当前盘根目录（如 `G:\work\...`），违反「样本与输出一律留在项目/临时目录内」。测试用 monkeypatch 包一层 `web_api.Path` 重定向到临时目录后再调用（用例结束 `monkeypatch.undo()` 并清 `web_api._SESSIONS`）：

以下写法已在本机 CPython 实跑验证（`prefs_sync` / `import_file` / `build` 全跑通，临时偏好文件确实落在临时目录，没有产生 `G:\work` 外泄目录）：

```python
# 在 case 内用 try/finally（或上下文管理器）保证恢复 web_api.Path 与 web_boot.WEB_PREFS_PATH：
orig_Path = web_api.Path  # 真实 pathlib.Path 类
fake_root = tmp_dir / "work"
fake_root.mkdir(parents=True, exist_ok=True)
def _safe_path(p="", *args):
    s = str(p).replace("\\", "/")
    if s == "/work" or s.startswith("/work/"):
        base = orig_Path(fake_root, s.lstrip("/"))
        return base / orig_Path(*args) if args else base
    return orig_Path(p, *args)
web_api.Path = _safe_path  # web_api 模块全局名 Path 替换为工厂函数，返回真实 Path 对象
# 同时 monkeypatch web_boot.WEB_PREFS_PATH = str(fake_root / "_web_prefs.json")
# 并设 os.environ["HUOBAN_PREFS_PATH"] 为该文件路径、HUOBAN_FONT_PLUGIN_DIR 为 <tmpdir>/font-plugin。
```

**`dispatch` 返回的是 JSON 字符串（Pyodide 的 `pyCall` 里做 `JSON.parse`）**：CPython 直调必须 `json.loads(web_api.dispatch(method, json.dumps(params)))`，不能直接 `.get`。调用参数键按 `_method_*` 分发器核对：`prefs_sync` 传 `{"prefs": {"fonts": True, ...}}`；`import_file` 传 `{"uploadPath": "<绝对路径>", "name": "<文件名>", "source": "<来源名>"}`（返回的 `result["sessionId"]` 供后续用）；`build` 传 `{"sessionId": sid, "fonts": True, "modified": "2026-12-19T00:00:00Z", "meta": {...}}`。用例结束清理 `web_api._SESSIONS` 并还原 monkeypatch。上述准备完成后直调：

- `import_file` 上传合成小书 → `prefs_sync({"fonts": True, ...})`：成功返回、不再出现 `fonts_fetch_failed`、不需要任何母版落盘；
- `review`：`prefs.fonts=True` 无受管 body 时返回 4 组且不触发 `_review_font_problem` / `_review_font_payload_error` 旧报错；有 body 时 5 组；
- `build(..., fonts=True, ...)` 空选择与坏字体路径：返回 `{"ok": True, ...}`，`result["fonts"] is True`、`result["font_files_count"] == 0`、`result["font_files"] == []`，不报 `fonts_embed_failed`；注入好 body 字体时 `font_files_count >= 1` 且包内确有对应条目；`epub.plan_fonts` 在 build 前后身份一致（验证 `_call_epub_build` 计时包裹已还原），`timings` 里保留 `fonts_plan_ms`；
- 用例结束清理 `web_api._SESSIONS`（模块级全局字典），防止会话串测；
- 注意：CPython 层验证不了 `source:'indexeddb'` 与 `fonts_transfer_size == 0`（这两个由 JS `worker.js` 写入结果），留给第三层真浏览器断言；同时不要靠改 CPython 测试去放松 `worker.js` 的契约。

### 第二层：静态/JS 纯逻辑验证（Node 直接跑，不进 CI 也能本地跑）

- `build_web.py` 假树构建与双构建比对已由 `test_web.py` 覆盖；
- `worker.js` 的 `SAFE_PY` 与路径清理若抽成纯函数（或把该函数体抽出在 `node -e` / 临时 `.cjs` 文件里执行断言），可直接验证合法子包路径通过、`..`/反斜杠/查询串拒绝；
- 注意源码断言门禁：`tests/` 里所有 `case_*` 内不出现 `\bin src\b|\bnot in src\b|read_text\(\)` 正则命中（文件读取放辅助函数、变量名避开 `src`）。

### 第三层：真实 Chromium + Pyodide + Canvas（建议新增 tracked 运行器 `tools/e2e_web.py`）

- **为什么建议做成 tracked 脚本**：主仓库 `backups/web-060-*` 里有 0.6.0 时期留下的 CDP 自检脚本（如 `_selfcheck_2b_cdp.cjs`、`_run_2b_selfcheck.py`），但它们都在 gitignore 的 `backups/` 下、CI 干净 checkout 不存在，而且写死了 0.6.0 母版/`coverFonts`/`fonts_embed_failed` 契约。新增一个干净、参数化的 `tools/e2e_web.py`（只依赖 Python 标准库 + 本机 Node 与 Chromium），在测试验证阶段跑、也可挂 CI，是可复现证据。
- **运行器结构要点**：
  - 参数：`--dist <dist/web 目录>`、`--chrome <浏览器路径，默认读 CHROME>`、`--node <node.exe，默认 PATH 解析并优先 .exe>`、`--scenario <名称，可多次或 all>`；退出码非零即失败。
  - Node 脚本写到 `tempfile` 下的 `.cjs` 文件再执行 `[node_exe, script_path, ...]`（不走 `node -e <长脚本>`、不经 `node.CMD`），spawn Chromium 用独立 `--user-data-dir` 临时 profile 与 `--remote-debugging-port=0`（读 stderr 的 `DevTools listening on ws://...` 或轮询端口文件），每个场景结束关闭 WebSocket、kill 进程树并清理临时目录。
  - Python 静态服务绑定 `127.0.0.1` 随机端口托管 `dist/web/`，**所有响应默认带 `Cache-Control: max-age=600`**（模拟 GitHub Pages 缓存头），同时记录每条请求的路径与查询串日志供「无 `/fonts/`、无外网」断言读取；另起请求记录确认没有任何对外网域名的请求（页面与 worker 只发 `127.0.0.1`）。
- **字体夹具传递**：测试运行前用 Python fontTools 在临时目录生成好小体积 TTF（正文、标题、楷体各一，合计几百 KB 内），base64 编码后通过页面脚本 `Uint8Array` 解码成 `ArrayBuffer` 写入 IndexedDB——不需要也不允许从 `/fonts/` 或外网下载母版。

#### 场景 `web_plugin_fonts`（IDB 正常、删除、损坏与隔离）

页面上下文执行的标准注入辅助函数（测试脚本内嵌在页面 `Runtime.evaluate` 中运行）：

1. 打开数据库：`const req = indexedDB.open('huoban-plugin-fonts', 1)`；`req.onupgradeneeded` 中若无 `fonts` store 则 `db.createObjectStore('fonts', {keyPath: 'role'})`；等待 `onsuccess`。
2. 写入记录：`const tx = db.transaction('fonts', 'readwrite'); tx.objectStore('fonts').put({role, name, sha256, bytes: buf.byteLength, data: buf});` 等待 `tx.oncomplete` 后再触发引擎动作（不要在 `oncomplete` 前调 `build`）。
3. 通过 `window.HuobanWeb` 暴露的 `api`（或页面已接好的 `window.pywebview.api`）走真实链路：`prefs_save({fonts: true})` → 等待 `ensureWorkerPrefs`/`prefs_sync` 完成 → `import_file` → `review` / `build`（注意 `job_poll` 轮询到 `done` 取结果）。为避免页面 `ui.html` 视图遮挡，也可直接用页面加载完成后的 `window.pywebview.api` 方法（它就是 `boot.js` 的兼容桥），但要断言 `ui.html` 主界面本身能正常打开到导入/复核视图。

断言项：

- `fonts=false`（网页默认）下即使 IDB 里有好字体：不嵌入字体、EPUB 字体条目为 0、无字体告警（`fonts=False` 完全忽略配置）。
- `fonts=true` 且 IDB 无任何记录：连续跑 `prefs_sync`、`review`、`build` 全部成功；`review` 为 4 组；`build` 返回非错误对象、EPUB 正常下载/字节可取、包内 0 个字体文件、结果含字体未内嵌告警或空告警（无硬错误页），**绝不出现** `fonts_embed_failed` / `fonts_fetch_failed`，`fonts` 顶层字段为 `true`（布尔）、`font_files_count` 为 `0`、`fonts_transfer_size` 为 `0`。
- `fonts=true` 注入 `body`/`heading`/`kai` 三条好记录后：EPUB 包内有对应角色字体条目，`font_details` 每项含 `role/name/bytes/sha256/source:'indexeddb'`，`fonts_transfer_size == 0`；`review` 在有 body 时返回 5 组。再只选 `body` 与 `kai` 同一字体文件注入时，包内只有一份字体文件（同文件去重在网页同样生效）。
- 删除 IDB 中 `heading` 记录后重新 `build`：EPUB 里 `heading` 不再嵌入，其余角色仍在；再把 `kai` 记录改成 sha256 正确但内容为随机字节（非字体）→ 只退化 `kai`、有告警、书照常出；把 `sha256` 字段改成全零（与真实字节哈希不符）→ worker 层校验即拦下该角色、写告警、不污染 Pyodide 字体目录。
- 在测试页面临时 hook `indexedDB.open` 让它同步抛异常（`Object.defineProperty(window, 'indexedDB', ...)` 或在开页前 `Page.addScriptToEvaluateOnNewDocument` 注入，模拟隐私模式/IDB 不可用）→ 重新加载或新 worker 后 `fonts=true` 出包成功且降级，不抛主线程错误页（页面无 `#error` 视图跳转或 `HuobanWeb.getStatus().lastError` 无未恢复致命错误）。
- 全程静态服务器请求日志：**没有任何 `/fonts/` 或路径含 `/fonts/` 的请求**，没有任何非 `127.0.0.1` 外网请求。

#### 场景 `web_cover_canvas`（封面预览、换一个、自动封面打包与降级）

- 导入一本正文小书，调 `api.preview_cover(jobId, {})`（或走界面元数据页触发预览）拿到 `{data_url, look, look_key, ...}`：对外字段与原契约一致（有 `data_url` PNG、`look`、`look_key`），`data_url` 能 `new Image()` 解码成功且尺寸等于封面尺寸；内部返回若含 `base_png`/`text_ops`（或以 `web_api` 直出结构为准）不泄漏到 `ui.html` 的新分支——`gui/ui.html` 的 `showCoverImage` 与「换一个」代码保持零改动（用 `git diff` 核对 `gui/ui.html` 的封面渲染函数与源码 diff，或行为点击「换一个」验证队列推进、`look_key` 变化或按队列轮转）。
- **中文文字确实画上去的像素判据**（比「PNG 非空」强得多，能抓住「只画了底纹没画字」）：
  - 在页面主线程把返回的 `data_url` 画到离屏 Canvas `getImageData`，同时取一次「仅底图无文字」的对照图（或直接断言画布非背景色像素簇呈多个离散字形块：文字区域存在大量与周边底色对比度 ≥ 4.5 的像素，且不同版式/标题下像素分布不同；把标题改成另一个字串「荒原狼群与山海」再预览，`look` 相同时文字像素掩码必须明显改变——若文字层没画，改标题前后像素会完全一样）；
  - 更直接的可核对断言：相同 `look` 下，换标题后合成 PNG 的像素哈希改变；仅换底纹 seed 而标题固定时文字区域仍在预期版式位置。
- 用预览选中的 `look_key` 触发自动封面 `build`（`coverMode: 'auto'`、`coverLook: <预览返回的 look>`）：
  - 构建成功，EPUB zip 内有封面图片条目且字节等于结果 `cover_artifacts` 对应 PNG（sha256 一致），封面页在 spine 中；
  - 结果记录的 `look`/`coverLook` 与预览同款；
  - 封底 `make_back_cover` 产物仍是 Pillow 直出的纯纸纹+印（字节与同参桌面/本地 Pillow 封底同口径可比，且 `back_png_sha256` 与产物内封底图一致）。
- 对照检查：跨端不比封面 PNG 哈希，但核对同标题同 `look` 下 `textOps`（或 `text_ops`）里文字拼接完整覆盖标题与作者（无缺字漏字，除明确的换行符外字符多重集与输入一致）、`deco` 为 `True` 的重影项不影响主文字存在性。
- 度量桥验证：在页面 hook `Worker` 消息或注入计数器统计内部度量桥请求——一次封面计划触发的度量批量请求次数 ≤ 1（或按冻结契约的常量上限，绝非每个 token 一条消息），且消息里携带的是批量字符串数组；模拟度量桥返回错误/超时后重试封面预览或打包：回退估算继续排版、结果或内部标记带降级标记、书照常出。
- Canvas 合成失败回退：注入 hook 让 `composeCoverText` 抛异常（或对合成用 canvas 让 `getContext('2d')` 返回 `null`）→ `build` 仍成功返回，走「无封面」路径，不报打包硬错误。
- `capabilities` 边界：`HuobanWeb.capabilities.methods` 中**不含**度量桥或 `compose_cover` 等内部方法名（若开发把 `compose_cover` 做成纯内部消息 bridge 而非 RPC method，则断言 `window.pywebview.api` 上也没有对应公开方法；以冻结契约为准——内部桥不暴露给 `ui.html` 公开 API）。
- 全程无 `/fonts/` 网络请求、控制台无字体加载报错（`document.fonts` 无 status 为 `error` 的条目，网络日志无 404 字体）。

#### 场景 `web_cache_bust`（模拟 GitHub Pages 10 分钟缓存）

- 断言首次打开 `index.html` 的网络请求日志中：worker 脚本 URL、`web/manifest.json` URL 都带非空版本查询参数（值随构建内容变）；worker 拉取的每个 `/huoban/*.py`（含 `/huoban/plugins/fonts.py` 与 `/huoban/plugins/__init__.py`）URL 要么带同样的版本参数，要么按冻结契约带内容哈希参数。
- Pyodide FS 内部路径正确：在页面上下文无法直接读 worker `py.FS`，可在场景里通过导入/打包间接证明——`huoban.plugins.fonts` 能 import（若 FS 路径带 `?v=`，文件会写进带 `?` 的文件名或目录，Python `import` 必然失败）。再加一条内部诊断或 `info` 模块计数检查 `modulesCount` 与 manifest `modules` 数量对应。
- **旧缓存复现法（核心验收）**：用同一台静态服务器开两个内容代际——第一次先用「代际 A」构建（版本标识由测试临时在副本里改成可识别串 `A`，或在 `dist/web` 测试副本里改 `huoban/__init__.py` 字符串），浏览器 profile 普通打开拿到 `A` 并让响应带 `Cache-Control: public, max-age=600` 全部进 HTTP 磁盘缓存；然后在磁盘上把静态目录替换成「代际 B」构建（版本标识 `B`，manifest 哈希随之变化），**浏览器用同一个 profile、不做清缓存、不做 `Page.reload(ignoreCache=true)`、不按硬刷新，只执行普通 `location.reload()` 或新开页面导航**：
  - 页面读到的 `app_info().version`（或 `info().huobanVersion`）与 worker `ready` 的 `__version__` 都是 `B`；
  - 网络日志里新 worker/manifest/模块的带哈希 URL 被请求且拿到 200（或由新哈希 URL 避免命中旧缓存），未出现「页面新、worker 旧」的混代；
  - 同一代际重复普通刷新时资源可命中缓存（证明缓存机制仍工作，只是把 URL 随内容失效）。

## 桌面 PyInstaller onedir 与手动注入验收

纯网页版发版**不上传**桌面 zip 资产，但 CI `build-windows` 仍会构建桌面 zip 并跑自检，本地也必须实跑桌面打包验证：

```bash
python -m PyInstaller build/gui.spec --noconfirm --clean
```

- **产物结构**：`dist/huoban/huoban.exe` 存在；`dist/huoban/_internal/fonts/` 目录**不存在**；`_internal/` 下也没有散落的 `.otf`/`.ttf` 字体母版或 4 份字体 OFL/Hanazono 许可证 txt（第三方 Pillow/fontTools/webview 许可证仍在 `_internal/licenses/`）；`huoban/plugins/fonts.py` 被打进包（onedir 的 PYZ 内模块可由自检 import 间接证明，或用 `pyi-archive_viewer` / 运行自检链路证明）。
- **启动自检（正常路径）**：在干净临时环境变量（`HUOBAN_FONT_PLUGIN_DIR` 指向空临时目录）下运行 `dist/huoban/huoban.exe --selftest`，180 秒内退出、退出码 0，旁边 `huoban-selftest.json` 的 `ok == true`；`s_fonts` 与 `s_pipeline` 均 `ok == true`，无因缺随包字体的失败。
- **自检反向注入**：把整个 `dist/huoban` 复制到临时目录，把 `_internal/gui/ui.html` 改名为 `ui.html.off`，跑 `huoban.exe --selftest`：退出码非 0、`huoban-selftest.json` 的 `ok == false`（证明自检没有被改松）。
- **手动注入三字体与退化一份**（用环境变量把插件目录隔离到临时目录后调用打包 API，或直接驱动 `huoban.exe` 对应的内部 API 层——注意 `huoban.exe --selftest` 之外桌面 GUI 不自动提供导入 UI，0.7.0 禁止为此加 UI）：
  - 用 `huoban.plugins.fonts.import_font` 往隔离插件目录导入 body、heading、kai 三份不同测试字体（ kai 用 `kai` 角色、heading 用 `heading` 角色）；
  - 造一本正文含 `body`、章标题/标题段与 `verse` 诗词的书，按桌面 `prefs.fonts=True` 跑 `gui/jobs.py` 打包路径（或启动 `huoban.exe` 自检/源码 `python -m gui.app` 在隔离环境下操作一次完整界面导出）→ 解开 EPUB 验证 `serif.*`、`sans.*`、`kai.*` 三个文件都在包内且 CSS 对应 family 正确，诗词段使用 kai 回退链；同书另出一份 AZW3 确认带字体路径不炸；
  - 删除受管目录中 `heading` 对应的 `files/<sha256>.<ext>` 文件后重新打包 → EPUB 正常产出，`sans.*` 消失（或该角色回退），正文与诗词字体仍在，完成页只有 1 条关于该角色字体缺失的人话告警、不弹错误页；
  - 同时核对桌面有插件字体与无插件字体两种配置下 `fonts=False` 产物完全一致。

## 清洗基线核对方法（禁盲改 JSON）

### 已提供的核对工具与修前快照

本步已新增 `tools/clean_punct_diff.py`（纯标准库 + 仓库内模块，不写样本、不改基线 JSON）：

- `snapshot --out <json路径> [--work <reflow临时目录>]`：按 `tests/clean-baseline-050.json` 中每个样本的 `kind`/`path` 复现官方口径（`epub` 样本先 `read_epub_with_report` → `render_txt` → 写成 `<原名>.txt` → `clean_file`；`txt` 直接 `clean_file`），同时保存官方五键 `fingerprint` 与**完整非空段落/章节块序列及块间空段数**，并记录当前 `huoban/clean.py` 的 sha256；样本只读，`work` 临时目录放在当前 worktree 的 `backups/` 下。
- `verify --before <before.json> --after <after.json> [--report <report.json>]`：对每本有变化的样本做严格双指针匹配——只允许把「紧邻其后的一个或多个非标题、非分隔线、内容首字符属于 17 字窄表的正文块」并入首块（用与 `clean.py` 完全相同的 `_join` + `normalize_punctuation` + `normalize_quotes` 核算拼接结果），被并块之间的空段消失合法，但**首块之前的空段数量变化**、**跨章节标题/跨类名焊接**、**字符增删改**、**左引号等非表内字符起头的行被并**、**样本缺失/新读取出错**一律计为「无法解释的变化点」，退出码非 0 并输出样例。同一 `clean.py` sha 下快照若不同也直接判非确定性失败。
- `selftest`：7 条正反自证用例（跨空行合法、三片链式合法、跨章标题焊接拒、重复块拒、段前空段误删拒、改字拒、左引号强并拒），本步实测 `7/7 passed`；另在本机真实样本快照上人工注入一处「非行首标点并段」做反证，`verify` 返回退出码 1 并输出 `VERDICT: FAIL`。

本步已在**未改 `clean.py`（sha256 `119c577b37c319b4ec169d4a3677e4f6d7280ebca4b54b230f06e58e7016f224`）**上生成修前快照，保存在本 worktree 忽略目录：

- 文件：`backups/test-0.7.0/clean-paragraphs-before.json`（样本数写入 JSON 的 `count`，`errors` 为空字典；含真书正文段落，**绝不提交 git**）；
- 注意：若测试验证在另一个 worktree 执行，且其合并基准仍是 `clean.py` 未改状态，可在合入开发代码**之前**先跑一次 `snapshot` 生成该 worktree 自己的 `before.json`（最快、无跨 worktree 路径依赖）；若合入开发代码后补抓修前快照，用 `git worktree` 或临时目录 checkout 未改 `clean.py` 的基线提交跑一次 `snapshot` 即可，不要在已改 `clean.py` 的树上直接抓 `before`。

### 标准核对流程

1. 开发实现前（或基线提交上）跑 `snapshot` 得 `before.json`。
2. 实现 `clean.py` 后跑 `snapshot` 得 `after.json`（输出到 `backups/test-0.7.0/`）。
3. 跑 `verify --before ... --after ... --report backups/test-0.7.0/verify-report.json`：
   - 退出码必须 0、`VERDICT: PASS`、`unexplained_points == 0`、`new_error_count == 0`；
   - 汇报里记录：基线总样本数、不变样本数、发生变化样本数、预期行首禁则标点并段处数、被并掉的非空块数（段落减少量），并附工具生成的非预期点统计（应为 0）。
4. 若 `verify` 报 `FAIL`：把 `bad_sample_examples` 对应的原文形态逐条贴出来分析，回头修规则，**禁止**先改测试或基线放行。
5. 同时跑 `python -B tests/test_clean.py`、`python -B tests/test_clean_baseline.py`（先 mkdir `backups/clean-baseline-050`）与 `python -B tools/clean_baseline.py check`：
   - 已知 `clean-baseline-050.json` 是 0.5.0 存档，在未改代码的当前基线上就已有 18 个样本与官方 `_current_fp` 不一致（其中 2 个 `b1` txt 章节识别差异、16 个 `b2` EPUB reflow 后字符数小差异）。这些是**修前既有漂移**，与 0.7.0 无关；`verify` 因为以同代码版本的 `before.json` 为锚，不受这 18 个历史漂移干扰。
   - 官方 `python -B tools/clean_baseline.py check` 的输出应与 `verify` 的变化样本集合交叉核对：区分「历史 18 个既有漂移」与「0.7.0 新增变化」。
6. 更新基线 JSON 的权限与方式：`tests/clean-baseline-050.json` **只由改 `clean.py` 的写入方**更新，测试验证轨道独立复核 `verify` 报告；逐样本用 `python -B tools/clean_baseline.py update --batch <batch> --sample <id>`（先确认该样本全部 diff 都通过第 3 步 `verify`）更新，不做不带 `--sample` 的整体盲刷。那 18 个历史漂移样本是否顺手更新进基线 JSON 须先问开发者——若开发者不授权顺带更新，保留原值并在汇报里单列说明，不能借 0.7.0 之名夹带更新。
7. 若 `test_clean.py` 或 `test_clean_baseline.py` 内写死的合并数/段数预期需要改：同样逐处核对失败项确属行首禁则标点并段后才改断言，并在汇报里列出改动的用例名与每处改动原因。

## CI 门禁映射与静态棘轮

`.github/workflows/windows.yml` 各 job 与本地等价验证命令如下（本地全部用开发机 Python，跑之前设好 PATH 的 `G:\software\nodejs` 与 `CHROME`）：

| CI job | CI 内步骤 | 本地对应命令 / 必过判据 |
|---|---|---|
| `test`（windows-latest × Python 3.10/3.12） | `ruff check --select F,E9,B .` | 同命令，退出码 0。开发机 3.12 上另建议 `python -m compileall -q huoban gui web/py` 或关注 3.10 不兼容语法（`requires-python >=3.10`，代码里类型写法避免 3.12-only 语法） |
| `test` | `check_complexity.py` | `python -B tools/check_complexity.py` PASS（`C901/PLR0912` 豁免只减不增）。拆 `TextBackend`/`_merge_fragments`/`jobs.py` 新分支成小函数，不要往已豁免长函数里塞分支；本地跑前确认用的是带 ruff 的开发机 Python |
| `test` | `check_source_assertions.py` | `python -B tools/check_source_assertions.py` PASS。新增 CSS/worker/README 断言：文件读取放 `case_` 外辅助函数；`case_` 内不出现 `in src`/`not in src`/`read_text()`；新增测试优先用行为断言 |
| `test` | 逐个 `python -B tests/test_*.py`（含自动新收的 `test_plugins_fonts.py`） | 逐个直跑，每个脚本退出码 0、末行 `N/M passed`（`N == M`）或明确理由的 `N/M passed, K skipped`；skip 逐条写原因进汇报；无 `fonts/` 母版也不得再产生字体 skip |
| `test` | `python -B tools/smoke_test.py` | 全过（冒烟按模型/TXT 产物断言；若冒烟内部解 EPUB 数 `<p>` 或匹配 CSS 需检查是否受 `.para` 影响并同步，当前 `grep fonts` 未命中不代表段落断言无耦合） |
| `test` | `check_version.py`、`pip wheel . --no-deps -w dist`、`check_package_assets.py --wheel-dir dist` | 开发期 `__version__` 保持 `0.6.1` 且 `check_version.py` PASS；wheel 含 `huoban/plugins/__init__.py`、`huoban/plugins/fonts.py` 与既有 GUI 资源 |
| `test` | wheel 安装到临时目录后 `python -m huoban --help` | 本地用隔离 `--target <tempdir>` 安装 wheel，在临时目录 cwd 下跑 `python -m huoban --help` 退出码 0 |
| `cross-platform`（ubuntu-latest，纯标准库） | `import huoban.cli`、`python -B tests/test_cli.py`、`tools/check_portable_paths.py` | 本机模拟：新建干净 venv **不装任何第三方包**（或临时用 import hook 屏蔽 `fontTools`/`PIL`）跑这三条全部退出码 0；`huoban/plugins/__init__.py`、`huoban/plugins/fonts.py` 顶层不得 import `fontTools`/`PIL`；插件路径不硬编码 `C:\` |
| `browser-e2e`（windows-latest，Chrome） | `e2e_ui.py --only tick/inkmeta/inkchev/prefsfonts` | 本地用 Playwright Chromium 逐场景跑 `--only`，退出码全 0 且输出里**没有 `SKIP 缺字体`**（防假绿：由于 `e2e_ui.py` 与 `e2e_ink.py` 对 skip 都返回退出码 0，建议在 workflow 里对每个场景把输出 tee 到日志并断言不含 `SKIP` 字样，否则 0.7.0 删掉 `fonts/` 后仍可能因别的 skip 静默漏测） |
| `build-windows` | 去 `fetch_fonts.py`；保留 `fetch_pyodide.py`、`check_web_build.py`、wheel、`check_package_assets.py`、PyInstaller onedir、`--selftest` 与缺 `ui.html` 反向自检、打 zip artifact | 本地全跑一遍；`check_web_build.py` 两次构建产物逐字节一致（把 `backups/pyodide-314.0.8` 复制到 worktree 默认路径再跑，或确认 `check_web_build.py` 支持 `--pyodide` 传参）；`_internal/fonts/` 不存在；自检正常与反向注入都符合预期 |
| 新增网页 e2e（建议挂 `build-windows` 或给 `browser-e2e` 加 `fetch_pyodide.py` + `build_web.py`） | 跑 `python -B tools/e2e_web.py --dist dist/web --chrome <chrome>` | CI 选 `build-windows` 挂载最省事：该 job 已下载 Pyodide、构建静态产物且有 Chrome 与 Node（windows runner 自带真 `node.exe`，无 `.CMD` shim 问题），在 `build_web` 之后、PyInstaller 之前或之后加一步即可；`check_web_build.py` 与网页 e2e 互不修改源码产物（e2e 读 `--dist` 副本跑，避免把测试临时文件写进待比对的构建目录） |

### 不并发与重跑纪律

- `test_kf8.py`、`test_gui.py`、字体子集化大批量测试、`clean_punct_diff.py snapshot`（内部已用 `ProcessPoolExecutor` 并行）不要同时并发跑；每批跑之前确认 `HUOBAN_FONT_PLUGIN_DIR` 与 `HUOBAN_PREFS_PATH` 指向独立临时目录。
- 同一份代码同一条命令跑出不同结果（如封面字节、EPUB sha、合并数偶发不同）时，立刻停止下结论：写循环脚本连跑至复现失败（上限设合理次数如 30 次），每次保存完整 stdout/stderr 与临时环境信息到 `backups/test-0.7.0/flaky-logs/`，抓到那次红并定位后再修。

## 发版前后验证清单（仅开发者明确说「发版」后执行）

开发实现与测试验证阶段：保持 `huoban/__init__.py` `__version__ = "0.6.1"`，不提前写 `CHANGELOG.md` 的 0.7.0 段落（`check_version.py` 强制两者同步，拆开必红），不 push、不合 `main`、不打 tag、不改 `todo/0.7.0.md` 条目、不自行归档。

开发者验收全部通过并明确说「发版」后，按以下顺序验收（push/main/tag/Release/Pages 动作由发版步骤授权执行）：

1. **版本与 CHANGELOG 同一提交**：`__version__` 改为 `0.7.0`；`CHANGELOG.md` 顶部新增 `## [0.7.0] - <日期>`。CHANGELOG 只写用户可感知内容：内部字体插件试点、不再随包带字体、内嵌开关未配置字体时走系统回退、网页封面文字改用浏览器系统字体绘制（不暴露新入口），以及阅读器两项文案口径「修复部分阅读器上段间距过大、页底留白过大及插图排版导致的加载卡顿」「修正断句处以逗号开头被误分为两段」；不含站点/渠道/公众号名。`README.md` 的字体说明与体积说明同步更新（去掉发行包带 3 份字库、`_internal/fonts/` 与旧体积描述）。
2. `python -B tools/check_version.py` 通过；本地全量测试 + 冒烟 + wheel/dist 资产检查 + `check_web_build.py` 重跑全绿；工作树 `git status` 干净（除 `.gitignore` 忽略项）。
3. 推送 `main` 后跑 `python -B tools/check_remote_ci.py`：远端本次运行**所有 job** 全绿（`test` 3.10/3.12、`cross-platform`、`browser-e2e`、`build-windows`），不允许带红打 tag。
4. `python -B tools/check_release_links.py` 全过；`docs/release-link-checklist.md` 第 7 条标「不适用（纯网页版）」并写明原因（纯网页版无桌面 zip / `.sha256` 资产）。
5. `python -B tools/cut_tag.py --dry-run` 两道门都过后再 `python -B tools/cut_tag.py 0.7.0`：tag `v0.7.0` 必须指向 `__version__` 恰为 `0.7.0` 的那个提交（`git show v0.7.0:huoban/__init__.py` 核验），不是后续 HEAD。
6. 建 GitHub Release：`gh release create v0.7.0 --title "活板 0.7.0" --notes <CHANGELOG 0.7.0 段落>`；**不上传任何 zip 或 `.sha256` 文件**（`gh release view v0.7.0 --json assets` 断言 `assets` 为空数组）。若开发者临时明确要求附桌面 zip，再按 `docs/release-package.md` 本地已验包字节一致口径补传并在 CHANGELOG 写包名。
7. **发版后同步 Pages（0.6.1 曾漏）**：
   - `python -B tools/check_web_build.py` 确认可复现；
   - 在独立的 `gh-pages` checkout 里执行 `python -B tools/build_web.py --out dist/web --pyodide <pyodide 目录>`，检查 `dist/web/` 无字体文件、体积符合预期，提交并推 `gh-pages`；
   - 等 GitHub Pages 部署完成后，线上核验：`huoban/__init__.py` 的 `__version__ == "0.7.0"`；线上 `web/manifest.json` 的内容 sha256 与本地构建摘要一致；
   - 浏览器用带旧缓存的普通 profile（模拟 10 分钟 `max-age=600` 内第一次访问新版）**普通刷新（不清缓存、不 ignoreCache）**打开线上地址，断言实际加载的新 worker 与 `huoban/__init__.py` 显示/返回 `0.7.0`，页面无 `/fonts/` 请求、封面 Canvas 中文正常、上传小书能正常出 EPUB。

## 真机边界、BUG 关闭与汇报口径

- **不追收用户原书**，验收不以拿到用户原书为前提；但如果未在真机上实际测试，所有测试报告、BUG 汇报、测试期说明里必须原样写明 **「未经真机复测」**，不得用单元测试/CSS 断言代替真机声称「已修好」。
- **Kobo 项额外固定句**：汇报与验收说明中写明 **「清除已知高危诱因，未做用户原书与真机保证」**（不宣称 Kobo 真机根除 Loading，不宣称 `.kepub.epub` 已默认转换）。
- 微信读书墨水屏与掌阅 Tango 2S：若开发者自行真机体验，汇报可写「开发者真机已验 + 开发者验收结论」；开发者未验前写「未经真机复测」，最终以**开发者明确验收通过**才算 BUG 关闭。`todo/0.7.0.md` 条目移除与归档由写条目的窗口在开发者验收后执行，测试/修复窗口不删条目。
- 每个 bug 修法若涉及判定规则变化，按 `docs/bugfix-workflow.md` 在汇报里写一行 `决策笔记：写 / 不写 + 一句理由`（这三项阅读器修复决策笔记已写好，如实现细节被实测推翻需回补笔记）。单个 bug 修完当时不写 `CHANGELOG.md`；测试期新发现的 bug 沿用 `0.7.0` 版本号修复，不新占版本号，修复记录写进 `CHANGELOG.md` 该版本「修复」小节（由发版阶段统一落笔的口径以开发者指示为准）。
