# 活板网页版运行时协议（阶段 1A + 1B + 1C + 1D + 1E + 0.7.0 字体插件/Canvas 封面）

- 状态：阶段一第五小单（1E）已更新契约；实现见 `web/boot.js`、`web/worker.js`、`web/py/web_boot.py`、`web/py/web_api.py`。1A 的 info / import_file / build / cancel 契约保持向后兼容（见「1A → 1B 变更」）。
- 范围：1A 引擎信息、TXT 清洗摘要、EPUB 构建、取消重建；1B 复核数据链路（review / review_more / review_detail / apply_adjust / force_import / validate_adjust）与 EPUB 导入；1C 封面链路（素材/字体装载、pick_cover / preview_cover / 自动与来源封面、封底）与 AZW3(KF8) 导出、多产物 build。1D 补齐内嵌字体（`fonts=true` 三份母版按需拉取 + 浏览器缓存 + 子集化/嵌入计时 + 错误对象）。1E 补界面接入前的兼容桥：localStorage 网页偏好（prefs_load / prefs_save）、app_info 网页字段、关于页外链（about_links / open_url）、真实选文件（pick_file）、拖放令牌桥（window.__onDropPath）与产物下载（download）。`gui/ui.html` 仍未接入（阶段二）。增量契约按序见文末「阶段 1C 增量契约」「阶段 1D 增量契约」与「阶段 1E 增量契约」，冲突处以更后者为准。
- 本文件是 RPC 与 `window.pywebview.api` 兼容桥字段契约的唯一来源；实现与自检以此为准。

## 分层与传输

1. **主线程**：`web/boot.js` 提供 `window.pywebview.api`（Promise 风格，桌面 `gui/ui.html` 的一致入口）与 `window.HuobanWeb`（文件令牌、状态/诊断、能力表）。所有方法**成功与失败都 resolve 成对象**，不向调用方抛异常、不 print。
2. **Worker**：`web/worker.js` 是 module worker（`type:'module'`）。创建地址可配置：
   - `_workerUrl`（默认 `/web/worker.js`，可在 `window.HUOBAN_WEB_CONFIG.workerUrl` 覆盖）
   - query 参数 `pyodideBase`（默认 `/pyodide/`）与 `manifestUrl`（默认 `/web/manifest.json`）；由 `window.HUOBAN_WEB_CONFIG` 合并覆盖。
   - worker 以动态 import 加载 `pyodideBase + 'pyodide.mjs'`，并 `loadPyodide({indexURL: pyodideBase})`；版本钉死 **Pyodide 314.0.8**（由部署物保证）。
3. **Worker RPC 信封**（boot ↔ worker，内部）：
   - 请求：`{v:1, id:<int>, method:<string>, params:<object>}`
   - 成功响应：`{v:1, id, ok:true, result:<object>}`（对象里可含二进制字段，通过 postMessage transfer list 转移，见各方法）
   - 失败响应：`{v:1, id, ok:false, error:{code, message, detail, error_title?, can_continue?}}`
   - 事件：`{v:1, event:'ready', info}`、`{v:1, event:'progress', id?, stage, ...}`、`{v:1, event:'fatal', error}`。进度事件只做提示，不承载业务结果。
   - 单 worker 内一次只执行一个长任务；boot 同刻只允许一个运行中的作业（import_file / apply_adjust / force_import / build），第二条启动请求返回错误对象。**所有主线程 RPC 请求（含短请求 review* / validate_adjust / preview_cover / pick_cover / discard_session 等）在 worker 内走同一串行队列**：同一时间只处理一个主线程 RPC，前一个完成后再处理下一个（worker 空闲时立即开始）。worker 主动发给主线程的内部桥调用 `event:'internal'` 的回包（`internal_result:true`）**不进入该队列**，收到后直接 resolve/reject 对应的 `internalPending`，避免任务等待 Canvas/量测回包时自死锁。
   - 超时：boot `rpc` 默认超时 120000 ms（可用 `HUOBAN_WEB_CONFIG.rpcTimeoutMs` 改默认值、`HUOBAN_WEB_CONFIG.rpcTimeouts[method]` 按方法覆盖，或 `rpc(method, params, transfer, timeoutMs)` 单次指定），超时删除 pending 项、`clearTimeout` 并 reject `{code:'rpc_timeout', message, detail}`；所有 RPC 落定（resolve/reject/terminate/rejectAllPending）都会 `clearTimeout` 清理定时器。worker 内部桥 `internalCall` 默认超时 60000 ms，超时 reject `{code:'internal_timeout'}` 并清出 `internalPending`（收到 `internal_result` 回包时 `clearTimeout`）。旧 worker 实例（`w !== state.worker`）的 `onmessage` / `onerror` / `onmessageerror` 事件一律忽略，不影响当前 worker 的在飞请求与状态。

## 错误契约

- 错误对象：`{code, message, detail}`，可选 `error_title`（给界面标题，如「这个文件不能处理」）与 `can_continue`（true 表示错误页可亮「仍然继续」，由 `force_import` 重跑）。`message` 是短中文/诊断短句，`detail` 放 traceback 或底层原文。不向用户抛 JS 异常，不把原始堆栈当主文案。
- 错误码：`bad_request`（参数缺失/形状不对；也用于网页导入后缀不允许、0 字节空文件、超过 `MAX_INPUT_BYTES` 的输入校验拒收，带 `error_title='这个文件不能处理'`）、`bad_adjust`（人工调整形状/内容不合法）、`unknown_method`、`unknown_file`（令牌不存在/失效）、`import_failed`、`epub_read_failed`、`clean_failed`、`build_failed`、`review_failed`、`no_session`（会话不存在/已结束）、`sha_mismatch`（expectedSha256 不符）、`one_line_book`（整本糊行默认拒收，带 `error_title='这个文件不能处理'`、`can_continue=true`）、`unsupported`（本阶段不支持的选项，如 format 非法）、`engine_not_ready`、`worker_error`、`worker_terminated`（取消或重建导致）、`rpc_timeout`（boot RPC 超时未回包）、`cancelled`、`internal`；内部桥超时另有 `internal_timeout`（仅 worker 内部 `internalCall` 使用）。
- Python 侧业务失败返回 `{"ok": false, "error": {...}}`，worker 映射到 RPC 的 `error`（保留可选 `error_title` / `can_continue`）；worker 内部异常映射为 `engine_error` / `engine_not_ready`。
- 退出/取消不是错误：主线程作业被 cancel 后 `job_poll` 返回 `state:'cancelled'`、`cancelled:true`、`error:'已取消'`。

## Worker RPC 方法

### info

- 请求：`{method:'info', params:{}}`
- 结果（示例值来自实测）：
 ```
{
  "apiVersion": 1, "phase": "1b",
  "huobanVersion": "0.5.2", "pythonVersion": "3.14.2", "pyodideVersion": "314.0.8",
  "modulesCount": 19,
  "guiModules": ["__init__.py", "prefs.py", "review.py", "cover.py", "jobs.py", "workspace.py", "workdir.py", "api.py"],
  "guiLoaded": ["gui", "gui.prefs", "gui.review", "gui.cover", "gui.api"], "guiErrors": {},
  "optionalPackages": {"PIL": {"ok": true, "version": "12.2.0"}, "fontTools": {"ok": true, "version": "4.62.1"}},
  "packageLoad": {"requested": ["pillow", "fonttools"], "loaded": ["pillow", "fonttools"], "errors": {}},
  "loadMs": 4800.0, "bootMs": 12.3
}
```
- 由主线程桥 `api.info()` 合并网页能力后的形状见下。`guiErrors` 若含 `gui.api` 表示复核/摘要依赖导入失败（自检会红）。

### import_file

- 请求参数：`{bytes:<ArrayBuffer>, name:<string>, source:<string, 可缺省>, expectedSha256:<string, 可缺省>, sessionId:<string, 可缺省>}`；`bytes` 经 transfer list 转移。`sessionId` 由 boot 分配（`s<seq>`）以便导入失败后仍能用 `force_import` 找回会话；缺省时 Python 自己分配。
- 输入校验（在写会话目录/读全文前执行，与桌面 `gui/jobs.py` 同口径、常量取自 `gui.api`）：后缀（小写后）必须在 `gui.api.INPUT_SUFFIXES`（`.txt`/`.text`/`.epub`）内，否则拒绝（命中 `DOC_SUFFIXES` 用「活板无能为力…先另存为 TXT」文案，其余用「只接受 TXT 或 EPUB 文件，这个是 <ext>」）；文件大小超过 `gui.api.MAX_INPUT_BYTES`（50 MB）拒绝（「文件 X.X MB，超过 50 MB 上限」）；0 字节空文件拒绝（「这个文件是空的（0 字节），里面没有正文」）。三者均返回错误 `bad_request`、`error_title='这个文件不能处理'`，不创建会话或目录。
- 语义：worker 把字节写入 `/work/incoming/<reqId>.bin`（RPC 结束即 unlink），Python 校验通过后存到 `/work/<sessionId>/input/<安全文件名>`（原始字节只读副本），按扩展名分支：
  - **TXT**（非 `.epub`）：`clean.clean_bytes(raw, source=source, adjust=None)` → `model.to_dict(book)` → 摘要；若命中 `DesktopApi._is_one_line_book(book, report)` 则默认拒收（返回 `one_line_book`，会话保留供 `force_import`）；成功会更新会话结果并返回 payload。
  - **EPUB**（后缀 `.epub`，不区分大小写）：写图片到 `/work/<sessionId>/images`，调 `huoban.epubread.read_epub_with_report(raw_path, image_dir=images_dir)`（与桌面 `gui.jobs.Api._run_import_epub` 同入口）；`book.title` 为空时取文件名主干；`book.source` 设为逻辑 source；`EpubReadError` 返回 `epub_read_failed`（`error_title='这个文件不能处理'`）。
