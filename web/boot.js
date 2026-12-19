/* 活板网页版主线程兼容桥（阶段 1A）。
   - 提供 window.pywebview.api（Promise）：info / app_info / import_file / build / job_poll / cancel；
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
    phase: '1c'
  };
  var userCfg = (window.HUOBAN_WEB_CONFIG && typeof window.HUOBAN_WEB_CONFIG === 'object') ? window.HUOBAN_WEB_CONFIG : {};
  var cfg = Object.assign({}, DEFAULTS, userCfg);

  var CAPABILITIES = {
    web: true,
    phase: '1c',
    methods: {
      info: true, app_info: true, import_file: true, job_poll: true,
      build: true, build_epub: true, cancel: true,
      review: true, review_more: true, review_detail: true,
      apply_adjust: true, force_import: true,
      pick_cover: true, preview_cover: true, discard: true
    },
    features: {
      importTxt: true, importEpub: true, review: true, applyAdjust: true, forceImport: true,
      cover: true, coverPreview: true, azw3: true, fonts: false,
      prefsLocalStorage: false, download: false,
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
    lastError: null
  };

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
    return u.href;
  }

  function rejectAllPending(err) {
    var list = [];
    state.pending.forEach(function (entry) { list.push(entry); });
    state.pending.clear();
    for (var i = 0; i < list.length; i++) {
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
      var m = ev.data || {};
      if (!m || m.v !== 1) return;
      if (m.event) {
        if (m.event === 'ready') {
          state.readyInfo = m.info || null;
        } else if (m.event === 'progress') {
          state.lastProgress = { at: Date.now(), stage: String(m.stage || ''), id: m.id == null ? null : m.id };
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
      if (m.ok) entry.resolve(m.result);
      else entry.reject(m.error || { code: 'internal', message: '未知错误', detail: '' });
    };
    w.onerror = function (ev) {
      var er = { code: 'worker_error', message: String((ev && ev.message) || 'worker 运行出错'), detail: '' };
      state.lastError = er;
      if (state.worker === w) { state.worker = null; state.readyInfo = null; }
      rejectAllPending(er);
      try { w.terminate(); } catch (e) { /* 已退出 */ }
      try { if (ev && ev.preventDefault) ev.preventDefault(); } catch (e) { /* ignore */ }
    };
    w.onmessageerror = function () {
      var er = { code: 'worker_error', message: 'worker 消息无法反序列化', detail: '' };
      state.lastError = er;
      rejectAllPending(er);
    };
    state.worker = w;
    return w;
  }

  function rpc(method, params, transfer) {
    return new Promise(function (resolve, reject) {
      var w;
      try { w = spawnWorker(); }
      catch (e) { reject({ code: 'worker_start_failed', message: String((e && e.message) || e), detail: '' }); return; }
      var id = ++state.reqSeq;
      state.pending.set(id, { resolve: resolve, reject: reject, method: method });
      try { w.postMessage({ v: 1, id: id, method: method, params: params || {} }, transfer || []); }
      catch (e) {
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

  function registerFile(data, opts) {
    if (typeof opts === 'string') opts = { name: opts };
    opts = opts || {};
    if (!isBlobLike(data) && !isBinary(data)) {
      throw new TypeError('registerFile 需要 Blob/File/ArrayBuffer/TypedArray');
    }
    var token = 'web:' + (++state.fileSeq);
    var name = normalizeName(opts.name || (data && data.name) || 'book.txt');
    state.files.set(token, { data: data, name: name, source: String(opts.source || '') });
    return token;
  }

  function resolveInput(input, options) {
    options = options || {};
    var rec = null;
    if (typeof input === 'string') {
      rec = state.files.get(input);
      if (!rec) return { error: '文件令牌不存在或已失效：' + input, error_code: 'unknown_file' };
    } else if (isBlobLike(input) || isBinary(input)) {
      rec = { data: input, name: normalizeName((input && input.name) || 'book.txt'), source: '' };
    } else if (input && typeof input === 'object' && (input.bytes !== undefined || input.buffer !== undefined)) {
      var data = input.bytes !== undefined ? input.bytes : input.buffer;
      if (!isBlobLike(data) && !isBinary(data)) return { error: '输入对象里的 bytes 不是二进制数据', error_code: 'bad_request' };
      rec = { data: data, name: normalizeName(input.name || 'book.txt'), source: String(input.source || '') };
    } else {
      return { error: '缺少输入文件（需要文件令牌、Blob/File、ArrayBuffer 或 {bytes,name}）', error_code: 'bad_request' };
    }
    var name = normalizeName(options.name || rec.name || 'book.txt');
    var source = String(options.source || rec.source || ('/books/' + name));
    return { rec: rec, name: name, source: source, expectedSha256: String(options.expectedSha256 || '') };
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
    var job = {
      id: id, kind: kind, status: 'running', createdAt: new Date().toISOString(),
      sessionId: null, payload: null, error: null, error_title: '', error_detail: '',
      error_code: '', can_continue: false, cancelled: false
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
    return { sessionId: r.sessionId };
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
  api.app_info = function () { return api.info(); };

  api.import_file = function (input, options) {
    options = options || {};
    if (state.activeJobId) return Promise.resolve(noActiveJobError());
    var pre = resolveInput(input, options);
    if (pre.error) return Promise.resolve({ error: pre.error, error_code: pre.error_code || 'bad_request' });
    var job = newJob('import');
    var sid = 's' + (++state.sessionSeq);
    job.sessionId = sid; // 失败(如整本糊行)后 force_import 仍能找回同一会话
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
      fmt = String(rawFmt).trim().toLowerCase();
      if (['epub', 'epub+azw3', 'azw3'].indexOf(fmt) < 0) return Promise.resolve({ error: '不支持的输出格式：' + rawFmt + '（只接受 epub / epub+azw3 / azw3）', error_title: '无法打包', error_detail: '', error_code: 'unsupported', can_continue: false });
    } else {
      fmt = options.azw3 === true ? 'epub+azw3' : 'epub';
    }
    if (options.fonts) return Promise.resolve({ error: '阶段 1C 不支持内嵌字体（fonts 必须为 false）', error_title: '无法打包', error_detail: '', error_code: 'unsupported', can_continue: false });
    var coverMode = options.cover_mode !== undefined ? options.cover_mode : options.coverMode;
    var coverLook = options.cover_look !== undefined ? options.cover_look : options.coverLook;
    if (coverMode !== undefined && coverMode !== null && coverMode !== '' && ['auto', 'image', 'source'].indexOf(String(coverMode)) < 0) {
      return Promise.resolve({ error: '不支持的封面模式：' + coverMode, error_title: '无法打包', error_detail: '', error_code: 'unsupported', can_continue: false });
    }
    var modified = options.modified || cfg.modifiedDefault;
    var job = newJob('build');
    job.sessionId = sess.sessionId;
    var rpcParams = { sessionId: sess.sessionId, modified: modified, fonts: false, format: fmt };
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
    return rpc('preview_cover', { sessionId: r.sessionId, opts: opts || {} }).then(function (res) {
      return res || { error: '封面没画出来' };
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

  api.discard = function (jobId) {
    var r = sessionFromJob(jobId);
    if (r.error) return Promise.resolve({ ok: false, error: r.error });
    return rpc('discard_session', { sessionId: r.sessionId }).then(function (res) {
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
    return rpc(method, params).then(function (res) { return res; }).catch(function (e) {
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
    if (job.status === 'running') return Promise.resolve({ state: 'running', job_id: job.id, done: false });
    if (job.status === 'done') return Promise.resolve({ state: 'done', job_id: job.id, done: true, payload: job.payload });
    return Promise.resolve({
      state: job.status, job_id: job.id, done: false,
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

  function getStatus() {
    var jobs = [];
    state.jobs.forEach(function (j) { jobs.push({ id: j.id, kind: j.kind, status: j.status, sessionId: j.sessionId }); });
    return {
      version: '1c',
      config: { workerUrl: cfg.workerUrl, pyodideBase: cfg.pyodideBase, manifestUrl: cfg.manifestUrl, modifiedDefault: cfg.modifiedDefault },
      workerEpoch: state.workerEpoch,
      workerRestarts: state.workerRestarts,
      hasWorker: !!state.worker,
      activeJobId: state.activeJobId,
      pendingCount: state.pending.size,
      fileCount: state.files.size,
      readyInfo: state.readyInfo,
      lastProgress: state.lastProgress,
      lastError: state.lastError,
      jobs: jobs
    };
  }

  window.HuobanWeb = {
    version: '1c',
    config: cfg,
    capabilities: cloneCapabilities(),
    registerFile: registerFile,
    getStatus: getStatus,
    api: api
  };
  window.pywebview = window.pywebview || {};
  window.pywebview.api = api;

  function announceReady() {
    try { window.dispatchEvent(new Event('pywebviewready')); } catch (e) { /* 老环境无 Event 构造器 */ }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { setTimeout(announceReady, 0); });
  else setTimeout(announceReady, 0);
})();
