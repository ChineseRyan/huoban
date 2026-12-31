/* 活板网页版主线程兼容桥（阶段 1A–1E）。
   - 提供 window.pywebview.api（Promise）：info / app_info / import_file / build / job_poll / cancel /
     review* / apply_adjust / force_import / pick_cover / preview_cover / discard；
   - 阶段 1E：prefs_load / prefs_save（localStorage）、about_links / open_url、pick_file（真实 input）、
     拖放桥（window.__onDropPath）、download（Blob + a[download]）；
   - 把文件令牌/字节交给 module worker；
   - 作业表与 job_poll 在主线程立即回答；取消 = terminate worker，下次调用惰性重建；
   - 失败一律 resolve 成含 error 的对象，不抛、不 print。协议见 web/protocol.md。 */
(function () {
  'use strict';

  var DEFAULTS = {
    workerUrl: '/web/worker.js',
    pyodideBase: '/pyodide/',
    manifestUrl: '/web/manifest.json',
    modifiedDefault: '2026-12-19T00:00:00Z',
    rpcTimeoutMs: 120000,
    phase: '1f'
  };
  var userCfg = (window.HUOBAN_WEB_CONFIG && typeof window.HUOBAN_WEB_CONFIG === 'object') ? window.HUOBAN_WEB_CONFIG : {};
  var cfg = Object.assign({}, DEFAULTS, userCfg);

  // 构建时注入的关于页静态数据（版本号 / 三条外链 / 上限 / AZW3 勾初值）。
  // 有它时 app_info / about_links 在主线程直接回答，不启动 worker，也不等 Pyodide 装载。
  function normalizeAboutLinks(raw) {
    if (!raw || typeof raw !== 'object') return null;
    var x = raw.xiaohongshu;
    var g = raw.github;
    var i = raw.ifdian;
    if (typeof x !== 'string' || !x || typeof g !== 'string' || !g || typeof i !== 'string' || !i) return null;
    return { xiaohongshu: x, github: g, ifdian: i };
  }
  function readStaticAbout() {
    var a = cfg.about;
    if (!a || typeof a !== 'object') return null;
    var version = (typeof a.version === 'string') ? a.version.trim() : '';
    var links = normalizeAboutLinks(a.links);
    if (!version || !links) return null;
    var ticks = (a.azw3Ticks && typeof a.azw3Ticks === 'object') ? a.azw3Ticks : {};
    return {
      version: version,
      links: links,
      maxInputMb: (typeof a.maxInputMb === 'number' && a.maxInputMb >= 0) ? a.maxInputMb : 0,
      azw3: a.azw3 !== false,
      azw3Ticks: ticks
    };
  }
  var STATIC_ABOUT = readStaticAbout();

  var CAPABILITIES = {
    web: true,
    phase: '1f',
    methods: {
      info: true, app_info: true, import_file: true, job_poll: true,
      build: true, build_epub: true, cancel: true,
      review: true, review_more: true, review_detail: true,
      apply_adjust: true, force_import: true,
      pick_cover: true, preview_cover: true, discard: true,
      prefs_load: true, prefs_save: true, about_links: true, open_url: true,
      pick_file: true, download: true
    },
    features: {
      importTxt: true, importEpub: true, review: true, applyAdjust: true, forceImport: true,
      cover: true, coverPreview: true, azw3: true, fonts: true,
      prefsLocalStorage: true, download: true, pickFile: true, dragDrop: true,
      aboutLinks: true, openUrl: true,
      outputDirectory: false, openInExplorer: false, openFile: false, reveal: false,
      pickDirectory: false, deleteSource: false, singleFile: false, contextMenu: false
    },
    cuts: ['output_directory', 'overwrite_dialog', 'open_in_explorer', 'delete_source', 'single_file', 'custom_context_menu']
  };
  function cloneCapabilities() { return JSON.parse(JSON.stringify(CAPABILITIES)); }

  var state = {
    worker: null,
    workerEpoch: 0,
    workerRestarts: 0,
    pending: new Map(),
    reqSeq: 0,
    files: new Map(),
    fileSeq: 0,
    jobs: new Map(),
    jobSeq: 0,
    sessionSeq: 0,
    activeJobId: null,
    readyInfo: null,
    lastProgress: null,
    lastError: null,
    prefs: null,
    prefsVersion: 1,
    prefsSync: { promise: null, epoch: -1, version: -1 },
    lastPrefsSync: null,
    aboutLinks: null,
    aboutLinksPromise: null,
    pendingDrops: []
  };
  if (STATIC_ABOUT) {
    state.aboutLinks = {
      xiaohongshu: STATIC_ABOUT.links.xiaohongshu,
      github: STATIC_ABOUT.links.github,
      ifdian: STATIC_ABOUT.links.ifdian
    };
  }

  var PREFS_KEY = 'huoban.web.prefs.v1';
  var WEB_FORMATS = ['epub', 'epub+azw3', 'azw3'];
  var WEB_THEMES = ['system', 'light', 'dark'];
  var WEB_PREFS_DEFAULTS = { format: 'epub', theme: 'system', fonts: false };

  function cleanPrefs(raw, base) {
    var b = base || WEB_PREFS_DEFAULTS;
    return {
      format: (raw && WEB_FORMATS.indexOf(raw.format) >= 0) ? raw.format : b.format,
      theme: (raw && WEB_THEMES.indexOf(raw.theme) >= 0) ? raw.theme : b.theme,
      fonts: (raw && typeof raw.fonts === 'boolean') ? raw.fonts : b.fonts
    };
  }
  function copyPrefs(p) {
    var x = p || WEB_PREFS_DEFAULTS;
    return { format: x.format, theme: x.theme, fonts: x.fonts };
  }
  function loadPrefsFromStorage() {
    try {
      var raw = window.localStorage.getItem(PREFS_KEY);
      if (raw) {
        var data = JSON.parse(raw);
        if (data && typeof data === 'object' && !Array.isArray(data)) return cleanPrefs(data, WEB_PREFS_DEFAULTS);
      }
    } catch (e) { /* 存储不可用/内容坏了：回内置默认（与桌面读失败逐项回默认同口径） */ }
    return copyPrefs(WEB_PREFS_DEFAULTS);
  }
  state.prefs = loadPrefsFromStorage();

  // 阶段 2B：把网页偏好（尤其 fonts 开关）同步进 worker（写 /work/_web_prefs.json）。
  // 同一 worker 同版本只发一次；worker 重建（epoch 变）或偏好版本变才重新同步；
  // 连续改偏好按顺序串行，后一次一定在先前那次落地后再发。失败不缓存（下次复核重试并报错）。
  function ensureWorkerPrefs() {
    var s = state.prefsSync;
    if (state.worker && s.promise && s.ok !== false && s.epoch === state.workerEpoch && s.version === state.prefsVersion) {
      return s.promise;
    }
    var version = state.prefsVersion;
    var prefs = copyPrefs(state.prefs || copyPrefs(WEB_PREFS_DEFAULTS));
    var expectedEpoch = state.worker ? state.workerEpoch : state.workerEpoch + 1;
    var prev = (s.promise && s.epoch === expectedEpoch) ? s.promise.catch(function () {}) : Promise.resolve();
    var entry = { epoch: expectedEpoch, version: version, promise: null, ok: null };
    entry.promise = prev.then(function () {
      var raw = rpc('prefs_sync', { prefs: prefs });
      entry.epoch = state.workerEpoch;
      return raw.then(function (res) {
        entry.ok = true;
        state.lastPrefsSync = { at: Date.now(), epoch: entry.epoch, version: version, fonts: !!prefs.fonts, result: res || null };
        return res;
      }, function (err) {
        entry.ok = false;
        throw err;
      });
    });
    state.prefsSync = entry;
    return entry.promise;
  }

  function normalizeError(e) {
    if (e && typeof e === 'object' && (e.code || e.message !== undefined)) {
      var out = {
        code: String(e.code || 'internal'),
        message: String(e.message !== undefined ? e.message : e),
        detail: String(e.detail || e.stack || '')
      };
      if (e.error_title) out.error_title = String(e.error_title);
      if (e.can_continue) out.can_continue = true;
      return out;
    }
    return { code: 'internal', message: String(e == null ? '未知错误' : e), detail: '' };
  }

  function buildWorkerUrl() {
    var u = new URL(cfg.workerUrl, location.href);
    u.searchParams.set('pyodideBase', String(cfg.pyodideBase));
    u.searchParams.set('manifestUrl', String(cfg.manifestUrl));
    if (cfg.buildId && !u.searchParams.get('v')) u.searchParams.set('v', String(cfg.buildId));
    return u.href;
  }

  function coverCanvasApi() {
    var cc = window.HuobanCoverCanvas;
    if (!cc || typeof cc.composeCoverText !== 'function' || typeof cc.measureBatch !== 'function') return null;
    return cc;
  }

  function handleInternalMessage(worker, m) {
    var callId = m.callId;
    var method = String(m.method || '');
    var params = m.params || {};
    function reply(ok, result, error, transfer) {
      var out = { v: 1, internal_result: true, callId: callId, ok: ok };
      if (ok) out.result = result; else out.error = error || { code: 'internal_error', message: '内部调用失败', detail: '' };
      try { worker.postMessage(out, transfer || []); } catch (e) { /* 回包失败由 worker 超时/后续错误承担 */ }
    }
    try {
      var cc = coverCanvasApi();
      if (!cc) throw new Error('封面 Canvas 模块未加载');
      if (method === 'measure_text') {
        reply(true, cc.measureBatch(Array.isArray(params.requests) ? params.requests : []));
        return;
      }
      if (method === 'compose_cover') {
        cc.composeCoverText(params.base_png, params.text_ops || [], params.width, params.height).then(function (out) {
          var bytes = out && out.bytes ? out.bytes : null;
          if (!bytes) { reply(false, null, { code: 'cover_failed', message: 'Canvas 合成没有返回图片' }); return; }
          var buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
          reply(true, { bytes: buf, data_url: out.dataUrl || '' }, null, [buf]);
        }, function (e) {
          reply(false, null, { code: 'cover_failed', message: String((e && (e.message || e)) || e) });
        });
        return;
      }
      reply(false, null, { code: 'unknown_internal', message: '未知内部方法：' + method });
    } catch (e) {
      reply(false, null, { code: 'cover_failed', message: String((e && (e.message || e)) || e) });
    }
  }

  function clearEntryTimer(entry) {
    if (entry && entry.timer) { try { clearTimeout(entry.timer); } catch (e) { /* ignore */ } entry.timer = null; }
  }

  function rejectAllPending(err) {
    var list = [];
    state.pending.forEach(function (entry) { list.push(entry); });
    state.pending.clear();
    for (var i = 0; i < list.length; i++) {
      clearEntryTimer(list[i]);
      try { list[i].reject(err); } catch (e) { /* 调用方的 catch 负责收尾 */ }
    }
  }

  function terminateWorker(reason) {
    var w = state.worker;
    state.worker = null;
    state.readyInfo = null;
    var err = { code: 'worker_terminated', message: String(reason || 'worker 已终止'), detail: '' };
    rejectAllPending(err);
    if (w) { try { w.terminate(); } catch (e) { /* 已退出 */ } }
  }

  function spawnWorker() {
    if (state.worker) return state.worker;
    var first = state.workerEpoch === 0;
    state.workerEpoch += 1;
    if (!first) state.workerRestarts += 1;
    var w = new Worker(buildWorkerUrl(), { type: 'module', name: 'huoban-web-' + state.workerEpoch });
    w.onmessage = function (ev) {
      // 旧 worker 实例（取消/报错重建前的）迟到消息一律忽略，不污染新会话状态。
      if (w !== state.worker) return;
      var m = ev.data || {};
      if (!m || m.v !== 1) return;
      if (m.event) {
        if (m.event === 'internal') {
          handleInternalMessage(w, m);
          return;
        }
        if (m.event === 'ready') {
          state.readyInfo = m.info || null;
        } else if (m.event === 'progress') {
          var stageIdx = (typeof m.stageIndex === 'number' && m.stageIndex >= 0 && m.stageIndex <= 3) ? m.stageIndex : null;
          state.lastProgress = { at: Date.now(), stage: String(m.stage || ''), stageIndex: stageIdx, id: m.id == null ? null : m.id };
          // 当前运行中的作业记下真实阶段（手机档处理中页读 job_poll.stage；桌面端不看也无害）。
          if (stageIdx !== null && state.activeJobId) {
            var aj = state.jobs.get(state.activeJobId);
            if (aj && aj.status === 'running') { aj.stage = stageIdx; aj.stageKey = String(m.stage || ''); }
          }
          try { window.dispatchEvent(new CustomEvent('huoban:progress', { detail: m })); } catch (e) { /* 老环境无 CustomEvent */ }
        } else if (m.event === 'fatal') {
          state.lastError = m.error || null;
        }
        return;
      }
      if (m.id === undefined || m.id === null) return;
      var entry = state.pending.get(m.id);
      if (!entry) return;
      state.pending.delete(m.id);
      clearEntryTimer(entry);
      if (m.ok) entry.resolve(m.result);
      else entry.reject(m.error || { code: 'internal', message: '未知错误', detail: '' });
    };
    w.onerror = function (ev) {
      if (w !== state.worker) return;
      var er = { code: 'worker_error', message: String((ev && ev.message) || 'worker 运行出错'), detail: '' };
      state.lastError = er;
      if (state.worker === w) { state.worker = null; state.readyInfo = null; }
      rejectAllPending(er);
      try { w.terminate(); } catch (e) { /* 已退出 */ }
      try { if (ev && ev.preventDefault) ev.preventDefault(); } catch (e) { /* ignore */ }
    };
    w.onmessageerror = function () {
      if (w !== state.worker) return;
      var er = { code: 'worker_error', message: 'worker 消息无法反序列化', detail: '' };
      state.lastError = er;
      rejectAllPending(er);
    };
    state.worker = w;
    return w;
  }

  function rpcTimeoutFor(method, override) {
    var direct = Number(override);
    if (override !== undefined && override !== null && isFinite(direct) && direct > 0) return direct;
    var per = (cfg.rpcTimeouts && typeof cfg.rpcTimeouts === 'object') ? Number(cfg.rpcTimeouts[method]) : NaN;
    if (isFinite(per) && per > 0) return per;
    var def = Number(cfg.rpcTimeoutMs);
    return (isFinite(def) && def > 0) ? def : 120000;
  }

  function rpc(method, params, transfer, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var w;
      try { w = spawnWorker(); }
      catch (e) { reject({ code: 'worker_start_failed', message: String((e && e.message) || e), detail: '' }); return; }
      var id = ++state.reqSeq;
      var ms = rpcTimeoutFor(method, timeoutMs);
      var entry = { resolve: resolve, reject: reject, method: method, timer: null };
      entry.timer = setTimeout(function () {
        if (!state.pending.has(id)) return;
        state.pending.delete(id);
        entry.timer = null;
        reject({ code: 'rpc_timeout', message: '请求超时：' + method + '（超过 ' + Math.round(ms / 1000) + ' 秒未响应）', detail: 'timeoutMs=' + ms });
      }, ms);
      if (entry.timer && typeof entry.timer.unref === 'function') entry.timer.unref();
      state.pending.set(id, entry);
      try { w.postMessage({ v: 1, id: id, method: method, params: params || {} }, transfer || []); }
      catch (e) {
        clearEntryTimer(entry);
        state.pending.delete(id);
        reject({ code: 'post_failed', message: String((e && e.message) || e), detail: '' });
      }
    });
  }

  function normalizeName(raw) {
    var s = String(raw == null ? '' : raw).replace(/\\/g, '/').split('/').pop() || '';
    s = s.replace(/[\u0000-\u001f<>:"|?*]/g, '_').replace(/^[. ]+|[. ]+$/g, '').trim();
    if (s.length > 180) s = s.slice(0, 180).replace(/[. ]+$/g, '');
    return s || 'book.txt';
  }

  function isBlobLike(x) { return typeof Blob !== 'undefined' && x instanceof Blob; }
  function isBinary(x) { return x instanceof ArrayBuffer || ArrayBuffer.isView(x); }

  // 对齐桌面 gui.api._modified_from：'YYYY-MM-DDTHH:MM:SSZ'（不带毫秒）。
  function modifiedIsoFromMs(lm) {
    if (lm === undefined || lm === null || lm === '') return '';
    var n = Number(lm);
    if (!isFinite(n) || n <= 0) return '';
    try { return new Date(n).toISOString().replace(/\.\d+Z$/, 'Z'); } catch (e) { return ''; }
  }

  var MAX_IDLE_FILE_TOKENS = 8;

  function protectedFileTokens() {
    var keep = new Set();
    state.jobs.forEach(function (j) {
      if (j && j.fileToken && (j.status === 'running' || j.sessionId)) keep.add(j.fileToken);
    });
    return keep;
  }

  function pruneFileCache(extraKeep) {
    var keep = protectedFileTokens();
    if (extraKeep) keep.add(extraKeep);
    var idle = [];
    state.files.forEach(function (rec, token) { if (!keep.has(token)) idle.push(token); });
    // Map 保持插入序：保留最近 MAX_IDLE_FILE_TOKENS 个空闲令牌，其余旧字节释放。
    var overflow = idle.length - MAX_IDLE_FILE_TOKENS;
    for (var i = 0; i < overflow; i++) state.files.delete(idle[i]);
  }

  function registerFile(data, opts) {
    if (typeof opts === 'string') opts = { name: opts };
    opts = opts || {};
    if (!isBlobLike(data) && !isBinary(data)) {
      throw new TypeError('registerFile 需要 Blob/File/ArrayBuffer/TypedArray');
    }
    var name = normalizeName(opts.name || (data && data.name) || 'book.txt');
    var lm = (opts.lastModified !== undefined && opts.lastModified !== null) ? opts.lastModified : (data && data.lastModified);
    // 令牌带原文件名（web:序号/文件名）：ui.html 的 bookNameOf(path) 按最后一个斜杠
    // 取基名去扩展名，欢迎屏/忙碌屏能直接显示书名而不是 web:1 这种内部号。
    var token = 'web:' + (++state.fileSeq) + '/' + name;
    state.files.set(token, { data: data, name: name, source: String(opts.source || ''), modified: modifiedIsoFromMs(lm) });
    pruneFileCache(token);
    return token;
  }

  function resolveInput(input, options) {
    options = options || {};
    var rec = null;
    if (typeof input === 'string') {
      rec = state.files.get(input);
      if (!rec) return { error: '文件令牌不存在或已失效：' + input, error_code: 'unknown_file' };
    } else if (isBlobLike(input) || isBinary(input)) {
      rec = { data: input, name: normalizeName((input && input.name) || 'book.txt'), source: '', modified: modifiedIsoFromMs(input && input.lastModified) };
    } else if (input && typeof input === 'object' && (input.bytes !== undefined || input.buffer !== undefined)) {
      var data = input.bytes !== undefined ? input.bytes : input.buffer;
      if (!isBlobLike(data) && !isBinary(data)) return { error: '输入对象里的 bytes 不是二进制数据', error_code: 'bad_request' };
      rec = { data: data, name: normalizeName(input.name || 'book.txt'), source: String(input.source || ''), modified: modifiedIsoFromMs(input.lastModified) };
    } else {
      return { error: '缺少输入文件（需要文件令牌、Blob/File、ArrayBuffer 或 {bytes,name}）', error_code: 'bad_request' };
    }
    var name = normalizeName(options.name || rec.name || 'book.txt');
    var source = String(options.source || rec.source || ('/books/' + name));
    return { rec: rec, name: name, source: source, modified: rec.modified || '', expectedSha256: String(options.expectedSha256 || '') };
  }

  async function inputBytes(rec) {
    var d = rec.data;
    if (isBlobLike(d)) return await d.arrayBuffer();
    if (d instanceof ArrayBuffer) return d.slice(0);
    if (ArrayBuffer.isView(d)) return d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength);
    throw { code: 'bad_request', message: '输入不是可读的二进制数据', detail: '' };
  }

  function newJob(kind) {
    var id = 'j' + (++state.jobSeq);
    var jobStage = kind === 'build' ? 3 : ((kind === 'import' || kind === 'adjust' || kind === 'force') ? 0 : null);
    var job = {
      id: id, kind: kind, status: 'running', createdAt: new Date().toISOString(),
      sessionId: null, fileToken: null, modified: '', payload: null, error: null, error_title: '', error_detail: '',
      error_code: '', can_continue: false, cancelled: false,
      stage: jobStage, stageKey: jobStage === 3 ? 'build' : (jobStage === 0 ? 'read' : '')
    };
    state.jobs.set(id, job);
    state.activeJobId = id;
    return job;
  }

  function noActiveJobError() {
    return { error: '还有一个任务正在运行，请等它结束或先取消', error_title: '还有一个任务在运行', error_detail: '', can_continue: false, error_code: 'busy' };
  }

  function runJob(job, fn) {
    job._t0 = performance.now();
    (async function () {
      try {
        var res = await fn(job);
        if (job.status !== 'running') return;
        if (res && res.job_id === undefined) res.job_id = job.id;
        job.payload = res;
        job.status = 'done';
      } catch (e) {
        if (job.status !== 'running') return;
        var er = normalizeError(e);
        job.status = 'error';
        job.error_code = er.code;
        job.error = er.message || (job.kind === 'build' ? '打包失败' : '清洗失败');
        job.error_title = er.error_title || (job.kind === 'build' ? '打包失败' : '清洗失败');
        job.error_detail = er.detail || '';
        job.can_continue = !!er.can_continue;
      } finally {
        if (state.activeJobId === job.id) state.activeJobId = null;
      }
    })();
  }

  function sessionFromJob(jobId) {
    var job = state.jobs.get(String(jobId));
    if (!job) return { error: '这次会话已经不在了，请重新拖一次文件' };
    if (!job.sessionId) return { error: '这次会话已经不在了，请重新拖一次文件' };
    return { job: job, sessionId: job.sessionId };
  }

  function resolveBuildSession(jobId) {
    var r = sessionFromJob(jobId);
    if (r.error) return { error: r.error, error_code: 'no_session' };
    if (r.job.status === 'running') return { error: '清洗还没完成，稍等一下', error_code: 'no_session' };
    if (r.job.status !== 'done') return { error: '这次导入没有成功，不能打包', error_code: 'no_session' };
    return { sessionId: r.sessionId, job: r.job };
  }

  var api = {};

  api.info = function () {
    return rpc('info', {}).then(function (res) {
      return Object.assign({}, res, {
        web: true,
        phase: cfg.phase,
        modifiedDefault: cfg.modifiedDefault,
        workerEpoch: state.workerEpoch,
        workerRestarts: state.workerRestarts,
        capabilities: cloneCapabilities()
      });
    }).catch(function (e) {
      var er = normalizeError(e);
      return { error: er.message, error_title: '引擎还没准备好', error_detail: er.detail, error_code: er.code };
    });
  };
  api.prefs_load = function () {
    var cur = state.prefs || copyPrefs(WEB_PREFS_DEFAULTS);
    var next = cur;
    try {
      var raw = window.localStorage.getItem(PREFS_KEY);
      if (raw) {
        var data = JSON.parse(raw);
        if (data && typeof data === 'object' && !Array.isArray(data)) next = cleanPrefs(data, WEB_PREFS_DEFAULTS);
      }
    } catch (e) { /* 读不到时沿用本次运行已有的值（存储不可用不把偏好弄停） */ }
    var changed = next.fonts !== cur.fonts || next.format !== cur.format || next.theme !== cur.theme;
    state.prefs = next;
    if (changed) {
      state.prefsVersion += 1;
      if (next.fonts !== cur.fonts && state.worker) {
        try { ensureWorkerPrefs().catch(function () { /* 复核前会再次同步并报明确错误 */ }); } catch (eKick) { /* ignore */ }
      }
    }
    return Promise.resolve({ prefs: copyPrefs(next) });
  };

  api.prefs_save = function (patch) {
    var cur = state.prefs || copyPrefs(WEB_PREFS_DEFAULTS);
    var changes = (patch && typeof patch === 'object' && !Array.isArray(patch)) ? patch : {};
    // 只认网页端三项（format 三档 / theme 三态 / fonts 布尔）；outdir、delete_source 等不读也不存。
    var next = cleanPrefs(changes, cur);
    var ok = false;
    try {
      window.localStorage.setItem(PREFS_KEY, JSON.stringify(next));
      ok = true;
    } catch (e) { ok = false; }
    var changed = next.fonts !== cur.fonts || next.format !== cur.format || next.theme !== cur.theme;
    state.prefs = next;
    if (changed) {
      state.prefsVersion += 1;
      // 改字体开关时立刻把新值同步给 worker（不等下一次复核）；其余键只影响主线程。
      if (next.fonts !== cur.fonts) {
        try { ensureWorkerPrefs().catch(function () { /* 复核前会再次同步并报明确错误 */ }); } catch (eKick) { /* ignore */ }
      }
    }
    return Promise.resolve({ ok: ok, prefs: copyPrefs(next) });
  };

  // 桌面 app_info 的字段（版本/上限/主题/AZW3 勾）。
  // 构建注入了关于页静态数据时直接在主线程算好返回（不启动 worker）；
  // 没有注入的旧环境才退回 worker RPC，并上网页端三项偏好与能力表。
  api.app_info = function () {
    var prefs = copyPrefs(state.prefs || copyPrefs(WEB_PREFS_DEFAULTS));
    if (STATIC_ABOUT) {
      var tick = STATIC_ABOUT.azw3Ticks[prefs.format] || { checked: false, locked: false };
      return Promise.resolve({
        version: STATIC_ABOUT.version,
        max_input_mb: STATIC_ABOUT.maxInputMb,
        theme: prefs.theme,
        azw3: !!STATIC_ABOUT.azw3,
        azw3_tick: { checked: !!tick.checked, locked: !!tick.locked },
        prefs: prefs,
        web: true,
        phase: cfg.phase,
        capabilities: cloneCapabilities()
      });
    }
    return rpc('app_info', { prefs: prefs }).then(function (res) {
      return Object.assign({}, res, {
        prefs: prefs,
        web: true,
        phase: cfg.phase,
        capabilities: cloneCapabilities()
      });
    }).catch(function (e) {
      var er = normalizeError(e);
      return {
        version: '', theme: prefs.theme, prefs: prefs,
        web: true, phase: cfg.phase, capabilities: cloneCapabilities(),
        error: er.message, error_code: er.code
      };
    });
  };

  function ensureAboutLinks() {
    if (state.aboutLinks) return Promise.resolve(state.aboutLinks);
    if (STATIC_ABOUT) {
      state.aboutLinks = normalizeAboutLinks(STATIC_ABOUT.links);
      return Promise.resolve(state.aboutLinks);
    }
    if (!state.aboutLinksPromise) {
      state.aboutLinksPromise = rpc('about_links', {}).then(function (res) {
        var l = res && res.links;
        if (!l || !l.xiaohongshu || !l.github || !l.ifdian) {
          throw { code: 'about_links_failed', message: '关于页地址取不到', detail: '' };
        }
        state.aboutLinks = {
          xiaohongshu: String(l.xiaohongshu),
          github: String(l.github),
          ifdian: String(l.ifdian)
        };
        return state.aboutLinks;
      }).catch(function (e) {
        state.aboutLinksPromise = null;
        throw e;
      });
    }
    return state.aboutLinksPromise;
  }

  api.about_links = function () {
    return ensureAboutLinks().then(function (l) {
      return { links: { xiaohongshu: l.xiaohongshu, github: l.github, ifdian: l.ifdian } };
    }).catch(function (e) {
      var er = normalizeError(e);
      return { error: er.message || '关于页地址取不到' };
    });
  };

  function openWhitelisted(target, links) {
    var allowed = [links.xiaohongshu, links.github, links.ifdian];
    if (allowed.indexOf(target) < 0) return { error: '这个地址不在活板的放行清单里，没有打开' };
    try {
      // 与桌面 open_url 同一条白名单；网页端用新标签打开并加 noopener。
      window.open(target, '_blank', 'noopener');
    } catch (e) {
      return { error: '没能打开浏览器：' + String((e && e.message) || e) };
    }
    return { ok: true };
  }

  api.open_url = function (url) {
    var target = String(url == null ? '' : url).trim();
    if (!target) return Promise.resolve({ error: '没有给出要打开的地址' });
    if (state.aboutLinks) return Promise.resolve(openWhitelisted(target, state.aboutLinks));
    // 白名单缓存已到（界面启动时调过 about_links）才会在用户手势的同一栈里 window.open；
    // 这里兜底：先取白名单再开（浏览器若视为非手势而拦截弹窗，只能由用户再点一次）。
    return ensureAboutLinks().then(function (links) {
      return openWhitelisted(target, links);
    }).catch(function (e) {
      var er = normalizeError(e);
      return { error: '没能打开浏览器：' + (er.message || '未知错误') };
    });
  };

  async function sha256Hex(buf) {
    try {
      var d = await crypto.subtle.digest('SHA-256', buf);
      return Array.from(new Uint8Array(d)).map(function (b) { return b.toString(16).padStart(2, '0'); }).join('');
    } catch (e) { return ''; }
  }

  // 选书：真实 <input type=file accept=".txt,.text,.epub">（插进 document.body、change 读字节注册令牌）。
  // 返回与桌面 pick_file 同形：{paths:[令牌]}；取消 {paths:[]}；读不了 {paths:[], error}。
  // 令牌可直接交给 import_file（startImport(paths[0]) 的既有流程）。
  api.pick_file = function () {
    return new Promise(function (resolve) {
      var body = document.body || document.documentElement;
      if (!body) { resolve({ paths: [], error: '页面还没准备好，稍等一下再点' }); return; }
      var input;
      try { input = document.createElement('input'); }
      catch (e) { resolve({ paths: [], error: '打不开文件选择框' }); return; }
      input.type = 'file';
      input.accept = '.txt,.text,.epub';
      input.id = 'huoban-web-file-input';
      input.setAttribute('data-huoban-web', 'pick-file');
      input.style.position = 'fixed';
      input.style.left = '-9999px';
      input.style.top = '0';
      input.style.width = '1px';
      input.style.height = '1px';
      input.style.opacity = '0';
      var settled = false;
      var blurred = false;
      function onBlur() { blurred = true; }
      function finish(res) {
        if (settled) return;
        settled = true;
        window.removeEventListener('focus', onFocus);
        window.removeEventListener('blur', onBlur);
        try { input.remove(); } catch (e) { /* 老内核没有 remove */ }
        resolve(res);
      }
      function onFocus() {
        // iOS / 旧内核不派发 cancel：只有真的离开过窗口（文件框打开会 blur）再回焦、
        // 且 400ms 后 files 仍为空，才当取消（不能把页面自身回焦误判成取消）。
        if (!blurred) return;
        setTimeout(function () {
          if (settled) return;
          if (!input.files || !input.files.length) finish({ paths: [] });
        }, 400);
      }
      input.addEventListener('change', function () {
        var file = input.files && input.files[0];
        if (!file) { finish({ paths: [] }); return; }
        (async function () {
          try {
            var buf = await file.arrayBuffer();
            var name = normalizeName(file.name || 'book.txt');
            var token = registerFile(buf, { name: name, lastModified: file.lastModified });
            var sha = await sha256Hex(buf);
            var out = { paths: [token], token: token, name: name, bytes: buf.byteLength };
            if (sha) out.sha256 = sha;
            finish(out);
          } catch (e) {
            finish({ paths: [], error: '没能读取选中的文件：' + String((e && e.message) || e) });
          }
        })();
      });
      input.addEventListener('cancel', function () { finish({ paths: [] }); });
      window.addEventListener('focus', onFocus);
      window.addEventListener('blur', onBlur);
      body.appendChild(input);
      try { input.click(); }
      catch (e) { finish({ paths: [], error: '打不开文件选择框：' + String((e && e.message) || e) }); }
    });
  };

  // 下载：把打包作业的某个产物（缺省主产物）用 Blob + 隐藏 a[download] 在用户手势里触发。
  // jobId 是 build 返回的作业号；options.kind = 'epub'|'azw3'，或 options.filename 指定产物名。
  api.download = function (jobId, options) {
    options = options || {};
    var job = state.jobs.get(String(jobId));
    if (!job) return Promise.resolve({ ok: false, error: '任务不存在（可能是页面刷新过）' });
    if (job.kind !== 'build') return Promise.resolve({ ok: false, error: '只有打包好的任务可以下载' });
    if (job.status === 'running') return Promise.resolve({ ok: false, error: '打包还没完成，稍等一下' });
    if (job.status !== 'done') return Promise.resolve({ ok: false, error: job.error || '这次打包没有成功' });
    var payload = job.payload || {};
    var products = Array.isArray(payload.products) ? payload.products : (payload.product ? [payload.product] : []);
    if (!products.length) return Promise.resolve({ ok: false, error: '这次任务没有可下载的产物' });
    var pick = null;
    var i;
    if (options.filename || options.name) {
      var wantName = String(options.filename || options.name);
      for (i = 0; i < products.length; i++) {
        if (products[i] && products[i].filename === wantName) { pick = products[i]; break; }
      }
    } else if (options.kind) {
      var wantKind = String(options.kind).toLowerCase();
      for (i = 0; i < products.length; i++) {
        if (products[i] && String(products[i].kind).toLowerCase() === wantKind) { pick = products[i]; break; }
      }
    } else {
      pick = payload.product || products[0];
    }
    if (!pick) return Promise.resolve({ ok: false, error: '没有找到要下载的产物' });
    var data = pick.data;
    var view = null;
    if (data instanceof ArrayBuffer) view = new Uint8Array(data);
    else if (ArrayBuffer.isView(data)) view = new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
    if (!view || !view.byteLength) return Promise.resolve({ ok: false, error: '产物数据已经不在了，请重新付梓' });
    var defName = pick.kind === 'azw3' ? 'book.azw3' : (pick.kind === 'epub' ? 'book.epub' : 'book.bin');
    var filename = normalizeName(pick.filename || defName);
    var mime = String(pick.mime || (pick.kind === 'azw3' ? 'application/vnd.amazon.mobi8-ebook' : (pick.kind === 'epub' ? 'application/epub+zip' : 'application/octet-stream')));
    var blob;
    try { blob = new Blob([view], { type: mime }); }
    catch (e) { return Promise.resolve({ ok: false, error: '下载准备失败：' + String((e && e.message) || e) }); }
    var url;
    try { url = URL.createObjectURL(blob); }
    catch (e) { return Promise.resolve({ ok: false, error: '下载准备失败：' + String((e && e.message) || e) }); }
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.rel = 'noopener';
    a.style.display = 'none';
    (document.body || document.documentElement).appendChild(a);
    try { a.click(); }
    catch (e) {
      try { a.remove(); } catch (e2) { /* ignore */ }
      try { URL.revokeObjectURL(url); } catch (e3) { /* ignore */ }
      return Promise.resolve({ ok: false, error: '下载没有启动：' + String((e && e.message) || e) });
    }
    setTimeout(function () {
      try { a.remove(); } catch (e4) { /* ignore */ }
      try { URL.revokeObjectURL(url); } catch (e5) { /* ignore */ }
    }, 30000);
    return Promise.resolve({
      ok: true, job_id: job.id, kind: pick.kind, filename: filename,
      bytes: view.byteLength, sha256: String(pick.sha256 || ''), mime: mime
    });
  };

  api.import_file = function (input, options) {
    options = options || {};
    if (state.activeJobId) return Promise.resolve(noActiveJobError());
    var pre = resolveInput(input, options);
    if (pre.error) return Promise.resolve({ error: pre.error, error_code: pre.error_code || 'bad_request' });
    var job = newJob('import');
    var sid = 's' + (++state.sessionSeq);
    job.sessionId = sid; // 失败(如整本糊行)后 force_import 仍能找回同一会话
    job.fileToken = (typeof input === 'string') ? input : null;
    job.modified = pre.modified || '';
    runJob(job, async function (jobRef) {
      var bytes = await inputBytes(pre.rec);
      var params = { name: pre.name, source: pre.source, bytes: bytes, sessionId: sid };
      if (pre.expectedSha256) params.expectedSha256 = pre.expectedSha256;
      var res = await rpc('import_file', params, [bytes]);
      if (jobRef.status !== 'running') return res;
      res.sessionId = res.sessionId || sid;
      res.job_id = jobRef.id;
      res.timings = res.timings || {};
      res.timings.wall_ms = +(performance.now() - jobRef._t0).toFixed(1);
      return res;
    });
    return Promise.resolve({ job_id: job.id });
  };

  api.build = function (jobId, options) {
    options = options || {};
    if (state.activeJobId) return Promise.resolve(noActiveJobError());
    var sess = resolveBuildSession(jobId);
    if (sess.error) return Promise.resolve({ error: sess.error, error_title: '无法打包', error_detail: '', error_code: sess.error_code || 'no_session', can_continue: false });
    var rawFmt = options.format;
    var fmt;
    if (rawFmt !== undefined && rawFmt !== null && rawFmt !== '') {
      var prefFmt = String(rawFmt).trim().toLowerCase();
      if (['epub', 'epub+azw3', 'azw3'].indexOf(prefFmt) < 0) return Promise.resolve({ error: '不支持的输出格式：' + rawFmt + '（只接受 epub / epub+azw3 / azw3）', error_title: '无法打包', error_detail: '', error_code: 'unsupported', can_continue: false });
      // 与 gui/prefs.py outputs_for 同口径：format 是偏好页那一档，azw3 是 ④ 页的勾。
      // 仅 AZW3 档固定只出 AZW3（勾锁死）；其它档看勾：没给勾时按偏好档自带
      // （epub+azw3 默认勾、epub 默认不勾），保持 1C/1D 自检的旧调用兼容。
      var azw3Checked = (options.azw3 === undefined || options.azw3 === null) ? (prefFmt === 'epub+azw3') : !!options.azw3;
      fmt = prefFmt === 'azw3' ? 'azw3' : (azw3Checked ? 'epub+azw3' : 'epub');
    } else {
      fmt = options.azw3 === true ? 'epub+azw3' : 'epub';
    }
    var coverMode = options.cover_mode !== undefined ? options.cover_mode : options.coverMode;
    var coverLook = options.cover_look !== undefined ? options.cover_look : options.coverLook;
    if (coverMode !== undefined && coverMode !== null && coverMode !== '' && ['auto', 'image', 'source'].indexOf(String(coverMode)) < 0) {
      return Promise.resolve({ error: '不支持的封面模式：' + coverMode, error_title: '无法打包', error_detail: '', error_code: 'unsupported', can_continue: false });
    }
    var modified = options.modified || (sess.job && sess.job.modified) || cfg.modifiedDefault;
    var job = newJob('build');
    job.sessionId = sess.sessionId;
    job.modified = modified;
    var rpcParams = { sessionId: sess.sessionId, modified: modified, fonts: !!options.fonts, format: fmt };
    ['title', 'author', 'language'].forEach(function (k) { if (options[k] !== undefined) rpcParams[k] = options[k]; });
    if (coverMode !== undefined && coverMode !== null && coverMode !== '') rpcParams.coverMode = String(coverMode);
    if (coverLook !== undefined && coverLook !== null) rpcParams.coverLook = coverLook;
    if (options.azw3 !== undefined) rpcParams.azw3 = !!options.azw3;
    runJob(job, async function (jobRef) {
      var res = await rpc('build', rpcParams);
      if (jobRef.status !== 'running') return res;
      res.job_id = jobRef.id;
      res.timings = res.timings || {};
      res.timings.wall_ms = +(performance.now() - jobRef._t0).toFixed(1);
      return res;
    });
    return Promise.resolve({ job_id: job.id });
  };
  api.build_epub = api.build;

  function pickImageFile() {
    return new Promise(function (resolve) {
      var input;
      try { input = document.createElement('input'); } catch (e) { resolve(null); return; }
      input.type = 'file';
      input.accept = 'image/*';
      input.id = 'huoban-web-cover-input';
      input.setAttribute('data-huoban-web', 'pick-cover');
      input.style.position = 'fixed';
      input.style.left = '-9999px';
      input.style.top = '0';
      document.body.appendChild(input);
      var settled = false;
      function finish(file) {
        if (settled) return;
        settled = true;
        try { input.remove(); } catch (e) { /* ignore */ }
        resolve(file || null);
      }
      input.addEventListener('change', function () { finish(input.files && input.files[0] ? input.files[0] : null); });
      input.addEventListener('cancel', function () { finish(null); });
      try { input.click(); } catch (e) { finish(null); }
    });
  }

  api.preview_cover = function (jobId, opts) {
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ error: r.error });
    var baseOpts = opts || {};
    var sessionId = r.sessionId;
    function getPlan(o) {
      return rpc('preview_cover', { sessionId: sessionId, opts: o }).then(function (res) {
        return res || { error: '封面没画出来' };
      });
    }
    return getPlan(baseOpts).then(function (res) {
      if (!res || res.error) return res;
      if (!res.base_png || !Array.isArray(res.text_ops)) return res;
      var cc = coverCanvasApi();
      if (!cc) return { error: '封面 Canvas 模块未加载' };
      var step = Promise.resolve(res);
      if (Array.isArray(res.pending_metrics) && res.pending_metrics.length) {
        step = step.then(function (plan) {
          return new Promise(function (resolve) {
            try {
              var widths = cc.measureBatch(plan.pending_metrics);
              var pairs = [];
              for (var i = 0; i < widths.length; i++) pairs.push([plan.pending_metrics[i], widths[i]]);
              var nextOpts = Object.assign({}, baseOpts, { measurements: pairs });
              getPlan(nextOpts).then(function (res2) {
                resolve(res2 && !res2.error && res2.base_png ? res2 : plan);
              }, function () { resolve(plan); });
            } catch (e) { resolve(plan); }
          });
        });
      }
      return step.then(function (plan) {
        if (!plan.base_png || !Array.isArray(plan.text_ops)) return plan;
        return cc.composeCoverText(plan.base_png, plan.text_ops, plan.width || 600, plan.height || 800).then(function (out) {
          var result = Object.assign({}, plan, { data_url: out.dataUrl || '' });
          delete result.base_png;
          delete result.pending_metrics;
          return result;
        });
      });
    }).catch(function (e) {
      var er = normalizeError(e);
      return { error: er.message || '封面没画出来', error_detail: er.detail || '' };
    });
  };

  api.pick_cover = function (jobId, input) {
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ error: r.error });
    var sessionId = r.sessionId;
    return (async function () {
      var rec = null;
      if (input === undefined || input === null) {
        var file = await pickImageFile();
        if (!file) return { cancelled: true };
        rec = { data: file, name: normalizeName(file.name || 'cover_image') };
      } else if (typeof input === 'string') {
        rec = state.files.get(input);
        if (!rec) return { error: '文件令牌不存在或已失效：' + input };
      } else if (isBlobLike(input) || isBinary(input)) {
        rec = { data: input, name: normalizeName((input && input.name) || 'cover_image') };
      } else if (input && typeof input === 'object' && (input.bytes !== undefined || input.buffer !== undefined)) {
        var data = input.bytes !== undefined ? input.bytes : input.buffer;
        if (!isBlobLike(data) && !isBinary(data)) return { error: '封面输入对象里的 bytes 不是二进制数据' };
        rec = { data: data, name: normalizeName(input.name || 'cover_image') };
      } else {
        return { error: '封面输入无效（需要图片令牌、Blob/File、ArrayBuffer 或 {bytes,name}）' };
      }
      var name = normalizeName(rec.name || 'cover_image');
      try {
        var bytes = await inputBytes(rec);
        var res = await rpc('pick_cover', { sessionId: sessionId, bytes: bytes, name: name }, [bytes]);
        return res || {};
      } catch (e) {
        var er = normalizeError(e);
        return { error: er.message || '封面处理失败', error_detail: er.detail || '' };
      }
    })().catch(function (e) {
      var er = normalizeError(e);
      return { error: er.message || '封面处理失败', error_detail: er.detail || '' };
    });
  };

  function releaseSessionCaches(sessionId) {
    var tokens = new Set();
    state.jobs.forEach(function (j) {
      if (!j || j.sessionId !== sessionId) return;
      if (j.fileToken) tokens.add(j.fileToken);
      // 只释放已完成构建产物里的大 ArrayBuffer，保留 job 元信息与 payload 摘要字段，
      // 避免仍在轮询/查询 job_poll 的前端拿到 unknown_job 或 render(null) 崩溃。
      if (j.kind === 'build' && j.status !== 'running' && j.payload) {
        var pl = j.payload;
        if (pl.product) pl.product.data = null;
        if (Array.isArray(pl.products)) pl.products.forEach(function (p) { if (p) p.data = null; });
      }
    });
    tokens.forEach(function (t) {
      var stillUsed = false;
      state.jobs.forEach(function (j) { if (j && j.status === 'running' && j.fileToken === t) stillUsed = true; });
      if (!stillUsed) state.files.delete(t);
    });
  }

  api.discard = function (jobId) {
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ ok: false, error: r.error });
    var sessionId = r.sessionId;
    return rpc('discard_session', { sessionId: sessionId }).then(function (res) {
      if (!res || res.ok !== false) releaseSessionCaches(sessionId);
      return res || { ok: true };
    }).catch(function (e) {
      var er = normalizeError(e);
      return { ok: false, error: er.message || '会话清理失败' };
    });
  };

  api.apply_adjust = function (jobId, adjust) {
    if (state.activeJobId) return Promise.resolve({ job_id: '', error: '这本书正在处理，请等它完成' });
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ job_id: '', error: r.error });
    if (adjust !== undefined && adjust !== null && (typeof adjust !== 'object' || Array.isArray(adjust))) {
      return Promise.resolve({ job_id: '', error: '调整必须是 JSON 对象' });
    }
    var sessionId = r.sessionId;
    var sentAdjust = adjust === undefined ? null : adjust;
    return rpc('validate_adjust', { sessionId: sessionId, adjust: sentAdjust }).then(function (v) {
      if (!v || v.valid !== true) return { job_id: '', error: (v && v.error) || '人工调整有问题' };
      if (state.activeJobId) return { job_id: '', error: '这本书正在处理，请等它完成' };
      var job = newJob('adjust');
      job.sessionId = sessionId;
      job.modified = r.job.modified || '';
      job.fileToken = r.job.fileToken || null;
      runJob(job, async function (jobRef) {
        var res = await rpc('apply_adjust', { sessionId: sessionId, adjust: sentAdjust });
        if (jobRef.status !== 'running') return res;
        res.sessionId = res.sessionId || sessionId;
        res.job_id = jobRef.id;
        res.timings = res.timings || {};
        res.timings.wall_ms = +(performance.now() - jobRef._t0).toFixed(1);
        return res;
      });
      return { job_id: job.id };
    }).catch(function (e) {
      var er = normalizeError(e);
      return { job_id: '', error: er.message || '人工调整有问题', error_detail: er.detail || '' };
    });
  };

  api.force_import = function (jobId) {
    if (state.activeJobId) return Promise.resolve({ job_id: '', error: '这本书正在处理，请等它完成' });
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ job_id: '', error: r.error });
    var sessionId = r.sessionId;
    var job = newJob('force');
    job.sessionId = sessionId;
    job.modified = r.job.modified || '';
    job.fileToken = r.job.fileToken || null;
    runJob(job, async function (jobRef) {
      var res = await rpc('force_import', { sessionId: sessionId });
      if (jobRef.status !== 'running') return res;
      res.sessionId = res.sessionId || sessionId;
      res.job_id = jobRef.id;
      res.timings = res.timings || {};
      res.timings.wall_ms = +(performance.now() - jobRef._t0).toFixed(1);
      return res;
    });
    return Promise.resolve({ job_id: job.id });
  };

  function reviewCall(method, jobId, rest) {
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ error: r.error });
    var params = { sessionId: r.sessionId };
    if (rest) Object.assign(params, rest);
    // 阶段 2B：复核前先确保 worker 的网页偏好（fonts）已同步；字体母版拉取失败时
    // ensureWorkerPrefs 会 reject，这里统一转成含 error 的对象（不静默退回 4 类）。
    return ensureWorkerPrefs().then(function () {
      return rpc(method, params);
    }).then(function (res) { return res; }).catch(function (e) {
      var er = normalizeError(e);
      return { error: er.message || '复核数据取不到', error_detail: er.detail || '' };
    });
  }

  api.review = function (jobId) { return reviewCall('review', jobId, null); };
  api.review_more = function (jobId, key, offset, count) {
    return reviewCall('review_more', jobId, { key: String(key == null ? '' : key), offset: offset == null ? 0 : offset, count: count == null ? 40 : count });
  };
  api.review_detail = function (jobId, key, index) {
    return reviewCall('review_detail', jobId, { key: String(key == null ? '' : key), index: index == null ? 0 : index });
  };

  api.job_poll = function (jobId) {
    var job = state.jobs.get(String(jobId));
    if (!job) {
      return Promise.resolve({ error: '任务不存在（可能是界面重启了）', error_title: '任务不存在', error_detail: '', can_continue: false, error_code: 'unknown_job', unknown_job: true });
    }
    var st = (typeof job.stage === 'number') ? job.stage : null;
    if (job.status === 'running') return Promise.resolve({ state: 'running', job_id: job.id, done: false, stage: st, stage_key: job.stageKey || '' });
    if (job.status === 'done') return Promise.resolve({ state: 'done', job_id: job.id, done: true, payload: job.payload, stage: st, stage_key: job.stageKey || '' });
    return Promise.resolve({
      state: job.status, job_id: job.id, done: false, stage: st, stage_key: job.stageKey || '',
      error: job.error || '出错了', error_title: job.error_title || '出错了', error_detail: job.error_detail || '',
      error_code: job.error_code || '', can_continue: !!job.can_continue, cancelled: !!job.cancelled
    });
  };

  api.cancel = function (jobId) {
    var job = state.jobs.get(String(jobId));
    if (!job) return Promise.resolve({ ok: false, error: '任务不存在' });
    if (job.status !== 'running') return Promise.resolve({ ok: false, error: '任务已结束，不能取消' });
    job.status = 'cancelled';
    job.cancelled = true;
    job.error = '已取消';
    job.error_title = '已取消';
    job.error_detail = '';
    job.error_code = 'cancelled';
    job.can_continue = false;
    if (state.activeJobId === job.id) state.activeJobId = null;
    var hadWorker = !!state.worker;
    terminateWorker('任务已取消');
    return Promise.resolve({ ok: true, cancelled: true, job_id: job.id, worker_terminated: hadWorker });
  };

  // 拖放桥（阶段 1E）：window 捕获阶段读取 dataTransfer.files[0]（只接第一个，与桌面
  // gui/app.py 的 _dropped_paths 口径一致），读字节注册令牌，再调 ui.html 现有的
  // window.__onDropPath(令牌) 进入导入流程（五色墨迎宾由 ui.html 自己的 dragenter/dragover 驱动）。
  function installDropBridge() {
    if (typeof window === 'undefined' || !window.addEventListener) return;
    window.addEventListener('dragover', function (ev) {
      var dt = ev && ev.dataTransfer;
      if (!dt) return;
      var hasFiles = false;
      try {
        hasFiles = !!(dt.files && dt.files.length) ||
          !!(dt.types && Array.prototype.indexOf.call(dt.types, 'Files') >= 0);
      } catch (e) { hasFiles = false; }
      if (!hasFiles) return;
      if (ev.preventDefault) ev.preventDefault();
      try { dt.dropEffect = 'copy'; } catch (e2) { /* ignore */ }
    }, true);
    window.addEventListener('drop', function (ev) {
      var dt = ev && ev.dataTransfer;
      if (!dt || !dt.files || !dt.files.length) return;
      if (ev.preventDefault) ev.preventDefault();
      var file = dt.files[0];
      (async function () {
        try {
          var buf = await file.arrayBuffer();
          var token = registerFile(buf, { name: normalizeName(file.name || 'book.txt'), lastModified: file.lastModified });
          var cb = window.__onDropPath;
          if (typeof cb === 'function') {
            try { cb(token); } catch (eCb) { state.lastError = normalizeError(eCb); }
          } else {
            state.pendingDrops.push(token);
          }
        } catch (e) { state.lastError = normalizeError(e); }
      })();
    }, true);
  }

  function getStatus() {
    var jobs = [];
    state.jobs.forEach(function (j) { jobs.push({ id: j.id, kind: j.kind, status: j.status, sessionId: j.sessionId }); });
    return {
      version: '1f',
      config: { workerUrl: cfg.workerUrl, pyodideBase: cfg.pyodideBase, manifestUrl: cfg.manifestUrl, buildId: cfg.buildId || '', modifiedDefault: cfg.modifiedDefault },
      workerEpoch: state.workerEpoch,
      workerRestarts: state.workerRestarts,
      hasWorker: !!state.worker,
      activeJobId: state.activeJobId,
      pendingCount: state.pending.size,
      fileCount: state.files.size,
      readyInfo: state.readyInfo,
      lastProgress: state.lastProgress,
      lastError: state.lastError,
      prefs: copyPrefs(state.prefs),
      prefsVersion: state.prefsVersion,
      prefsSynced: !!(state.worker && state.prefsSync.promise && state.prefsSync.ok === true && state.prefsSync.epoch === state.workerEpoch && state.prefsSync.version === state.prefsVersion),
      lastPrefsSync: state.lastPrefsSync,
      aboutLinksLoaded: !!state.aboutLinks,
      pendingDrops: state.pendingDrops.slice(),
      jobs: jobs
    };
  }

  window.HuobanWeb = {
    version: '1f',
    config: cfg,
    capabilities: cloneCapabilities(),
    registerFile: registerFile,
    getStatus: getStatus,
    api: api
  };
  window.pywebview = window.pywebview || {};
  window.pywebview.api = api;

  installDropBridge();

  // 进入网页后在后台预热引擎：先让关于页/首屏的本地数据回答完，再异步建 worker
  // 装载 Pyodide 与模块；预热失败不挡界面，真正导入时仍会照常重建并重试。
  var warmupStarted = false;
  function warmupEngine() {
    if (warmupStarted || state.worker) return;
    warmupStarted = true;
    try {
      rpc('info', {}).then(function () { /* 引擎已在后台就绪 */ }, function () { /* 导入时再试 */ });
    } catch (e) { /* ignore */ }
  }

  function announceReady() {
    try { window.dispatchEvent(new Event('pywebviewready')); } catch (e) { /* 老环境无 Event 构造器 */ }
    setTimeout(warmupEngine, 0);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { setTimeout(announceReady, 0); });
  else setTimeout(announceReady, 0);
})();