- `source` 缺省规则（boot 负责填）：`options.source` → 文件令牌自带 source → `'/books/' + name`。`source` 影响 TXT 的 EPUB identifier 与 `book.source`；自检固定传 `'/books/<fixture>'`。产品接入后由令牌携带 `/user/<name>`。
- **TXT 结果**：
 ```
{
  "sessionId": "s1", "kind": "txt",
  "file": {"name": "高尔基-童年.txt", "source": "/books/高尔基-童年.txt", "bytes": 283708, "sha256": "0c38d794..."},
  "fileInfo": {...同 file，1B 新增，保留 1A file 对象兼容...},
  "sourcePath": "/books/高尔基-童年.txt", "name": "高尔基-童年.txt",
  "summary": { "title": "...", "author": "", "encoding": "gb18030", "chapters": 12, "paragraphs": 4039, "chars": 75419, "stats": {...}, "chapterTitles": ["第01章", "...12 个"], "warnings": 1, "warningTexts": [...], "warningItems": [{"code":"duplicate_chapters","level":"order","count":5}], "treeChapters": 12, "treeVersion": "2" },
  "timings": {"clean_ms": 1532.3, "tree_ms": 1.7, "total_ms": 1534.0, "worker_ms": 1707.2},
  "meta": {"title": "高尔基-童年", "author": "", "language": "zh-CN", "chapters": 12, "paragraphs": 4039, "has_source_cover": false, "has_source_back": false},
  "glyphs": "48 个取自正文的真实汉字",
  // 以下与桌面 gui.api._summary(report, outdir, report_dir) 同字段（file 因 1A 兼容让位为对象）：
  "encoding": {...}, "outdir": "/work/s1/out", "report_path": "/work/s1/report.json",
  "size_bytes": 283708, "lines": {...}, "stats": {...}, "chapters": {...}, "dropped": {...}, "fixed": {...}, "merged": {...}, "verse": {...}, "adjust": {...}, "warnings": [ "...清洗报告 warnings 字符串列表..." ], "alerts": [{"level":"order","text":"..."}], "content_state": "text", "oneline": {...}
}
```
  - 兼容说明：1A 的 `file` 对象保持不变；桌面 `_summary.file` 字符串放在 `sourcePath`；`name`、`meta`、`glyphs`、`alerts`、`stats`、`chapters`、`dropped/fixed/merged/verse/adjust/warnings/content_state/oneline`、`size_bytes`、`lines`、`encoding`、`outdir`、`report_path` 与桌面同字段（`outdir` / `report_path` 是虚拟 FS 路径，非用户盘路径）。
  - `summary.paragraphs` 为章节树口径（`model.stats`，小书 4039）；EPUB 渲染口径段数在 build 的 `product.paragraphs`（4040）与 `rendered_paragraphs`。`summary.warnings` 为清洗报告 warning 条数；顶层 `warnings` 为字符串列表（与桌面 `_summary` 一致）；`alerts` 为合并后的告警行。
- **EPUB 结果**（与桌面 `gui.api._import_summary` + `gui.jobs._run_import_epub` 的 meta/glyphs 附加字段同口径）：
 ```
{
  "sessionId": "s2", "kind": "epub",
  "file": "/books/gorky_childhood.epub", "name": "gorky_childhood.epub",
  "outdir": "/work/s2/out", "report_path": "/work/s2/report.json",
  "encoding": {"chosen": "utf-8", "confidence": 0.0}, "size_bytes": 146745,
  "lines": {"total": 0, "nonblank": 0},
  "stats": {"chapters": 12, "paragraphs": 4040, "chars": 75419},
  "dropped": {}, "fixed": {}, "merged": {}, "verse": {}, "adjust": {},
  "warnings": ["这本 EPUB 没找到封面图：重排后不会有封面"],
  "content_state": "text", "oneline": {"suspected": false, "long_line_count": 0, "lines_with_multiple_chapters": 0},
  "import": {"epub_version": "3.0", "nav_entries": 12, "chapters": 12, "volumes": 0, "merged_groups": 0, "merged_pieces": 12, "front_matter_entries": 0, "toc_dropped": 0, "continuation_docs": 0, "empty_chapters": 0, "images_kept": 0, "images_decorative": 0, "images_orphan": 0, "cover": false, "fonts": 0},
  "meta": {"title": "gorky_childhood", "author": "", "language": "zh-CN", "chapters": 12, "paragraphs": 4040, "has_source_cover": false, "has_source_back": false, "source_fonts": 0},
  "glyphs": "...",
  "fileInfo": {"name": "gorky_childhood.epub", "source": "/books/gorky_childhood.epub", "bytes": 146745, "sha256": "..."},
  "summary": { "...与 TXT summary 同形：chapters 12 / paragraphs 4040 / chapterTitles / warnings 1 / warningItems []..." },
  "timings": {"clean_ms": 0.0, "import_ms": 123.4, "tree_ms": 0.0, "total_ms": 123.4, "worker_ms": 160.0}
}
```
  - 与桌面 `_import_summary` 的字段完全同名同形（`kind/file/name/outdir/report_path/encoding/size_bytes/lines/stats/dropped/fixed/merged/verse/adjust/warnings/content_state/oneline/import` + `meta/glyphs/size_bytes`）；`file` 是逻辑 source（桌面是真实本地路径）；`outdir` / `report_path` 为虚拟 FS 路径。`meta` 的 `has_source_cover/has_source_back/source_fonts` 依导入报告与落盘图片判定。

### build

- 请求参数：`{sessionId:<string>, modified:<string, ISO Z>, fonts:<boolean, 阶段 1B 必须 false>, format:<string, 阶段 1B 只接受 'epub'>}`
- 语义：取会话当前的 `session.result.book`（apply_adjust 后为新的 book），调 **stock 引擎** `epub.build_epub(book, modified=modified, fonts=False)`（TXT 无封面；EPUB 会话有 `images_dir` 时传 `image_dir`）；写 `/work/<sessionId>/out/<stem>.epub`；worker 读回字节 transfer 回主线程。
- 结果（`result.product.data` 为 transferable `ArrayBuffer`；worker 移除内部 `out_path`）：
 ```
{
  "sessionId": "s1", "format": "epub", "modified": "2026-12-19T00:00:00Z", "fonts": false,
  "product": {"kind":"epub","label":"EPUB3","filename":"高尔基-童年.epub","mime":"application/epub+zip","bytes":147190,"sha256":"680d4883...","chapters":12,"paragraphs":4040,"warnings":[],"warnings_count":0,"data":<ArrayBuffer>},
  "timings": {"epub_ms": 120.3, "total_ms": 120.3, "worker_ms": 163.7},
  // 1B 追加：桌面 gui.api._epub_summary 的 ⑤ payload 字段（与 ui.html renderDone 消费对齐；路径为虚拟 FS）
  "epub": "/work/s1/out/高尔基-童年.epub", "name": "高尔基-童年.epub", "stem": "高尔基-童年",
  "size_bytes": 147190, "entries": 36, "chapters": 12, "paragraphs": 4039,
  "title": "高尔基-童年", "author": "", "fonts": 0, "warnings": [], "problems": [],
  "alerts": [], "cover": "", "outdir": "/work/s1/out", "report_path": "/work/s1/report.json",
  "rendered_paragraphs": 4040, "azw3": null
}
```
  - 保留 1A 顶层 `product` 字典与 `fonts:false`（桌面 `_epub_summary.fonts` 为字体内文件数 0，放 `summary.fonts` 不覆盖时说明见下：实现按桌面字段覆盖后 `fonts` 为 0；1A 协议 `fonts:false` 是同一假值语义，严格布尔比较的旧自检需读 `product` 不变即可）。**实际实现**：`_epub_summary` 字段合并进结果后，`fonts` 为整数 0（桌面同名字段）；1A 自检只校验 `product` 的字节/sha，不校验该布尔。
  - `chapters/paragraphs` 顶层是桌面 ⑤ 口径（`model.stats`，小书 paragraphs 4039）；`rendered_paragraphs` 是 XHTML 元素口径（4040）；`product.chapters/paragraphs` 沿用 1A 的 `EpubResult`（12 / 4040）。
  - `fonts=true`、`format≠'epub'` 返回 `unsupported`；无封面/无 AZW3/无覆盖确认。`product.data` 可用 SubtleCrypto 复算 sha256 校验。

### review / review_more / review_detail

- 请求：`{method:'review', params:{sessionId}}`；`{method:'review_more', params:{sessionId, key, offset, count}}`（count 缺省 40，最大 500）；`{method:'review_detail', params:{sessionId, key, index}}`。
- 语义：直接调用 `gui.review` 纯函数（`_review_payload` / `review_more_page` / `review_detail_page`），Python 侧用一个只实现 `_session_of` 的 shim 提供会话；**不重写判定**。TXT 会话用 `CleanResult`；EPUB 会话没有可复核的删除/合并，返回 `{error:"导入的 EPUB 没有可复核的删除/合并"}`。
- 偏好：boot 启动时在虚拟 FS 写 `/work/_web_prefs.json` 并把 `HUOBAN_PREFS_PATH` 指向它（`{"version":1,"format":"epub","theme":"system","fonts":false}`）；因此网页默认不显示「缺字」组。桌面参考比对时需将桌面 `HUOBAN_PREFS_PATH` 设为同内容（fonts=false），两边的 4 组即逐字段一致。
- **review 结果**（与桌面 `_review_payload(session)` 完全同形）：
 ```
{
  "name": "高尔基-童年",
  "page": 40,
  "groups": [
    {"key":"del","name":"删除","unit":"行","act":true,"hint":"默认全删，想留的勾「别删」","num":16,"note":"","rows":[{"ln":1,"tx":"…","tag":"广告","kept":false}, ...],"keys":[1,2,4,...],"more":false},
    {"key":"merge","name":"合并","unit":"处","act":true,"hint":"默认全并，想断开的勾「别并」","num":0,"note":"","rows":[],"keys":[],"more":false},
    {"key":"chap","name":"切章","unit":"处","act":false,"hint":"只能看，改不了","num":0,"note":"","rows":[],"keys":[],"more":false},
    {"key":"tree","name":"章节树","unit":"处","act":false,"hint":"只能看，改不了","num":0,"note":"","rows":[],"keys":[],"more":false}
  ]
}
```
  - 行字段：del `{ln, tx, tag, kept}`；merge `{ln, ln2, cut, tx, tag, brk}`（断开过的合成行 tag「已断开」）；chap `{ln:"", code, tx, tag}`；tree `{ln, idx, code, tx, tag}`。`rows` 只给前 40 行，`keys` 给可勾选类的全量行号（del 的 ln / merge 的 cut），`num` 是全量条数，`more` 表示还有下一页。
  - 缺字组（`key:"font"`）只在桌面偏好 `fonts=true` 时出现；网页默认 `fonts=false` 不出现。
- **review_more 结果**：`{rows:[...], total:<int>, more:<bool>}`；找不到类目返回 `{rows:[], total:0, more:false}`；会话不存在返回 `{error:"..."}`。
- **review_detail 结果**：两种对照形态（与桌面 `_detail` 同形）：
  - 可左右对照：`{lcap:"原文", rcap:"删除后"|"合并后"|"章节树"|"怎么了", ro:<bool>, left:[{t, ln?, cls?}], right?:[{t}], prose?:string}`；
  - 删除：`left` 中目标行带 `cls:"gone"`；合并：`left` 为 `pieces` 带行号、`right` 为合并结果；章节/切章/树：多为 `ro:true` 与 `prose`。
  - 错误形态：`{error:"这一条已经不在了"}`、`{error:"没有这一类"}`、`{error:"会话不存在"}` 等。
- 返回形状不外包作业：`window.pywebview.api.review(job_id)` 直接 resolve 上述对象；若 worker RPC 失败（引擎/会话丢失），boot resolve `{error, error_detail}`。

### validate_adjust / apply_adjust / force_import

