# 活板网页版运行时协议（阶段 1A + 1B）

- 状态：阶段一第二小单（1B）已更新契约；实现见 `web/boot.js`、`web/worker.js`、`web/py/web_boot.py`、`web/py/web_api.py`。1A 的 info / import_file / build / cancel 契约保持向后兼容（见「1A → 1B 变更」）。
- 范围：1A 引擎信息、TXT 清洗摘要、EPUB 构建（fonts=false、无封面、固定 modified 仅测试用）、取消重建；1B 补齐复核数据链路（review / review_more / review_detail / apply_adjust / force_import / validate_adjust）与 EPUB 导入；封面、AZW3、内嵌字体、界面集成仍留给后续小单。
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
   - 单 worker 内一次只执行一个长任务；boot 同刻只允许一个运行中的作业（import_file / apply_adjust / force_import / build），第二条启动请求返回错误对象。review* 与 validate_adjust 是短请求，经同一 worker 串行执行（worker 空闲时立即返回；长任务期间会被排到任务之后）。

## 错误契约

- 错误对象：`{code, message, detail}`，可选 `error_title`（给界面标题，如「这个文件不能处理」）与 `can_continue`（true 表示错误页可亮「仍然继续」，由 `force_import` 重跑）。`message` 是短中文/诊断短句，`detail` 放 traceback 或底层原文。不向用户抛 JS 异常，不把原始堆栈当主文案。
- 错误码：`bad_request`（参数缺失/形状不对）、`bad_adjust`（人工调整形状/内容不合法）、`unknown_method`、`unknown_file`（令牌不存在/失效）、`import_failed`、`epub_read_failed`、`clean_failed`、`build_failed`、`review_failed`、`no_session`（会话不存在/已结束）、`sha_mismatch`（expectedSha256 不符）、`one_line_book`（整本糊行默认拒收，带 `error_title='这个文件不能处理'`、`can_continue=true`）、`unsupported`（本阶段不支持的选项，如 fonts=true / format≠epub）、`engine_not_ready`、`worker_error`、`worker_terminated`（取消或重建导致）、`cancelled`、`internal`。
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
- 语义：worker 把字节写入 `/work/incoming/<reqId>.bin`，Python 再存到 `/work/<sessionId>/input/<安全文件名>`（原始字节只读副本），按扩展名分支：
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
| `build(job_id, options?)` | 第一参 = 已完成（done）且绑定会话的作业 job_id（import / adjust / force 均可）；`options` = `{modified?, format?, fonts?}`，`modified` 缺省 `'2026-12-19T00:00:00Z'`（测试口径，产品接入按实时时间传入） | 成功立即：`{job_id}`；不可打包/参数不支持：`{error, error_title, error_detail?, error_code?, can_continue:false}`；结果走 `job_poll` |
| `cancel(job_id)` | 运行中作业 id | 成功：`{ok:true, cancelled:true, job_id, worker_terminated:true}`；无此任务/已结束：`{ok:false, error}` |
| `review(job_id)` | 绑定会话的 job_id（任意状态，只要 worker 里还有该会话结果） | `review 结果` 或 `{error}` |
| `review_more(job_id, key, offset, count)` | 同上；`count` 缺省 40 | `{rows,total,more}` 或 `{error}` |
| `review_detail(job_id, key, index)` | 同上；`key` 为 `del/merge/chap/tree/font` | `detail 对象` 或 `{error}` |
| `apply_adjust(job_id, adjust)` | 绑定会话的 job_id；`adjust` = 完整新调整（`protect_lines` / `protect_ranges` / `merge_breaks`，可空 = 全撤销） | 合法：`{job_id}`（新 adjust 作业）；非法/忙碌/会话丢失：`{job_id:'', error}`；`job_poll` 完成时 payload 为新 TXT payload |
| `force_import(job_id)` | 失败/待继续的 TXT 导入 job_id（或同会话已完成 job_id） | 成功：`{job_id}`（force 作业）；缺失/忙碌：`{job_id:'', error}`；完成后 payload 为新 TXT payload |

- **import_file 完成 payload** = worker import_file 结果；**build 完成 payload** = worker build 结果（含 `product.data`）；**apply_adjust / force_import 完成 payload** = 重跑后的 TXT payload（同 import_file TXT）。
- `job_poll` 结果与桌面 `poll()` 判断兼容：`res.error` 优先，其次 `res.done`，否则继续轮询。错误对象的 `error_title` / `can_continue` 原样透传（`one_line_book` 可继续）。
- `window.HuobanWeb` 额外暴露（非 ui.html 契约）：`registerFile(data, opts?)`（返回令牌 `web:<seq>`；data = Blob/File/ArrayBuffer/TypedArray；`opts` 可为文件名字符串或 `{name, source}`；令牌可重复使用，传输前 boot 会复制）、`getStatus()`（调试/自检：`workerEpoch、workerRestarts、hasWorker、activeJobId、readyInfo、lastProgress、pendingCount、files、jobs` 概要）、`capabilities`、`config`。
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
