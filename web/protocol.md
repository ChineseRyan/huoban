# 活板网页版运行时协议（阶段 1A）

- 状态：阶段一第一小单（1A）契约；实现见 `web/boot.js`、`web/worker.js`、`web/py/web_boot.py`、`web/py/web_api.py`。
- 本阶段只覆盖：引擎信息、TXT 清洗与章节树摘要、EPUB 构建（fonts=false、无封面、固定 modified 仅测试用）、取消（终止并重建 worker）。复核修改、封面、AZW3、内嵌字体、界面集成留给后续小单。
- 本文件是 RPC 与 `window.pywebview.api` 兼容桥字段契约的唯一来源；实现与自检以此为准。

## 分层与传输

1. **主线程**：`web/boot.js` 提供 `window.pywebview.api`（Promise 风格，桌面 `gui/ui.html` 的一致入口）与 `window.HuobanWeb`（文件令牌、状态/诊断、能力表）。所有方法**成功与失败都 resolve 成对象**，不向调用方抛异常、不 print。
2. **Worker**：`web/worker.js` 是 module worker（`type:'module'`）。创建地址可配置：
   - `_workerUrl（默认 /web/worker.js，可在 window.HUOBAN_WEB_CONFIG.workerUrl 覆盖）
   - query 参数 `pyodideBase`（默认 /pyodide/）与 `manifestUrl`（默认 /web/manifest.json）；由 `window.HUOBAN_WEB_CONFIG` 合并覆盖。
   - worker 以动态 import 加载 `pyodideBase + 'pyodide.mjs'`，并 `loadPyodide({indexURL: pyodideBase})`；版本钉死 **Pyodide 314.0.8**（由部署物保证）。
3. **Worker RPC 信封**（boot ↔ worker，内部）：
   - 请求：`{v:1, id:<int>, method:<string>, params:<object>}`
   - 成功响应：`{v:1, id, ok:true, result:<object>}`（对象里可含二进制字段，通过 postMessage transfer list 转移，见各方法）
   - 失败响应：`{v:1, id, ok:false, error:{code:<string>, message:<string>, detail:<string>}}`
   - 事件：`{v:1, event:'ready', info}`、`{v:1, event:'progress', id?, stage, ...}`、`{v:1, event:'fatal', error}`。进度事件只做提示，不承载业务结果。
   - 单 worker 内一次只执行一个长任务；本阶段 boot 同刻只允许一个运行中的作业（`import_file` 或 `build`），第二条启动请求返回错误对象。

## 错误契约

- 错误对象固定三字段：`{code, message, detail}`；`message` 是短中文/诊断短句，`detail` 放 traceback 或底层原文。不向用户抛 JS 异常，不把原始堆栈当主文案。
- 错误码：`bad_request`（参数缺失/形状不对）、`unknown_method`、`unknown_file`（令牌不存在/失效）、`import_failed`、`build_failed`、`no_session`（会话不存在/已结束）、`sha_mismatch`（expectedSha256 不符）、`unsupported`（本阶段不支持的选项，如 fonts=true / format≠epub）、`engine_not_ready`、`worker_error`、`worker_terminated`（取消或重建导致）、`cancelled`、`internal`。
- Python 侧业务失败返回 `{"ok": false, "error": {...}}`，worker 原样映射到 RPC 的 `error`；worker 内部异常映射为 `engine_error` / `engine_not_ready`。

## Worker RPC 方法（阶段 1A）

### info

- 请求：`{method:'info', params:{}}`
- 结果：
 ```
{
  "apiVersion": 1, "phase": "1a",
  "huobanVersion": "0.5.2", "pythonVersion": "3.12.x", "pyodideVersion": "314.0.8",
  "modulesCount": 19, "guiModules": ["__init__.py", "prefs.py", "review.py", "cover.py"],
  "guiLoaded": ["gui", "gui.prefs", "gui.review", "gui.cover"], "guiErrors": {},
  "optionalPackages": {"PIL": {"ok": true, "version": "12.2.0"}, "fontTools": {"ok": true, "version": "4.62.1"}},
  "packageLoad": {"requested": ["pillow", "fonttools"], "loaded": ["pillow", "fonttools"], "errors": {}},
  "loadMs": 1234.5, "bootMs": 12.3
}
```
- 由主线程桥 `api.info()` 合并网页能力后的形状见下。

### import_file

- 请求参数：`{bytes:<ArrayBuffer>, name:<string>, source:<string, 可缺省>, expectedSha256:<string, 可缺省>}`；`bytes` 必须经 transfer list 转移。
- 语义：worker 把字节写入 `/work/incoming/<reqId>.bin`，Python 写入会话并只读调用 **stock 引擎**：
  `clean.clean_bytes(raw, source=source)` → `model.to_dict(book)`（章节树）→ 摘要；不修改引擎逻辑、不修改用户输入。
- `source` 缺省规则（boot 负责填）：`options.source` → 文件令牌自带 source → `'/books/' + name`（阶段 1A 自检口径为 `'/books/高尔基-童年.txt'`）。产品后续接入时由令牌携带 `/user/<name>`。`source` 影响 EPUB 的 identifier，自检必须固定传该值。
- 结果：
 ```
{
  "sessionId": "s1",
  "file": {"name": "高尔基-童年.txt", "source": "/books/高尔基-童年.txt", "bytes": 283708, "sha256": "0c38d794..."},
  "summary": {
    "title": "高尔基-童年", "author": "", "encoding": "...",
    "chapters": 12, "paragraphs": 4039, "chars": 75419,
    "stats": {"chapters": 12, "paragraphs": 4039, "chars": 75419, "avg_chars_per_chapter": 6284.9, "longest_title": "第01章"},
    "chapterTitles": ["第01章", "...共 12 个"],
    "warnings": 1, "warningTexts": ["..."],
    "warningItems": [{"code": "duplicate_chapters", "level": "order", "count": 5}],
    "treeChapters": 12, "treeVersion": "2"
  },
  "timings": {"clean_ms": 123.4, "tree_ms": 1.2, "total_ms": 124.6, "worker_ms": 200.0}
}
```
说明：`summary.paragraphs` 是 **章节树口径**（`model.stats(book)["paragraphs"]`，小书 4039）；EPUB 渲染口径的段数在 build 结果的 `product.paragraphs`（小书 4040，与既有原生参考一致，差 1 来自一处含换行的 note 段被渲染成 2 个元素）。`summary.warnings` 是清洗报告 `report["warnings"]` 的条数（小书 1 条「合并重复章节」；EPUB 打包告警另在 build 结果）。
- boot 的作业完成 payload 即上述对象，并带上 `jobId` 对应关系。

### build

- 请求参数：`{sessionId:<string>, modified:<string, ISO Z>, fonts:<boolean, 阶段 1A 必须 false>, format:<string, 阶段 1A 只接受 'epub'>}`
- 语义：Python 取会话里的 `book`，调用 **stock 引擎** `epub.build_epub(book, modified=modified, fonts=False)`（无封面），把产物写 `/work/<sessionId>/out/<stem>.epub`；worker 读回字节、以 ArrayBuffer 放进结果并 transfer 回主线程。
- 结果（`result.product.data` 为 transferable `ArrayBuffer`；worker 会移除内部 `out_path`）：
 ```
{
  "sessionId": "s1", "format": "epub", "modified": "2026-12-19T00:00:00Z", "fonts": false,
  "product": {
    "kind": "epub", "label": "EPUB3", "filename": "高尔基-童年.epub", "mime": "application/epub+zip",
    "bytes": 147190, "sha256": "680d4883...", "chapters": 12, "paragraphs": 4040,
    "warnings": [], "warnings_count": 0, "data": <ArrayBuffer>
  },
  "timings": {"epub_ms": 88.8, "total_ms": 88.8, "worker_ms": 130.0}
}
```
- 阶段 1A 不支持 `fonts=true`、`format≠'epub'`（返回 `unsupported`）；无封面、无 AZW3、无覆盖确认（网页端没有输出目录）。`product.data` 为产物完整字节，主线程可用 SubtleCrypto 复算 sha256 校验。

## 主线程兼容桥 `window.pywebview.api`（ui.html 将使用的 Promise 接口）

所有方法返回 Promise，**resolve 为结果对象**（失败时含 `error` 字段，不 reject）。分页/字段沿用桌面同名 JsApi 的消费习惯；本阶段只实现以下方法，其余留给后续小单（能力表里标 false，不提供空壳方法）。

| 方法 | 参数 | resolve 形状 |
|---|---|---|
| `info()` / `app_info()` | 无 | 成功：`{apiVersion:1, phase:'1a', web:true, huobanVersion, pyodideVersion, pythonVersion, modulesCount, guiLoaded, guiErrors, optionalPackages, packageLoad, loadMs, workerEpoch, workerRestarts, modifiedDefault, capabilities}`；失败：`{error, error_title?, error_detail?, error_code?}` |
| `import_file(input, options?)` | `input` = 文件令牌字符串，或 `Blob/File/ArrayBuffer/TypedArray`，或 `{bytes\|buffer, name?, source?}`；`options` = `{name?, source?, expectedSha256?}` | 成功立即：`{job_id}`；参数/令牌无效立即：`{error, error_code}`；运行中/完成结果走 `job_poll` |
| `job_poll(job_id)` | 作业 id | 运行中：`{state:'running', job_id, done:false}`；完成：`{state:'done', job_id, done:true, payload}`；失败：`{state:'error'\|'cancelled', job_id, done:false, error, error_title, error_detail, error_code, can_continue:false, cancelled}`；未知 id：`{error, error_title:'任务不存在', error_detail:'', can_continue:false, unknown_job:true}` |
| `build(job_id, options?)` | 第一参 = **已完成的导入作业 job_id**（会话句柄）；`options` = `{modified?, format?, fonts?}`，`modified` 缺省为 `'2026-12-19T00:00:00Z'`（阶段 1A 测试口径，产品接入后由调用方按实时时间传入） | 成功立即：`{job_id}`；不可打包/参数不支持：`{error, error_title, error_detail?, error_code?, can_continue:false}`；结果走 `job_poll` |
| `cancel(job_id)` | 运行中作业 id | 成功：`{ok:true, cancelled:true, job_id, worker_terminated:true}`；无此任务/已结束：`{ok:false, error}` |

- **import_file 完成 payload** = worker import_file 结果 + 无额外包装；**build 完成 payload** = worker build 结果（含 `product.data`）。
- `job_poll` 结果与桌面 `poll()` 的判断兼容：`res.error` 优先，其次 `res.done`，否则继续轮询。
- `window.HuobanWeb` 额外暴露（非 ui.html 契约）：`registerFile(data, opts?)`（返回令牌 `web:<seq>`；data = Blob/File/ArrayBuffer/TypedArray；`opts` 可为文件名字符串或 `{name, source}`；令牌可重复使用，传输前 boot 会复制）、`getStatus()`（调试/自检：`workerEpoch、workerRestarts、hasWorker、activeJobId、readyInfo、lastProgress、pendingCount、files、jobs` 概要）、`capabilities`、`config`。
- **作业生命周期与取消**：
  - 每个作业状态保存在主线程 boot（作业表）；长计算在 worker 内同步执行期间，`job_poll` 由主线程立即回答，不依赖 worker 事件循环。
  - `cancel(job_id)`：立即把该作业标为 `cancelled`（错误文案「已取消」），清空 `activeJobId`，调用 `worker.terminate()` 并丢弃未完成 RPC；下一次任何需要 worker 的调用（如 `info()`）**惰性重建**新 worker（`workerEpoch+1`、`workerRestarts+1`），引擎重新加载后正常服务。旧作业 id 不会复活。
  - 作业完成/失败后自动清空 `activeJobId`；同一时刻只允许一个运行中作业。`import_file` 完成后其 job_id 仍可作为 `build` 的会话句柄（只要 worker 未被终止；worker 终止后旧 job_id 的会话不可用，`build` 返回错误）。
- **能力开关（预留 + 本阶段事实）**：`capabilities = {web:true, phase:'1a', methods:{info, app_info, import_file, build, job_poll, cancel}, features:{importTxt:true, importEpub:false, review:false, applyAdjust:false, cover:false, coverPreview:false, azw3:false, fonts:false, prefsLocalStorage:false, download:false, outputDirectory:false, openInExplorer:false, openFile:false, reveal:false, pickDirectory:false, deleteSource:false, singleFile:false, contextMenu:false}, cuts:['output_directory','overwrite_dialog','open_in_explorer','delete_source','single_file','custom_context_menu']}`。后续小单按实现进展翻转对应 flag。
- **事件**：boot 在 DOM 就绪后派发 `window.dispatchEvent(new Event('pywebviewready'))`；worker 的进度事件转发为 `window.dispatchEvent(new CustomEvent('huoban:progress', {detail: msg}))`。
- **后台失败语义**：worker 内部异常、Python 异常、初始化失败都转成上面的错误对象，不产生未捕获 rejection；主线程 `window` 的 error / unhandledrejection 必须保持 0。

## 内核装载与虚拟 FS（阶段 1A）

- 启动顺序：`loadPyodide(314.0.8)` → 取 `manifestUrl`（JSON：`modules` 19 个 huoban 模块、`guiModules` = `__init__.py, prefs.py, review.py, cover.py`、`rootModules` = `platform_layer.py`、`huobanBase/guiBase/rootBase/webPyBase`、`optionalPackages`）→ 取并写 `/huoban/*.py`、`/gui/*.py`、`/platform_layer.py`、`/web/py/web_boot.py`、`/web/py/web_api.py` → `py.loadPackage(['pillow','fonttools'])` → `web_boot.bootstrap()`（插入 `sys.path`，import huoban、gui.prefs、gui.review、gui.cover，记录版本/可选包/导入错误）→ 发 `ready` 事件。
- 引擎装载只由 worker 做；主线程不执行任何 Python 业务逻辑，也不 import huoban。
- 虚拟 FS 布局：`/huoban`、`/gui`、`/platform_layer.py`、`/web/py`、`/work/incoming`、`/work/<session>/out`。阶段 1A 不写 OPFS、不落用户磁盘、不读用户输入文件路径。