- **validate_adjust**（boot 内部用于 apply_adjust 的同步预检，对应桌面 `Api.apply_adjust` 的校验）：请求 `{sessionId, adjust}` → `{valid:true}` 或 `{valid:false, error:"…"}`。校验：会话存在、非 EPUB、已有清洗结果、`adjust` 为对象或 null、`huoban.clean._parse_adjust(adjust, len(result.text.splitlines()))` 不抛 ValueError；不修改会话。
- **apply_adjust**：请求 `{sessionId, adjust}`（`adjust` 是**完整替换**的新调整，非增量；`{}`/null 表示撤销全部）。语义：设置 `session.adjust = adjust or None`，重新 `clean.clean_bytes(raw, source=logical_source, adjust=session.adjust)`；成功后 `session.result = 新 CleanResult`（复核缓存按 `id(result)` 自动失效）；返回与 import_file 同形的 TXT payload（含新 `stats/chapters/adjust/alerts/summary/meta/glyphs` 与 `timings`）。错误：`bad_adjust`（形状/内容非法；message 含「人工调整有问题：」）、`no_session`、`clean_failed`、`one_line_book`。
- **force_import**：请求 `{sessionId}`。把 `session.extra['force_one_line']=True` 后按当前 `session.adjust` 重跑 TXT 清洗；成功后返回同形 TXT payload；仅 TXT 会话可用。用于错误页「仍然继续」。
- 主线程桥对应：
  - `api.apply_adjust(job_id, adjust)`：先校验非运行中作业/会话存在/参数对象，再经 worker `validate_adjust`；非法时 resolve `{job_id:'', error:...}`（不建作业）；合法时建 `adjust` 作业并立即 resolve `{job_id}`；`job_poll` 完成时 payload 为新状态（TXT 完整 payload），`job.sessionId` 绑定同一会话，后续 `build(job_id)/review(job_id)` 都可用新 job_id。
  - `api.force_import(job_id)`：从 `job.sessionId`（含导入失败的原 `job_id`）建 `force` 作业并立即 resolve `{job_id}`；失败/缺失返回 `{job_id:'', error}`；完成后新 job_id 成为会话句柄。
  - 两者完成后，桌面语义的「新 job 成功才更新 `currentJob`」由 ui.html 自己处理；旧 job id 仍映射同一 `sessionId`（桌面 aliases 类似），在 worker 未重建期间也可访问当前会话状态。

## 主线程兼容桥 `window.pywebview.api`（ui.html 将使用的 Promise 接口）

所有方法返回 Promise，**resolve 为结果对象**（失败时含 `error` 字段，不 reject）。分页/字段沿用桌面同名 JsApi 的消费习惯；未实现的方法不提供空壳（能力表标 false）。

| 方法 | 参数 | resolve 形状 |
|---|---|---|
| `info()` / `app_info()` | 无 | 成功：`{apiVersion:1, phase:'1b', web:true, huobanVersion, pyodideVersion, pythonVersion, modulesCount, guiModules, guiLoaded, guiErrors, optionalPackages, packageLoad, loadMs, workerEpoch, workerRestarts, modifiedDefault, capabilities}`；失败：`{error, error_title?, error_detail?, error_code?}` |
| `import_file(input, options?)` | `input` = 文件令牌字符串，或 `Blob/File/ArrayBuffer/TypedArray`，或 `{bytes\|buffer, name?, source?}`；`options` = `{name?, source?, expectedSha256?}`；名字后缀 `.epub` 走 EPUB 导入，其余走 TXT | 成功立即：`{job_id}`（job.sessionId 已绑定）；参数/令牌无效立即：`{error, error_code}`；完成结果走 `job_poll` |
| `job_poll(job_id)` | 作业 id | 运行中：`{state:'running', job_id, done:false}`；完成：`{state:'done', job_id, done:true, payload}`；失败：`{state:'error'\|'cancelled', job_id, done:false, error, error_title, error_detail, error_code, can_continue, cancelled}`；未知 id：`{error, error_title:'任务不存在', error_detail:'', can_continue:false, unknown_job:true}` |
| `build(job_id, options?)` | 第一参 = 已完成（done）且绑定会话的作业 job_id（import / adjust / force 均可）；`options` = `{modified?, format?, azw3?, fonts?}`，`modified` 优先级：`options.modified` → 导入文件令牌的 `File.lastModified` 换算 ISO（`YYYY-MM-DDTHH:MM:SSZ`，不带毫秒，对齐桌面 `gui.api._modified_from`；adjust/force 作业继承来源 job）→ 回退 `'2026-12-19T00:00:00Z'` | 成功立即：`{job_id}`；不可打包/参数不支持：`{error, error_title, error_detail?, error_code?, can_continue:false}`；结果走 `job_poll` |
| `cancel(job_id)` | 运行中作业 id | 成功：`{ok:true, cancelled:true, job_id, worker_terminated:true}`；无此任务/已结束：`{ok:false, error}` |
| `review(job_id)` | 绑定会话的 job_id（任意状态，只要 worker 里还有该会话结果） | `review 结果` 或 `{error}` |
| `review_more(job_id, key, offset, count)` | 同上；`count` 缺省 40 | `{rows,total,more}` 或 `{error}` |
| `review_detail(job_id, key, index)` | 同上；`key` 为 `del/merge/chap/tree/font` | `detail 对象` 或 `{error}` |
| `apply_adjust(job_id, adjust)` | 绑定会话的 job_id；`adjust` = 完整新调整（`protect_lines` / `protect_ranges` / `merge_breaks`，可空 = 全撤销） | 合法：`{job_id}`（新 adjust 作业）；非法/忙碌/会话丢失：`{job_id:'', error}`；`job_poll` 完成时 payload 为新 TXT payload |
| `force_import(job_id)` | 失败/待继续的 TXT 导入 job_id（或同会话已完成 job_id） | 成功：`{job_id}`（force 作业）；缺失/忙碌：`{job_id:'', error}`；完成后 payload 为新 TXT payload |

- **import_file 完成 payload** = worker import_file 结果；**build 完成 payload** = worker build 结果（含 `product.data`）；**apply_adjust / force_import 完成 payload** = 重跑后的 TXT payload（同 import_file TXT）。
- `job_poll` 结果与桌面 `poll()` 判断兼容：`res.error` 优先，其次 `res.done`，否则继续轮询。错误对象的 `error_title` / `can_continue` 原样透传（`one_line_book` 可继续）。
- `window.HuobanWeb` 额外暴露（非 ui.html 契约）：`registerFile(data, opts?)`（返回令牌 `web:<seq>/<文件名>`——文件名已按 `normalizeName` 清洗，阶段 2A 起带在令牌里供 `ui.html` 的 `bookNameOf(path)` 直接显示书名；data = Blob/File/ArrayBuffer/TypedArray；`opts` 可为文件名字符串或 `{name, source, lastModified}`；令牌可重复使用，传输前 boot 会复制；`lastModified` 取 `opts.lastModified` 否则 `data.lastModified`，存为会话默认 `modified`；注册新令牌时若未被会话/运行中 job 引用的空闲令牌超过 8 个则淘汰最旧空闲项，避免连续选新文件时 `state.files` 无界增长）、`getStatus()`（调试/自检：`workerEpoch、workerRestarts、hasWorker、activeJobId、readyInfo、lastProgress、pendingCount、fileCount、jobs` 概要）、`capabilities`、`config`。
- **作业生命周期与取消**：
  - 每个作业状态在主线程 boot（作业表）；长计算在 worker 内同步执行期间，`job_poll` 由主线程立即回答。boot 为每次导入分配 `sessionId`（`s<seq>`）随请求传给 worker；adjust / force / build 作业共享同一 `sessionId`。导入失败（如 `one_line_book`）也保留 `job.sessionId`。
  - `cancel(job_id)`：立即把该作业标为 `cancelled`（错误文案「已取消」），清空 `activeJobId`，调用 `worker.terminate()` 并丢弃未完成 RPC；下一次任何需要 worker 的调用（如 `info()`）**惰性重建**新 worker（`workerEpoch+1`、`workerRestarts+1`），引擎重新加载后正常服务。旧作业 id 不会复活；旧会话在 worker 重建后失效（`review/apply/build` 返回会话不存在/无法打包错误）。
  - 作业完成/失败后自动清空 `activeJobId`；同一时刻只允许一个运行中作业。`import_file` 成功后其 job_id 可继续作为会话句柄；`apply_adjust` / `force_import` 成功产生的新 job_id 同样可作 `build` / `review` 的句柄（同一会话）。
- **能力开关（1B 事实）**：`capabilities = {web:true, phase:'1b', methods:{info, app_info, import_file, job_poll, build, build_epub, cancel, review, review_more, review_detail, apply_adjust, force_import}, features:{importTxt:true, importEpub:true, review:true, applyAdjust:true, forceImport:true, cover:false, coverPreview:false, azw3:false, fonts:false, prefsLocalStorage:false, download:false, outputDirectory:false, openInExplorer:false, openFile:false, reveal:false, pickDirectory:false, deleteSource:false, singleFile:false, contextMenu:false}, cuts:['output_directory','overwrite_dialog','open_in_explorer','delete_source','single_file','custom_context_menu']}`。
- **事件**：boot 在 DOM 就绪后派发 `window.dispatchEvent(new Event('pywebviewready'))`；worker 的进度事件转发为 `window.dispatchEvent(new CustomEvent('huoban:progress', {detail: msg}))`。
- **后台失败语义**：worker 内部异常、Python 异常、初始化失败都转成上面的错误对象，不产生未捕获 rejection；主线程 `window` 的 error / unhandledrejection 必须保持 0。

## 内核装载与虚拟 FS（阶段 1B）

- 启动顺序：`loadPyodide(314.0.8)` → 取 `manifestUrl`（JSON：`modules` 19 个 huoban 模块、`guiModules` = `__init__.py, prefs.py, review.py, cover.py, jobs.py, workspace.py, workdir.py, api.py`、`rootModules` = `platform_layer.py`、`huobanBase/guiBase/rootBase/webPyBase`、`optionalPackages`）→ 取并写 `/huoban/*.py`、`/gui/*.py`、`/platform_layer.py`、`/web/py/web_boot.py`、`/web/py/web_api.py` → `py.loadPackage(['pillow','fonttools'])` → `web_boot.bootstrap()`（插入 `sys.path`；写 `/work/_web_prefs.json` 并设 `HUOBAN_PREFS_PATH`；import huoban、gui.prefs、gui.review、gui.cover、gui.api，记录版本/可选包/导入错误）→ 发 `ready` 事件。
- 引擎装载只由 worker 做；主线程不执行任何 Python 业务逻辑，也不 import huoban。
- 虚拟 FS 布局：`/huoban`、`/gui`、`/platform_layer.py`、`/web/py`、`/work/_web_prefs.json`、`/work/incoming`、`/work/<session>/input`（原始字节只读副本，TXT `_source_lines` 与重跑从这里读）、`/work/<session>/images`（EPUB 导入落图）、`/work/<session>/out`（产物）。不写 OPFS、不落用户磁盘、不读用户输入文件路径。

## 1A → 1B 变更（向后兼容）

- 保留：`info/app_info/import_file/job_poll/build/build_epub/cancel` 名称与布尔字段语义；TXT `import_file` 的 `sessionId/file/summary/timings` 结构保持（`file` 仍是对象，`summary.paragraphs` 仍是树口径，`summary.warnings` 仍是数量）。
- 新增（TXT import payload）：`kind`、`fileInfo`、`sourcePath`、`name`、`meta`、`glyphs`，以及桌面 `_summary` 的 `encoding/outdir/report_path/size_bytes/lines/stats/chapters/dropped/fixed/merged/verse/adjust/warnings(list)/alerts/content_state/oneline`。
- 新增（build payload）：桌面 `_epub_summary` 字段（`epub/name/stem/size_bytes/entries/chapters/paragraphs/title/author/fonts(整数 0)/warnings/problems/alerts/cover/outdir/report_path/rendered_paragraphs/azw3`）。1A 的顶层 `fonts:false` 在合并桌面字段后变为整数 `0`（均表示无内嵌字体）；`product` 字典与 `product.data/bytes/sha256/chapters/paragraphs` 不变。
- 新增方法：`review/review_more/review_detail/validate_adjust/apply_adjust/force_import`（worker RPC 与主线程桥；`validate_adjust` 仅内部）。
- `import_file` 支持 `.epub` 名称（走 EPUB 导入）；TXT 路径不变。
- 错误对象可选 `error_title` / `can_continue`；`one_line_book` 可经 `force_import` 继续。
- `job_poll` 错误结果增加 `cancelled` 之外的 `can_continue` 原样布尔与 `error_title` 后端值。

## 阶段 1C 增量契约（封面链路 + AZW3）

### 装载：封面素材与字体

- manifest 新增字段（自检 serve 动态提供；产品构建时由静态 manifest 提供）：
  - `guiAssetsBase`（默认 `/gui/assets/`）与 `guiAssets`：封面素材相对路径清单（实测 19 个文件：`textures/*.png` 9 张、`backgrounds/*.png` 9 张、`seal_plate_615x576.png` 1 张，合计约 1.2 MB 量级）。
  - `fontBase`（默认 `/fonts/`）与 `coverFonts`：封面文字使用的字体文件名（1C 为 `["NotoSerifCJKsc-Regular.otf"]`，24,543,080 B）。
- worker 在 `web_boot.bootstrap()` **之前**把 guiAssets 二进制写入 `/gui/assets/<rel>`（`gui.cover` 的 `_TEXTURES/_BACKGROUNDS` 在 import 时 glob，必须先到位）；`coverFonts` 在首次需要自动封面（`preview_cover` 非 source 或 `build coverMode='auto'`）时**懒加载**写入 `/fonts/<name>`（浏览器 HTTP 缓存生效；一次 worker 生命周期内只 fetch 一次）。封面不涉及内嵌字体功能，`build fonts` 仍必须 false。
- `info` 结果新增：`guiAssetsCount:19`、`coverFonts:["NotoSerifCJKsc-Regular.otf"]`、`fontBase`；`phase:'1c'`。`gui.cover._font_dirs()` 在 Pyodide 里只解析到 `/fonts`，因此自动封面的 serif/sans 都取自 repo 字体（sans 回退 serif）；与桌面原生对照时桌面参考须同样把字体池限定为 repo `fonts/`，并注意桌面 Pillow 11.1 与 Pyodide Pillow 12.2 的栅格化差异。

### Worker RPC：pick_cover

- 请求：`{method:'pick_cover', params:{sessionId, bytes:<ArrayBuffer>, name:<string>}}`；`bytes` 经 transfer list 转移。
- 语义：worker 写 `/work/incoming/<id>_cover.bin`（RPC 返回后 unlink），Python 调 `gui.api._normalize_cover_image(src, /work/<sessionId>/cover_custom.jpg, protect=(raw_path,))`（与桌面同一归一化链：EXIF 摆正 / 透明铺白底 / 等比缩到 1650×2200 内 / JPEG quality=88 optimize=True）。归一化成功后把**原始上传图片字节复制到会话工作目录** `/work/<sessionId>/cover_input<ext>`（`ext` 取安全图片扩展名，非法则 `.img`），并把该会话内路径记入 `session.extra['cover_source']`、归一化路径记入 `session.extra['cover_custom_path']`；因此上传临时文件被 worker 删除后，`cover_source` 仍指向真实存在、字节一致的源图，供 `coverMode='image'` 回退重归一化使用，并随 `discard_session` 删除会话目录一起清理。
- 结果：`{data_url:<归一化 JPEG 的 data:image/jpeg;base64,...>, name:<安全文件名>}`；失败错误 `cover_failed`，`message` 形如「这张图读不了：UnidentifiedImageError: ...」，`error_title='这张图用不了'`。

### Worker RPC：preview_cover

- 请求：`{method:'preview_cover', params:{sessionId, opts}}`；`opts` 与桌面 `Jobs.Api.preview_cover` 一致：
  - 自动档：`{title?, author?, look?, step?, current?, seen?}`（`look` 为 `all_looks` 队列项，可含 `kind:'tpl'|'bg'`；`step:true` 时用 `current`+`seen` 往后找没给过的；否则 `look` 或 `first_look(title)`）。
  - 原书封面：`{source:true}`。
- 结果（直接作为 RPC result，与桌面同形）：
  - 自动档成功：`{data_url:"data:image/png;base64,..."(600×800 PNG), look:<队列项>, look_key:<look_key>, look_name:<label>, index:0, total:0, template?, theme?, background?}`。
  - 原书封面成功：`{data_url:"data:image/png;base64,..."(最长边 600×800 PNG), look:null, look_key:"", look_name:"原书封面", source:true}`；没有原书封面返回 `{error:"这本书没有自带封面"}`。
  - 其它错误以 `{error}` 返回（不抛）：`"清洗还没完成，稍等一下"`、`"本机 Pillow 不可用，画不了程序化封面"`、`"封面没画出来：<异常名>: <原文>"`、`"原书封面读不出来：<异常名>: <原文>"`。
- 主线程兼容桥：`api.preview_cover(job_id, opts)` → 上述对象（worker/会话丢失时 resolve `{error, error_detail}`）。

### 主线程桥：pick_cover（真实文件输入）与 discard

- `api.pick_cover(job_id, input?)`：省略 `input` 时在 DOM 里创建真实 `<input type=file accept="image/*" id="huoban-web-cover-input" data-huoban-web="pick-cover">`（`appendChild` 后 `click()`，监听 `change`/`cancel`），用户取消 resolve `{cancelled:true}`；读取图像字节后 POST 给 worker `pick_cover`；成功 resolve `{data_url, name}`；失败 resolve `{error, error_detail?}`。`input` 可选传文件令牌 / `Blob/File/ArrayBuffer/TypedArray` / `{bytes,name}`（拖放与自检自动化用，走同一 RPC/归一化路径）。
- `api.discard(job_id)`：取该作业的 `sessionId`，调 worker RPC `discard_session({sessionId})` → 结果 `{ok:true, sessionId, discarded:true|false}`；boot resolve 该对象，worker 丢失/失败时 `{ok:false, error}`。`discard_session` 清理内容：从 `_SESSIONS` 移除会话并清空 `session.extra`（含复核/原文行缓存）与 `session.result` 引用；同时安全删除 MEMFS `/work/<sessionId>` 整个目录（严格校验 `sid` 匹配 `^[A-Za-z0-9_-]{1,64}$` 且 `resolve` 后真实路径必须是 `/work` 直下的同名子目录且不等于 `/work` 本身，否则返回 `bad_request` 不动文件系统；目录或会话不存在时静默忽略，`discarded` 反映会话表原先是否存在）。worker `discard_session` 成功后 boot 同步释放本地缓存：删除该会话各 job 关联的 `state.files` 文件令牌（若无其他运行中 job 引用）并置空该会话已完成 build 作业 `payload` 里的产物 `data` 大字节引用（保留 job 元信息与 `job_poll` 的 `state:'done'` 结构，不返回 `unknown_job`）。会话被移除后旧 job_id 的 build/review 等会返回会话不存在；桌面 ② 页「取消」调用 `a.discard(jid)`（不等返回）。

### Worker RPC：build（1C 扩展）

- 请求参数：
  `{sessionId, modified, fonts:false, format?:'epub'|'epub+azw3'|'azw3', azw3?:boolean, title?, author?, language?, coverMode?:'auto'|'image'|'source', coverLook?:<队列项>, cover_mode?, cover_look?}`。
- 格式解析（与桌面 `gui.prefs.outputs_for` 同口径，阶段 2A 起按「偏好档 + ④ 页 AZW3 勾」）：
  - `format` 合法时视为**偏好页那一档**，`azw3` 视为**④ 页那个勾**：Python 直接调 `gui.prefs.outputs_for(fmt, meta.get('azw3'))`（第二参数透传 `azw3` 键值，缺省/未传为 `None` 走偏好档默认；`format='azw3'` → `('azw3',)` 仅 AZW3，勾锁死；其它档 `azw3` 勾上或按偏好档默认勾 → `('epub','azw3')`；不勾 → `('epub',)`）。
  - 未给 `format`：`azw3:true` → `epub+azw3`；否则 `epub`（网页默认偏好 format=epub）。主线程桥 `api.build(job_id, options)` 按此归一化再下传；`api.build_epub` 是别名。阶段 2A 起 `ui.html` 的 `startBuild` 在网页端传 `{title,author,language,azw3,format:<偏好 format>,fonts:<偏好 fonts>,cover_mode?,cover_look?}`（不传 `outdir`）；桌面端仍传 `outdir`、fonts 由桌面后端读偏好。
- 元数据：`title = meta.title.strip()`；非空时写回 `book.title`；`author = meta.author（若键存在，可为空串）否则 book.author`；`language = meta.language or 'zh-CN'`；与桌面 `_meta_author` 一致；`book.encoding` 空时取会话报告编码。
- 封面准备（桌面 `_cover_for_build/_back_for_build` 口径）：
  - `coverMode='auto'`：`look = coverLook`（须为 `{kind:...}`）否则 `cover.first_look(title or book.title)`；`gui.cover.make_look(look, title, author)`（1200×1600，audit=True）→ 写 `/work/<sid>/cover.png`；`cover.make_back_cover(look)` → 写 `/work/<sid>/back.png`；任何一步失败按桌面吞掉（无封面/无封底，封底失败回落原书封底）；不生成任何封面时 `cover_path=None`。
  - `coverMode='image'`：用 `pick_cover` 归一化好的 `/work/<sid>/cover_custom.jpg`（缺失时退回会话里 cover_source 重新归一化；再缺则无封面）。
  - `coverMode='source'`：取 EPUB 导入的 `session.extra['source_cover']`（原书封面图 `/work/<sid>/images/...`），经同一 `_normalize_cover_image` 写到 `/work/<sid>/cover_source.jpg` 作为 `cover_path`；没有则无封面。
  - 无 `coverMode` / 其它：无封面；非 auto 时若 EPUB 导入带原书封底（`source_back_cover`），仍作为 `back_cover` 传回（与桌面 `_back_for_build` 一致）。
  - 封面/封底路径作为 `cover_path` / `back_cover` 传给 stock `huoban.epub.build_epub`；EPUB 导入的会话同时传 `image_dir`（`/work/<sid>/images`）。不修改 `epub.build_epub` 签名。
- EPUB 生成：`er = epub.build_epub(book, title=..., author=..., language=..., modified=stamp, fonts=False, cover_path=..., back_cover=..., image_dir?)`；写入 `/work/<sid>/out/<stem>.epub`（`stem = safe_name(title or book.title or 源文件名主干, fallback='未命名')`）。
- AZW3 生成（`want_azw3`）：
  - 中间 EPUB：`want_epub` 时不另写，直接用 outdir 的 EPUB；仅 AZW3 时写 `/work/<sid>/step.epub`（**不**放进 outdir、**不**作为产物返回）。
  - 调 `huoban.kf8.build(Path(epub_path), Path(/work/<sid>/out/<stem>.azw3), stamp=datetime.fromisoformat(stamp 的 +00:00))`；调用期间临时把 `kf8._iso_date` 钉成 `lambda: stamp.encode('ascii')`，`finally` 里还原（EXTH 106 与 PalmDB 时间都随 `modified`，与桌面原生参考在自检里同口径钉住后逐字节一致）。
  - AZW3 产物为 `/work/<sid>/out/<stem>.azw3`；失败：想同时出 EPUB 时 `azw3={error}` 并追加一条 alerts（EPUB 仍成功）；只出 AZW3 时返回错误 `azw3_failed`（`error_title='打包失败'`）。
- 结果（1C 多产物；`products` 内二进制 `data` 均为 transferable `ArrayBuffer`；worker 移除内部 `out_path` 并把所有 data buffer 放进 transfer list）：
 ```
{
  "sessionId": "s1", "format": "epub+azw3" | "epub" | "azw3",
  "modified": "2026-12-19T00:00:00Z", "fonts": false,
  "products": [
    {"kind":"epub","label":"EPUB3","filename":"高尔基-童年.epub","mime":"application/epub+zip","bytes":147868,"sha256":"...","chapters":12,"paragraphs":4040,"warnings":[],"warnings_count":0,"data":<ArrayBuffer>},
    {"kind":"azw3","label":"AZW3（KF8）","filename":"高尔基-童年.azw3","mime":"application/vnd.amazon.mobi8-ebook","bytes":353855,"sha256":"...","warnings":[],"warnings_count":0,"seconds":0.4,"data":<ArrayBuffer>}
  ],
  "product": <primary 产物对象（epub 存在时是 epub，否则 azw3；与 products 中同一对象、含 data）>,
  "azw3": {"path":"/work/s1/out/高尔基-童年.azw3","name":"高尔基-童年.azw3","size_bytes":353855,"seconds":0.4,"sha256":"...","record_count":N,"text_records":N} | {"error":"..."} | null,
  "primary_kind": <不在最终结果里，worker 用于选 product>,
  "timings": {"epub_ms": 123.4, "azw3_ms": 456.7, "total_ms": 600.1, "worker_ms": 700.0, "wall_ms": 710.0},
  "cover_mode": "auto" | "image" | "source" | null,
  "cover_artifacts": {"cover_png_bytes":..., "cover_png_sha256":"...", "cover_pixel_sha256":"...", "back_png_bytes":..., "back_png_sha256":"...", "back_pixel_sha256":"..."} | {"cover_jpeg_bytes":..., "cover_jpeg_sha256":"...", "cover_jpeg_pixel_sha256":"..."}, // auto 成功生成时为 PNG/封底哈希；image/source 成功取到封面时为归一化 JPEG 哈希
  // 1B 的 _epub_summary 字段照旧合并（epub/name/stem/size_bytes/entries/chapters/paragraphs/title/author/fonts/warnings/problems/alerts/cover/outdir/report_path/rendered_paragraphs/azw3）
}
```
  - `product` 保留为 1A/1B 兼容的单主产物字段（单一输出时即该产物；`epub+azw3` 时是 EPUB；`azw3` 单独输出时是 AZW3）；多产物调用方读 `products`，也可用 `azw3.sha256/size_bytes` 与 `products` 里的 azw3 对照。
  - `_epub_summary` 的 `epub/name/stem/size_bytes` 按桌面口径取「最终产物」（有 EPUB 时是 EPUB；仅 AZW3 时是 AZW3 路径）；`entries/chapters/paragraphs/rendered_paragraphs/cover/problems` 仍来自 EPUB 结果；`cover` 为嵌入封面经 `_cover_preview` 的缩略 data_url（没有封面为空串）。
  - `cover_artifacts` 是封面文件的字节 sha256 与解码后 RGBA 像素 sha256（Pillow 读取后计算），供跨端对照「逐字节 / 逐像素」用；不是界面消费字段。auto 为 `cover_png_*` / `back_png_*`；image 为 `cover_jpeg_*`（pick_cover 归一化后的 JPEG）；source 为 `cover_jpeg_*`（原书封面经同一 _normalize_cover_image 的输出）。
  - `fonts` 仍固定 false（内嵌字体尚未实现）。
- 错误：`unsupported`（format 非法 / fonts=true）、`no_session`、`bad_request`、`azw3_failed`、`build_failed`；`error_title` 默认「打包失败」。

### 能力开关（1C）

- `capabilities = {web:true, phase:'1c', methods:{info, app_info, import_file, job_poll, build, build_epub, cancel, review, review_more, review_detail, apply_adjust, force_import, pick_cover, preview_cover, discard}, features:{importTxt:true, importEpub:true, review:true, applyAdjust:true, forceImport:true, cover:true, coverPreview:true, azw3:true, fonts:false, prefsLocalStorage:false, download:false, outputDirectory:false, openInExplorer:false, openFile:false, reveal:false, pickDirectory:false, deleteSource:false, singleFile:false, contextMenu:false}, cuts:[...同 1B...]}`。
- 版本：boot 的 `window.HuobanWeb.version / getStatus().version` 为 `'1c'`；worker `WORKER_VERSION` 为 `'1c'`。

### 1B → 1C 变更（向后兼容）

- 保留：info/import_file/job_poll/cancel/review*/apply_adjust/force_import 全部不变；EPUB-only build 的 `product` 字段与 1A/1B 完全相同（仍是含 `data` 的 EPUB 产物），`fonts:false`；默认 `format`（缺省且无 azw3）仍只出 EPUB。
- 新增：`products` 数组、`azw3`、`cover_mode`、`cover_artifacts`、`timings.azw3_ms`；build 支持 `format` 三档与 `azw3` 勾、`title/author/language/coverMode/coverLook`。
- 新 RPC：`pick_cover`、`preview_cover`、`discard_session`；主线程桥新增 `api.pick_cover / api.preview_cover / api.discard`。
- 仅 AZW3 时 outdir 只有 .azw3（中间 EPUB 只在 `/work/<sid>/step.epub`，不出现在 `products` / `product` / 用户产物目录）。

## 阶段 1D 增量契约（内嵌字体）

### 装载与缓存

- manifest 新增 `fonts`：三份字体母版的 `[{name, bytes}]`（本仓实测 `NotoSerifCJKsc-Regular.otf 24,543,080 B`、`LXGWWenKai-Regular.ttf 25,928,940 B`、`HanaMinB.otf 32,201,032 B`，合计 **82,673,052 B**）；`fontBase` 仍为 `/fonts/`。worker `info` 结果增 `fonts` 列表（含 name/bytes）与 `fontBase`；`phase:'1d'`、`WORKER_VERSION='1d'`。
- 静态服务（本地预览 `tools/web_serve.py` 与生产部署）对 `/fonts/` 路由必须返回 **`Cache-Control: public, max-age=31536000, immutable`**；其余路由仍 `no-store`。页面不引外网，母版只从同源 `/fonts/` 取。
- `fonts=true` 的 `build`：worker 在调用 Python 前把 manifest `fonts` 三份母版**每次**从同源 `fontBase+name` `fetch` 写入 Pyodide `/fonts/<name>`（不因上次已在虚拟 FS 而跳过，这样浏览器 HTTP 缓存可在同 profile 的第二次运行命中；热跑时由浏览器缓存供数）。每份记录 `{name, bytes, fetch_ms, transfer_size, encoded_body_size, decoded_body_size}`（`transfer_size` 取 worker 内 Resource Timing 同名最新条目；未知记 null）。抓取失败（非 2xx / 网络异常）返回明确错误对象 `fonts_fetch_failed`，不继续打包、不静默降级。
- 封面字体懒加载（1C 的 `coverFonts`）仍只在首次自动封面时取一次；若本次 `fonts=true` 已拉过三份母版，则把 `coverFontsPromise` 置为已完成（等价于封面字体已加载；不再重复拉取），避免自动封面重复拉取；`fonts=false` 时不拉任何母版，行为与 1C 完全一致。

### build（fonts 参数与返回字体信息）

- 请求新增/启用 `fonts:<boolean>`（1D 起允许 `true`；省略/false 仍是默认，不嵌字体）。主线程 `api.build(job_id, options)` / `build_epub` 透传 `!!options.fonts`；其他参数（format/azw3/coverMode/coverLook/title/author/language/modified）不变。
- 语义：`epub.build_epub(book, fonts=fonts, ...)` 直接走 stock 字体子集化/嵌入链（Pyodide 的 `/fonts` 即三份母版）；临时包裹 `epub.plan_fonts` 累计子集化耗时后 `finally` 还原；若 `fonts=true` 但结果 EPUB 条目中没有 `OEBPS/Fonts/` 字体文件，返回错误 `fonts_embed_failed`（message 含 warnings，不返回无字体的假成功）；`fonts=true` + AZW3 时由同一份带字体 EPUB 调 `kf8.build`，AZW3 同样带字体。
- 结果新增字段：
  - 顶层与 EPUB 产物：`fonts:<boolean>`（本次是否请求内嵌字体；false=未内嵌）、`font_files:[<包内条目名>]`（如 `["OEBPS/Fonts/serif.otf","OEBPS/Fonts/kai.ttf"]`；fonts=false 为 `[]`）、`font_files_count`、`font_files_bytes`、`font_file_details:[{name, file, bytes, sha256}]`（按 EPUB zip 条目读取；fonts=false 为空）。AZW3 产物带 `fonts:<boolean>`（不重复列 EPUB 条目）。
  - 顶层（worker 统计）：`font_details:[{name, bytes, fetch_ms, transfer_size, encoded_body_size, decoded_body_size}]`、`fonts_fetch_ms`、`fonts_master_bytes`、`fonts_transfer_size`。
  - `timings`：除 1C 的 `epub_ms/azw3_ms/total_ms/worker_ms/wall_ms` 外，**Python 阶段**的 `epub_ms` 是含字体子集化的整段；新增 `fonts_plan_ms`（子集化/字体规划累计，`epub.plan_fonts` 包裹计时）、`fonts_plan_calls`、`epub_other_ms`（`max(0, epub_ms - fonts_plan_ms)`）；**worker 阶段**写入 `timings.fonts_fetch_ms / fonts_master_bytes / fonts_transfer_size` 与 `worker_ms`（总 JS 墙钟，含字体 fetch）；boot 追加 `timings.wall_ms`（作业墙钟）。`plugins` 顶层 `epub_ms` 等保留在 `timings` 内；字段命名以结果示例为准。
  - 结果示例（字体关键字段）：
    ```
    {
      "fonts": true, "font_files": ["OEBPS/Fonts/serif.otf", "OEBPS/Fonts/kai.ttf"], "font_files_count": 2, "font_files_bytes": 2835912,
      "font_file_details": [{"name":"OEBPS/Fonts/serif.otf","file":"serif.otf","bytes":1650704,"sha256":"28fd1554..."}, {"name":"OEBPS/Fonts/kai.ttf","file":"kai.ttf","bytes":1185208,"sha256":"67f40b1c..."}],
      "font_details": [{"name":"NotoSerifCJKsc-Regular.otf","bytes":24543080,"fetch_ms":123.4,"transfer_size":24543080,"encoded_body_size":24543080,"decoded_body_size":24543080}, ...三份...],
      "fonts_fetch_ms": 612.3, "fonts_master_bytes": 82673052, "fonts_transfer_size": 82673052,
      "timings": {"fonts_fetch_ms": 612.3, "fonts_master_bytes": 82673052, "fonts_transfer_size": 82673052, "epub_ms": 40457.2, "fonts_plan_ms": 38538.2, "fonts_plan_calls": 1, "epub_other_ms": 1919.0, "azw3_ms": 0.0, "total_ms": 40457.2, "worker_ms": 41080.0, "wall_ms": 41100.0}
    }
    ```
  - 热跑（同 profile）：三份母版 fetch 由浏览器 HTTP 磁盘缓存命中，worker Resource Timing `transfer_size=0`（`fonts_transfer_size=0`）、CDP Worker 目标 `fromDiskCache=true / encodedDataLength=0`、服务端日志热跑 0 条 `/fonts/` 请求；产物 sha 与冷跑一致。
- 错误码：`fonts_fetch_failed`（字体母版拉取失败；`message='字体母版加载失败：...'`，`detail` 记底层原因，`error_title='打包失败'`）；`fonts_embed_failed`（构建结果无 OEBPS/Fonts 条目，`error_title='打包失败'`）；`fonts=true` 不再返回 `unsupported`（format 非法仍 `unsupported`）。

### 能力与版本（1D）

- `capabilities.phase='1d'`；`features.fonts=true`（其余同 1C：cover/coverPreview/azw3/importTxt/importEpub/review/applyAdjust/forceImport=true；prefsLocalStorage/download/outputDirectory/... 仍 false）；`window.HuobanWeb.version / getStatus().version` 与 worker `WORKER_VERSION` 为 `'1d'`。
- 1C → 1D 兼容：`fonts` 缺省/false 时产物字节不变（小书无封面 EPUB 仍 147,190 B / `680d4883…`）；新增字段 `font_files*`、`font_details`、`fonts_fetch_ms` 等在 false 时为空数组/0/false，不破坏 1A/1B/1C 的自检（旧版本自检中显式断言 `phase=='1c'` / `features.fonts==false` 的版本检查按预期会因版本推进变化）。

## 阶段 1E 增量契约（界面接入前兼容桥）

### 版本与能力位

- worker `WORKER_VERSION='1e'`、worker info `phase:'1e'`；`window.HuobanWeb.version` / `getStatus().version` 为 `'1e'`；`capabilities.phase='1e'`。
- `capabilities.methods` 增：`prefs_load`、`prefs_save`、`about_links`、`open_url`、`pick_file`、`download`（原有 info / app_info / import_file / job_poll / build / build_epub / cancel / review / review_more / review_detail / apply_adjust / force_import / pick_cover / preview_cover / discard 均保留）。
- `capabilities.features`：`prefsLocalStorage:true`、`download:true`、`pickFile:true`、`dragDrop:true`、`aboutLinks:true`、`openUrl:true`（既有 importTxt / importEpub / review / applyAdjust / forceImport / cover / coverPreview / azw3 / fonts 为 true；outputDirectory / openInExplorer / openFile / reveal / pickDirectory / deleteSource / singleFile / contextMenu 仍 false，`cuts` 不变）。

### 网页偏好（主线程 localStorage，不经过 worker）

- 存储键：`huoban.web.prefs.v1`；值只有三项：`{format: 'epub'|'epub+azw3'|'azw3', theme: 'system'|'light'|'dark', fonts: boolean}`。默认 `{format:'epub', theme:'system', fonts:false}`（网页端字体默认关）。**不存** `outdir`、`delete_source`、`single_file`，也不读不认识的键；桌面的 `gui/prefs.py` 与 `%LOCALAPPDATA%\huoban\prefs.json` 不受影响。
- `api.prefs_load()` → Promise 恒 resolve `{prefs:{format, theme, fonts}}`（不抛）。每次从 localStorage 读；读不到/坏 JSON/存储不可用则保留本次运行已有的值（新页面即内置默认）。非法字段值逐项回默认/现值（format 不合法 → 现值；theme 不合法 → 现值；fonts 非布尔 → 现值）。
- `api.prefs_save(patch)` → Promise 恒 resolve `{ok:<bool>, prefs:{format, theme, fonts}}`。`patch` 只认 `format` / `theme` / `fonts` 三个键，其余键忽略；按 patch 合并到当前值。写入 localStorage 失败时 `ok:false`，但 `prefs` 仍是本次运行生效的新值（与桌面偏好的静默降级同口径）。
- 形状对应桌面：桌面 `prefs_load` 返回 `{prefs: 六项}`、`prefs_save` 返回 `{ok, prefs: 六项}`；网页端外层信封相同，`prefs` 内只保留上述三项。

### app_info（桌面字段 + 网页字段）

- worker RPC `{method:'app_info', params:{prefs:{format, theme, fonts}}}`：Python 用 `gui.prefs.resolve(None, prefs)` 算出完整偏好（未传项按 gui 默认），`azw3_tick = gui.prefs.azw3_checkbox(format)`（唯一实现），返回：
  `{version: huoban.__version__, max_input_mb: gui.api.MAX_INPUT_BYTES // 1024 // 1024, theme, azw3: huoban.azw3.available() is not None, azw3_tick:{checked, locked}, prefs: 六项}`。
- 主线程 `api.app_info()` 合并为：`{version, max_input_mb, theme, azw3, azw3_tick, prefs:{format, theme, fonts}, web:true, phase:'1e', capabilities}`。`prefs` 是网页端三项（覆盖 worker 的六项）；桌面既有字段名一个不少。引擎加载失败时仍 resolve：`{version:'', theme, prefs, web:true, phase, capabilities, error, error_code}`（没有 `azw3_tick`，界面按「拿不到键就保持默认」处理）。

### 关于页外链：about_links 与 open_url

- worker RPC `about_links {}` → `{links:{xiaohongshu, github, ifdian}}`，值直接取 `gui/api.py` 的 `_ABOUT_LINKS`（白名单唯一来源，不在前端写死 URL）。
- 主线程 `api.about_links()` → Promise resolve `{links:{...}}`；取不到时 `{error:'<人话>'}`（不抛）。成功后会缓存到主线程。
- `api.open_url(url)` → `{ok:true}` 或 `{error}`。先把传入值 `String(url).trim()`，空值 → `{error:'没有给出要打开的地址'}`；与三条白名单**逐字比对**，不在清单 → `{error:'这个地址不在活板的放行清单里，没有打开'}`；通过 → 调 `window.open(target, '_blank', 'noopener')` 并返回 `{ok:true}`。白名单已缓存时在同一调用栈同步调 `window.open`（保住用户点击手势、避免被弹窗拦截）；未缓存时先经 worker 取 `about_links`（会启动引擎）再开。`gui/ui.html` 的「关于」页在 `pywebviewready` 里已调 `app_info` 与 `about_links`，正常启动即已缓存。

### pick_file（真实文件选择框）

- `api.pick_file()` → Promise resolve：
  - 选中：`{paths:[令牌], token:令牌, name:'原文件名', bytes:字节数, sha256:'<hex>'}`。`paths` 与桌面 `pick_file` 同形（单元素），界面现有 `res.paths[0]` → `startImport(path)` 可直接用；令牌可原样交给 `api.import_file(令牌)`（缺省 source 为 `/books/<name>`，name 来自 File.name）。
  - 取消：`{paths:[]}`（不是失败，无 `error`）。
  - 失败：`{paths:[], error:'<人话>'}`（无 window/document 等异常也 resolve，不抛）。
- 实现：在 `document.body` 插入真实 `<input type="file" accept=".txt,.text,.epub" id="huoban-web-file-input" data-huoban-web="pick-file">`（移出可视区；后缀集合与桌面 `TXT_SUFFIXES | EPUB_SUFFIXES` 一致），监听 `change` 读 `input.files[0].arrayBuffer()` → `HuobanWeb.registerFile(bytes, {name, lastModified: file.lastModified})` 得令牌（`web:<seq>/<文件名>`）；监听 `cancel`（Chromium 113+）与 window `focus` 兜底（只有真的离开过窗口（blur）再回焦、400ms 后 files 仍空才视为取消，页面自身回焦不会误取消）；结束后移除 input 与监听。`input.click()` 在调用栈内同步发出（保住用户手势，iOS 也按真实 input 走）。

### 拖放桥（drop → 令牌 → window.__onDropPath）

- `boot.js` 在 `window` 捕获阶段监听 `dragover` / `drop`：
  - `dragover`：只要 `dataTransfer.types` 含 `Files` 或 `files.length>0`，`preventDefault()` 并置 `dropEffect='copy'`。
  - `drop`：`preventDefault()`，取 `dataTransfer.files[0]`（**只接第一个**，与桌面 `gui/app.py` 的 `_dropped_paths`/`paths[0]` 同口径），`file.arrayBuffer()` → `registerFile` 得令牌 → 调用 `window.__onDropPath(令牌)`（`ui.html` 现有入口，进入 startImport 流程；五色墨迎宾仍由 `ui.html` 自己的 dragenter/dragover 驱动）。若 `window.__onDropPath` 尚未定义，令牌记入 `getStatus().pendingDrops`。读取/回调异常记入 `getStatus().lastError`，不抛到页面。

### download（产物下载）

- `api.download(jobId, options?)`（`jobId` 为 `build` 作业号；`options` 可省）：
  - `options.kind`：`'epub'` 或 `'azw3'`，按产物类型挑；`options.filename`（或 `options.name`）：按产物文件名挑；都不给 → 该作业的主产物（`payload.product`，即 EPUB 存在时 EPUB）。
  - 成功：把产物字节（`products[].data`）包成 Blob（mime 用产物的 `mime`），`URL.createObjectURL` + 隐藏 `<a download="<产物文件名>" href="blob:…">` 追加到 body 并同步 `a.click()`（用户点击手势内触发浏览器下载；不调用 File System Access API、不做输出目录/覆盖确认），30 秒后移除 a 并回收 URL。返回 `{ok:true, job_id, kind, filename, bytes, sha256, mime}`。
  - 失败：`{ok:false, error:'<人话>'}`（任务不存在 / 不是 BUILD / 还在跑 / 失败 / 无产物 / 找不到指定产物 / 数据已不在），恒 resolve。
- 阶段二 `ui.html` ⑤ 页「打开这本书」在网页版（`app_info.web===true`）改为「下载」并调 `api.download(state.currentJob)`（或按 `products` 逐个提供下载入口）；本单只准备桥与协议，不改 `ui.html`。

### 1D → 1E 兼容与差异

- 保留：1A–1D 全部 RPC、字段与行为不变；`fonts=false` 默认/无封面小书 EPUB 仍 147,190 B / `680d4883…`；`api.info()` 结果与旧字段保持（仅 phase/workerVersion 变 `'1e'`）。
- 变更：`api.app_info()` 在 1D 及以前是 `api.info()` 的别名，1E 起按桌面 `app_info` 形状返回并附带 `web/phase/capabilities`（不再含 `huobanVersion/loadMs` 等 info 字段）。旧自检脚本没有调用 `app_info`；需要引擎装载信息的调用方继续用 `api.info()`。
- 新增字段：`getStatus()` 增 `prefs / aboutLinksLoaded / pendingDrops`。
- 旧版本自检里显式断言 `phase=='1d'`（或更早）的版本检查会因版本推进变 false；行为类断言应保持通过。

## 阶段 2A 接入说明（gui/ui.html 接兼容桥）

- `gui/ui.html` 在网页版由构建/自检页在它的主 `<script>` 之前加载 `/web/boot.js`。主线程判定网页版的两处同源事实：启动同步读 `window.HuobanWeb.capabilities.web === true`（`state.web`），以及 `app_info()` 返回的 `web: true`（`pywebviewready` 里再确认并调用 `applyWebCuts()`，幂等）。桌面端没有 `HuobanWeb` 且 `app_info` 不带 `web`，所有分支保持原桌面行为。
- 网页版在 `ui.html` 里真正移出 DOM（`removeChild`，不是 `hidden`/`display:none` 占位）：④ 页 `.outdir-row`（输出到/输入框/清空叉/选目录）；偏好页的「只留成书」「输出到」「删去原稿」三行与 `.pf-cut` 分隔；同名覆盖弹窗 `#ovl` 与浮字 `#ovl-toast`；⑤ 页 `#btn-done-open`（打开所在目录）；错误页 `#btn-err-reveal`（打开所在目录）；自绘右键菜单 `#ctx-menu`。`contextmenu`/`mousedown` 的自绘菜单拦截在网页版直接 return，浏览器原生右键菜单可用。
- ⑤ 页主按钮 `#btn-done-read` 在网页版文案改为「下载」（id 不变）；点击时对该次 build 作业的 `payload.products`（缺省回退主产物）逐个调 `api.download(jobId, {kind})`，产物字节由 `boot.js` 以 Blob + 隐藏 `<a download>` 下载；失败显示错误页并保留「回上一步」。`#btn-done-open` 已移除，只剩「再来一本」与「下载」。
- ④ 页「付梓」在网页版向 `api.build_epub` 传 `meta={title, author, language, azw3, format: state.prefState.format, fonts: state.prefState.fonts, cover_mode?, cover_look?}`（不传 `outdir`）；`format` 是偏好三档、`azw3` 是 ④ 页勾，由 `boot.js` 按与 `gui.prefs.outputs_for` 相同的口径归一成最终产物集合。偏好里的 `fonts` 默认 `false`，勾上后以 `fonts:true` 走 worker 三母版拉取/子集化/嵌入。
- 偏好页在网页版只保留「输出格式」（EPUB/AZW3 两块印，三档规则不变）与「内嵌字体」两行；主题仍走顶栏三态按钮；关于页三条外链与二维码不变（`about_links` / `open_url` 走 1E 桥）。
- 书名牌：`pick_file` 的 `paths[0]` 与拖放桥传给 `window.__onDropPath` 的都是令牌 `web:<seq>/<文件名>`（文件名来自 File.name，经 `normalizeName` 清洗）；`ui.html` 现有 `bookNameOf(path)` 按最后一个 `/` 取基名去扩展名，欢迎屏/忙碌屏显示真实书名，不显示 `web:1`。令牌原样交给 `api.import_file`，boot 用完整令牌查文件表。

## 阶段 2B 增量契约（复核缺字组跟随网页偏好 fonts）

### 网页偏好 → worker 同步（prefs_sync）

- 背景：`gui.review._review_groups` 按 `gui.prefs.load()['fonts']` 决定是否跑缺字检测：**fonts=false 时不算缺字、不把「缺字」类目加进列表（4 类）；fonts=true 时才调用 `huoban.fonts.missing_chars` 并追加「缺字」组（5 类）**。worker 里 `gui.prefs.load()` 读虚拟 FS 的 `/work/_web_prefs.json`（`HUOBAN_PREFS_PATH=/work/_web_prefs.json`），启动默认 `fonts:false`。
- `web_boot.write_web_prefs(prefs)`：只认 `format`（`epub|epub+azw3|azw3`）、`theme`（`system|light|dark`）、`fonts`（布尔）；非法值逐项回默认，未知键忽略；写 `/work/_web_prefs.json`，返回 `{ok:true, prefs}` 或 `{ok:false, error}` 不抛。worker bootstrap 仍以 `fonts:false` 的默认初始化该文件。
- 新增 worker RPC `prefs_sync`：请求 `{method:'prefs_sync', params:{prefs:{format, theme, fonts}}}`。worker 先 `await ensureReady()`，再在字体锁 `withFontLock` 内：
  - 若 `prefs.fonts === true`：确保三份母版 `NotoSerifCJKsc-Regular.otf`、`LXGWWenKai-Regular.ttf`、`HanaMinB.otf` 都在 Pyodide 的 `/fonts/` 里——已在 MEMFS 里的跳过（`fetch_ms:0, transfer_size:0, source:'memfs'`），缺的从同源 `fontBase + <name>` `fetch` 写入（记录 `fetch_ms`、`transfer_size`、`source:'fetch'`）；**拉取失败回错误 `fonts_fetch_failed`（message 以「字体母版加载失败：」开头，detail=`prefs_sync fonts`），且不把 fonts=true 写进偏好文件**。
  - 调 Python `prefs_sync`：写 `/work/_web_prefs.json` 并作废所有会话的复核组缓存（`session.extra['review']`），否则同一 result 的缓存会让 4 类/5 类不跟着改。
  - 成功结果：`{prefs:{version,format,theme,fonts}, sessions_invalidated:<int>, fonts:<bool>, font_details:[{name,bytes,fetch_ms,transfer_size,source}], fonts_fetch_ms, fonts_master_bytes, fonts_transfer_size}`。
  - 字体锁：`prefs_sync` 的缺字字体预备、`build` 的 `fonts=true` 三母版拉取、自动封面的 `ensureCoverFonts` 共用同一把串行 Promise 锁，避免并发写/读同一份 `/fonts/` 文件。`prefs_sync` 拉过三份母版后把 `coverFontsPromise` 置为已满足（自动封面不重复拉 NotoSerif）。
- 主线程 boot：
  - `api.prefs_save(patch)` / `api.prefs_load()` 发现 `fonts`（或 format/theme）与当前不同时 `state.prefsVersion += 1`；**fonts 改变时立即调用 `ensureWorkerPrefs()` 后台同步**（`prefs_save` 仍立刻 resolve `{ok, prefs}`，不等 worker；`prefs_load` 在 worker 已存在且 fonts 变时同样踢一次）。
  - `ensureWorkerPrefs()`：同一 worker epoch 且同一 prefsVersion 同步成功一次后复用结果；worker 重建（`workerEpoch` 变，含取消后/页面重载后的首次）或 prefsVersion 变会重新同步；连续变更按顺序串行（后一次等前一次落定再发）。失败不缓存。
  - `api.review / review_more / review_detail` 在发 RPC 前 `await ensureWorkerPrefs()`；同步失败（如字体母版 404）由 reviewCall 统一转成 `{error:'字体母版加载失败：…', error_detail:…}`，不静默退回 4 类。
  - `getStatus()` 增 `prefsVersion`、`prefsSynced`（当前 worker 同 epoch 同版本已成功同步）、`lastPrefsSync:{at,epoch,version,fonts,result}`。
  - 页面重载后 boot 从 localStorage 读回 `state.prefs`（fonts 可为 true）；首次复核会先 `prefs_sync`（必要时拉三份母版）再复核，因此口径正确。

### 复核 payload 随 fonts（缺字组）

- `fonts=false`（默认/手机）：`review` 仍返回 4 组 `del / merge / chap / tree`，与 1B/2A 参考完全一致（不缺组、不出现 `font`）。
- `fonts=true`：`review` 返回 5 组，在 `del/merge/chap/tree` 之后追加 `{key:'font', name:'缺字', unit:'种', act:false, hint:'只能看，改不了', num:<缺字种数>, rows:[], keys:[], more:false, note:'这 N 种字内嵌字库没有。' | '这本书的字，内嵌字库都认得。'}`（由 stock `gui.review._review_groups` / `_font_group` 计算；`note` 在 N>0 时为「这 N 种字内嵌字库没有。」、N=0 且字体池可用时为「这本书的字，内嵌字库都认得。」）。
- 字体池口径：Pyodide 里 `huoban.fonts.available_fonts()` 通过 `platform_layer.font_dirs('/')` 只看到 MEMFS 的 `/fonts/`（三份仓库母版）；`missing_chars` 取正文字体（NotoSerifCJKsc）与补字字体（HanaMinB）的 cmap 覆盖，`_normalize_chars` 补 ASCII 可见字符与 U+3000。**桌面原生参考必须把字体池限定为仓库 `fonts/`**（`huoban.fonts.missing_chars(..., font_dirs=[repo/fonts])`），同一本书、同一 pool 下逐字段一致（组名/num/rows/keys/more/note/name/page）。
- 失败契约：`fonts=true` 但三份母版不在 `/fonts/` → `review*` 返回 `{error:'缺字检测需要的内嵌字体母版还没有加载：<names>'}`；`review` 计算后缺 `font` 组 → `_err('review_failed', '复核数据缺少缺字组（fonts=true 口径未生效）')`；`num==0` 且 `note==''`（字体覆盖读取失败/池不可用）→ `_err('fonts_unavailable', '缺字检测没有给出结果（字体覆盖读取失败或字体池不可用）')`；均不静默少组。
- 版本/能力：阶段 2B 不改 `phase`/`WORKER_VERSION`（仍 `'1e'`）与 capabilities（`features.fonts=true` 早已在 1D 打开）；2A 的界面/自检契约不变。

## 阶段手机档一期（选书页 / 处理中页真阶段）

- **手机档判定（gui/ui.html + CSS）**：`html[data-mobile="1"]` 当且仅当 `matchMedia("(hover: none), (pointer: coarse)").matches` **且** `matchMedia("(max-width: 700px)").matches`（触屏/粗指针 + 活板单栏断点 700px，不只看宽度）；桌面宽屏（1280 等）不满足，原桌面选书/处理中分支与样式一字不动。媒体查询变化/`resize`/`orientationchange` 时重算。
- **① 选书页（定稿 `designs/web-phone-select-甲四稿.html`）**：手机档隐藏桌面 `#view-drop main`（无四角框/无底/无「把书拖到这里/请松手」），显示全屏透明 `.m-pick-surface`（`role=button`，除右上偏好/主题与右下关于外整页可点）+ 内联手写「择书」SVG（`viewBox="35.165 42.5 1408 900"`，`d` 取自定稿 9,397 字符，不变字形，显示宽 150px）+ `TXT · EPUB`（12px / .24em / 20px 上距）。点按或键盘 Enter/Space → `api.pick_file()` 真实 `<input type=file accept=".txt,.text,.epub">`。
- **点击迎宾涟漪**：`.m-welcome-layer` 在落点生成 `.m-ink-event[data-color]`（五色朱/青/黛/赭/墨按深浅取 `l`/`d`，整次一支色不跳；`--tone` 写内联）：`.m-ink-wash` 320×320（径向渐变 `.20/.15@34%/.065@62%/0`，1400ms cubic-bezier(.2,.7,.2,1) scale .26→1）、`.m-ink-ring` 320×320 1px 细环 rgba(tone,.34)（1320ms scale .18→1），两者 `margin:-160px 0 0 -160px` 同心；1.6s 后移除。手机处理中页无 blur；`prefers-reduced-motion: reduce` 下手机 busy 全部动画关闭、涟漪动画缩为 1ms。
- **手机校验态**：选书页 `.m-error-pane`（标题「这个文件不能处理」）——类型不对（扩展名不是 `.txt/.text/.epub`）：`只接受 TXT 或 EPUB 文件，这个是 <ext>`；0 字节：`这个文件是空的（0 字节），里面没有正文`；整本糊行（后端 `one_line_book` / `can_continue`）：设计定稿四段文案末句「…再选进来。」（**手机端「再选进来」，桌面端错误页仍用 gui.jobs 的「再拖进来」**）。前两者在 `pick_file` 返回后本地判定，不进 worker；整本糊行由 `poll` 在 `state.mobile` 下直接显示该 pane。按钮「换一个文件」（重置并再开真实文件框；oneline 时丢弃旧 job）与「仍然继续」（`force_import(jobId)`，沿用同会话）。
- **② 处理中页（定稿 `designs/web-phone-busy-乙二稿.html`）**：手机档隐藏桌面 `#busy-stage`/`#busy-fore`，显示 `.m-busy`：左侧 `处理中 / 书名(30px) / 正在 / 当前阶段大字(44px) / 等待语(15px)`（`.m-busy-main` padding 50 96 96 28），右侧 `.m-spine`（`right:24px; top:154px; bottom:116px; width:44px`）四阶段「读入原稿/清洗原文/切分章节/整理成书」，当前/已过/未到三种态的圆点/竖排字（`writing-mode: vertical-rl; text-orientation: upright`）；底部取消复用 `#btn-cancel`（fixed，left/right 28，bottom 18，高 48 → 390 宽下 334×48）。动画仅 `m-dot-breathe`(opacity) 与 `m-text-breathe`(opacity)；无 transform/blur/filter/backdrop-filter 动画（桌面的 blur 背景层在手机隐藏）。
- **真实四阶段打点（不是假进度）**：
  - 规范：`0 read 读入原稿`（取文件/读入）、`1 clean 清洗原文`（`clean.clean_bytes` / EPUB 读取）、`2 tree 切分章节`（`model.to_dict` 章节树 / EPUB 产物拼装）、`3 build 整理成书`（EPUB / AZW3 打包，含字体拉取与封面）。
  - worker 在 Pyodide 里挂 JS 回调 `_WEB_STAGE_CB`；`web/py/web_api.py` 在 `_run_txt`/`_run_epub` 的 clean、tree 边界及 `build` 入口调用 `_emit_stage(key)`（回调缺失/异常不影响引擎）。worker `doImport` 在上传读入开始时发 `stage:'read', stageIndex:0`；`apply_adjust` / `force_import` 进入时同样发 read；`doBuild` 的字体拉取/构建事件带 `stage:'build', stageIndex:3`。
  - 进度事件（worker→boot）新增字段：`{v:1, event:'progress', id:<rpcId>, stage:'read'|'clean'|'tree'|'build'|'cleaned'|'built', stageIndex:0..3（仅四阶段）, name}`；boot 以 `CustomEvent('huoban:progress', {detail})` 原样转发并更新当前运行作业的 `stage`。
  - `api.job_poll(jobId)` 结果新增 `stage`（0..3 或 null）与 `stage_key`；运行中/完成/失败/取消均带当前阶段。导入/重跑作业初值 0（读入原稿），构建作业初值 3（整理成书）；此后随真实进度事件推进。`state.mobile` 时 ui 监听 `huoban:progress` 与轮询 `stage`，同步手机处理中页的大字/等待语（等待语取 `['正在检字','墨正在醒','字在纸上等','手还没停'][stage]`）与书脊三态；桌面端不看这些字段，行为不变。
- 取消仍走 `api.cancel(jobId)`（terminate worker，下次调用重建）；手机档取消按钮 immediate 可点、回 `busyReturn`（导入/重跑/构建的既有返回屏）。
- 阶段/版本仍保持 `'1e'` 不改（2A 自检的 `phase=='1e'` 断言保持成立）；本档不重排 result/review/meta/done/prefs/about/error 的其余页面，手机端它们仍走原界面（能跑）。

## 0.7.0 增量契约（覆盖 1C/1D/2B 的字体母版、coverFonts 与错误码口径）

- **不再分发字体母版**：manifest 删除 `fonts` / `fontBase` / `coverFonts`，静态产物不再有 `fonts/` 目录；worker 全程不请求同源 `/fonts/`，也不读外网。`info` 结果增 `buildId`，不再含 `coverFonts`/`fontBase`/`fonts`；`phase`/`WORKER_VERSION` 为 `'1f'`。
- **缓存击穿**：`build_entry_script` 注入 `buildId`（由构建源码内容确定性哈希得出，不含时间/随机），worker URL、`boot.js`、`cover_canvas.js`、manifest URL 带 `?v=<buildId>`；worker 拉 huoban/gui/root/webPy 模块时同样附带 `?v=<buildId>`，写 Pyodide FS 的路径不带查询串。`web/manifest.json` 含 `buildId` 字段，`modules` 用相对 `huoban/` 的 posix 子路径（如 `plugins/fonts.py`）。
- **字体插件走 IndexedDB（内部，无公开桥/界面入口）**：库 `huoban-plugin-fonts`、版本 `1`、store `fonts`（`keyPath:'role'`），记录 `{role, name, sha256, bytes, data}`。每次 `prefs_sync` / `build` / `review*` 前在 `withFontLock` 内读取记录，校验角色合法、`sha256`、字节数、≤128 MB 与允许扩展名，写入 `/work/_plugin_fonts/files/<sha256>.<ext>` 与 `/work/_plugin_fonts/config.json`，Python 侧 `HUOBAN_FONT_PLUGIN_DIR=/work/_plugin_fonts`。IDB 不可用/损坏/写入失败只产生 `font_warnings` 并降级，不抛主线程错误页。
- **字体结果字段**：`fonts` 仍表示本次是否请求内嵌；`font_files*` / `font_file_details` 表示实际嵌入；`font_details` 改为本地插件明细 `{role,name,bytes,sha256,file,source:'indexeddb',transfer_size:0}`；`fonts_transfer_size` 恒为 0；`fonts_plan_ms` 口径保留；新增 `font_warnings`。`fonts=true` 无选择或 0 条目**成功返回**无字体 EPUB，不再返回 `fonts_embed_failed`；`prefs_sync` 不再返回 `fonts_fetch_failed`。
- **复核缺字组**：仅当 `prefs.fonts=true` 且插件存在可读 `body` 选择时 `review` 返回 5 组（含 `font`）；否则返回 4 组且不报错。`_review_font_problem` 不再因 `/fonts/` 缺失挡复核；`_review_font_payload_error` 只在有可读 body 选择时要求 `font` 组。
- **封面 Canvas 文字层（甲方案）**：`gui/cover.py` 的 `PlanBackend` 只产 `textOps`（字段固定 `{kind,text,x,y,size,weight,family,fill,tracking,stepRatio,align,deco}`）；`preview_cover` 对自动封面返回计划 `{base_png(dataURL), text_ops, pending_metrics, degraded, look, look_key, look_name, template, theme, background, width, height}`，boot 在 `pending_metrics` 非空时经内部 `measure_text` 批量向主线程 `measureText` 取度量并重算一次，再由 `web/cover_canvas.js` 的 `composeCoverText` 合成，对外仍返回原契约 `{data_url, look, look_key, ...}`。原书封面分支仍返回 `{data_url, look:null,...}`。
- **打包链路**：worker 在 `coverMode='auto'` 时先取计划、经内部 `measure_text`/`compose_cover` 桥合成 PNG 写到 `/work/<sid>/cover.png`，再调内部 `commit_cover` 让 Python `build` 采用该封面；`cover_artifacts.cover_png_*` 按实际合成 PNG 计算；Canvas 失败回退「无封面」照常出书。`web/cover_canvas.js` 的 `composeCoverText` 每次只编码一次 PNG（有 `canvas.toBlob` 时只走 `toBlob` 并从所得字节生成 `dataUrl`，不再额外调 `toDataURL`；无 `toBlob` 时只调一次 `toDataURL` 再解出 `bytes`），返回的 `dataUrl` 与 `bytes` 始终同源同字节。封底仍由 Pillow 生成。内部桥方法（`measure_text` / `compose_cover` / `commit_cover`）不进入 `capabilities.methods`，不暴露给 `ui.html`。
- **跨端确定性**：网页封面不再与桌面比 `cover_png_sha256` / `cover_pixel_sha256` 字节，改核 `look`、`text_ops`、文字内容与对比度审计；桌面 Pillow 后端同参连画字节一致。`fonts=false` 无封面小书 EPUB 哈希基线保持不变。
- **关于页静态数据前置（不依赖引擎）**：构建时从 `huoban/__init__.py` 的 `__version__`、`gui/api.py` 的 `_ABOUT_LINKS` / `MAX_INPUT_BYTES` 提取 `{version, maxInputMb, azw3, azw3Ticks, links}`，作为 `window.HUOBAN_WEB_CONFIG.about` 注入 `index.html`（`azw3Ticks` 与 `gui/prefs.py` 的 `azw3_checkbox` 三档一致，由测试逐档对照）。`boot.js` 检测到合法 `about` 时，`api.app_info()` / `api.about_links()` 在主线程立即 resolve（`app_info` 仍返回 `version / max_input_mb / theme / azw3 / azw3_tick / prefs / web / phase / capabilities`），并启动即缓存三条外链给 `open_url` 白名单及「关于」页页脚；**不为此创建 worker 或加载 Pyodide**。没有该配置的旧产物仍退回原 worker RPC 路径。
- **进入网页后台预热引擎**：`boot.js` 在派发 `pywebviewready` 之后用 `setTimeout(..., 0)` 排一次后台 `info` RPC，提前创建 worker 并让 Pyodide/模块在后台装载，缩短用户首次选书后的等待；预热不阻塞关于页与首屏数据（它们仍立即由主线程静态配置返回），失败静默忽略，用户真正导入时会按原逻辑重建/重试 worker；若导入已经先启动 worker，预热不重复调用。
