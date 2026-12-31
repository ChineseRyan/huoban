/* 活板网页版运行时 worker（0.7.0）。
   module worker：加载钉死版本 Pyodide 314.0.8，按 manifest 把 huoban 模块（含
   plugins 子包）、platform_layer.py、gui 纯逻辑模块与 web/py 薄适配写入 MEMFS，
   经 RPC 执行 import_file / build / info / review。
   0.7.0：不再从同源拉取字体母版；字体插件从 IndexedDB 读取并校验后写到
   /work/_plugin_fonts/（HUOBAN_FONT_PLUGIN_DIR）；自动封面走 PlanBackend +
   主线程 Canvas 合成（内部 RPC，不进 capabilities.methods）。
   失败一律回 {ok:false, error:{code,message,detail}}，不向主线程抛异常。 */
const WORKER_VERSION = '1f';
const qs = new URL(self.location.href).searchParams;
const PYODIDE_BASE = qs.get('pyodideBase') || '/pyodide/';
const MANIFEST_URL = qs.get('manifestUrl') || '/web/manifest.json';
const SAFE_PY = /^[A-Za-z_][A-Za-z0-9_]*(\/[A-Za-z_][A-Za-z0-9_]*)*\.py$/;
const IDB_NAME = 'huoban-plugin-fonts';
const IDB_VERSION = 1;
const IDB_STORE = 'fonts';
const MAX_PLUGIN_FONT_BYTES = 128 * 1024 * 1024;
const FONT_ROLES = ['body', 'heading', 'kai', 'extb'];

var py = null;
var engineInfo = null;
var readyPromise = null;
var buildId = qs.get('v') || '';

function post(msg, transfer) {
  if (transfer && transfer.length) self.postMessage(msg, transfer);
  else self.postMessage(msg);
}
function respond(id, result, transfer) {
  post({ v: 1, id: id, ok: true, result: result }, transfer);
}
function respondError(id, err) {
  var e = err || {};
  var out = {
    code: String(e.code || 'engine_error'),
    message: String(e.message || '引擎出错了'),
    detail: String(e.detail || ''),
  };
  if (e.error_title) out.error_title = String(e.error_title);
  if (e.can_continue) out.can_continue = true;
  post({ v: 1, id: id, ok: false, error: out });
}
function errorFromException(e, fallbackCode) {
  if (e && typeof e === 'object' && e.code && e.message !== undefined) {
    return { code: String(e.code), message: String(e.message), detail: String(e.detail || '') };
  }
  return {
    code: fallbackCode || 'engine_error',
    message: String((e && (e.message || e)) || '未知错误'),
    detail: String((e && (e.stack || e.detail)) || ''),
  };
}
function safePyPath(name) {
  return typeof name === 'string'
    && name.length > 0
    && name.charAt(0) !== '/'
    && name.indexOf('\\') < 0
    && name.indexOf('..') < 0
    && SAFE_PY.test(name);
}
function absUrl(u) {
  return new URL(u, self.location.href).href;
}
function ensureSlash(s) {
  s = String(s || '');
  return s.endsWith('/') ? s : s + '/';
}
function resolveAsset(base, name) {
  var baseAbs = new URL(ensureSlash(base), absUrl(MANIFEST_URL)).href;
  return new URL(String(name), baseAbs).href;
}
function assetUrl(base, name) {
  var u = resolveAsset(base, name);
  if (!buildId) return u;
  try {
    var x = new URL(u);
    x.searchParams.set('v', buildId);
    return x.href;
  } catch (e) {
    return u + (u.indexOf('?') >= 0 ? '&' : '?') + 'v=' + encodeURIComponent(buildId);
  }
}
async function fetchText(url) {
  var r = await fetch(url);
  if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + url);
  return await r.text();
}
async function fetchJson(url) {
  var r = await fetch(url);
  if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + url);
  return await r.json();
}
async function fetchBinary(url) {
  var r = await fetch(url);
  if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + url);
  return new Uint8Array(await r.arrayBuffer());
}
function ensureFsDir(path) {
  var idx = path.lastIndexOf('/');
  if (idx > 0) py.FS.mkdirTree(path.slice(0, idx));
}
function pyCall(method, params) {
  py.globals.set('_WEB_REQ_METHOD', method);
  py.globals.set('_WEB_REQ_PARAMS', JSON.stringify(params || {}));
  var out = py.runPython("import web_api\nweb_api.dispatch(_WEB_REQ_METHOD, _WEB_REQ_PARAMS)");
  return String(out);
}

/* ---------------- 内部桥：worker <-> 主线程（不进 capabilities.methods） ---------------- */
const INTERNAL_CALL_TIMEOUT_MS = 60000;
var internalSeq = 0;
var internalPending = new Map();
function internalCallTimeoutMs() {
  var override = Number(self.HUOBAN_INTERNAL_TIMEOUT_MS);
  return (isFinite(override) && override > 0) ? override : INTERNAL_CALL_TIMEOUT_MS;
}
function internalCall(method, params, transfer) {
  return new Promise(function (resolve, reject) {
    var callId = ++internalSeq;
    var entry = { resolve: resolve, reject: reject, method: method, timer: null };
    entry.timer = setTimeout(function () {
      if (!internalPending.has(callId)) return;
      internalPending.delete(callId);
      reject({ code: 'internal_timeout', message: '内部桥调用超时：' + method, detail: '' });
    }, internalCallTimeoutMs());
    if (entry.timer && typeof entry.timer.unref === 'function') entry.timer.unref();
    internalPending.set(callId, entry);
    try {
      post({ v: 1, event: 'internal', callId: callId, method: method, params: params || {} }, transfer || []);
    } catch (e) {
      if (entry.timer) clearTimeout(entry.timer);
      internalPending.delete(callId);
      reject(e);
    }
  });
}
var metricCache = new Map();
async function measureViaMain(requests) {
  if (!requests || !requests.length) return [];
  var out = new Array(requests.length);
  var missing = [];
  var missingIdx = [];
  for (var i = 0; i < requests.length; i++) {
    var key = JSON.stringify(requests[i]);
    if (metricCache.has(key)) {
      out[i] = metricCache.get(key);
    } else {
      missing.push(requests[i]);
      missingIdx.push(i);
    }
  }
  if (missing.length) {
    var res = await internalCall('measure_text', { requests: missing });
    if (!Array.isArray(res) || res.length !== missing.length) {
      throw new Error('主线程度量返回数量不符');
    }
    for (var j = 0; j < missing.length; j++) {
      metricCache.set(JSON.stringify(missing[j]), res[j]);
      out[missingIdx[j]] = res[j];
    }
  }
  return out;
}
async function composeViaMain(basePng, textOps, width, height) {
  var res = await internalCall('compose_cover', { base_png: basePng, text_ops: textOps, width: width, height: height });
  if (!res || !res.bytes) throw new Error('Canvas 合成没有返回图片');
  return new Uint8Array(res.bytes);
}

// 阶段 5A 之后的手机档一期：真实四阶段打点（0 读入原稿 / 1 清洗原文 / 2 切分章节 / 3 整理成书）。
var currentProgressId = null;
var currentProgressName = '';
var STAGE_INDEX = { read: 0, clean: 1, tree: 2, build: 3 };
function postStage(id, name, key) {
  if (!Object.prototype.hasOwnProperty.call(STAGE_INDEX, key)) return;
  post({ v: 1, event: 'progress', id: id, stage: key, stageIndex: STAGE_INDEX[key], name: name || '' });
}
function initStageCallback() {
  var cb = function (key) {
    postStage(currentProgressId, currentProgressName, String(key || ''));
  };
  py.globals.set('_WEB_STAGE_CB', cb);
  try {
    py.runPython("import builtins, __main__; builtins._WEB_STAGE_CB = __main__._WEB_STAGE_CB");
  } catch (e) { /* 旧环境没有 __main__ 也不影响主流程 */ }
}

async function initEngine() {
  var t0 = performance.now();
  post({ v: 1, event: 'progress', stage: 'loading-engine' });
  var pyodideRoot = absUrl(ensureSlash(PYODIDE_BASE));
  var mod = await import(absUrl(ensureSlash(PYODIDE_BASE) + 'pyodide.mjs'));
  py = await mod.loadPyodide({ indexURL: pyodideRoot });
  initStageCallback();
  var engineLoadMs = +(performance.now() - t0).toFixed(1);

  post({ v: 1, event: 'progress', stage: 'loading-modules' });
  var manifest = await fetchJson(absUrl(MANIFEST_URL));
  buildId = String(manifest.buildId || buildId || '');
  var modules = (Array.isArray(manifest.modules) ? manifest.modules : []).filter(safePyPath);
  var guiModules = (Array.isArray(manifest.guiModules) ? manifest.guiModules : []).filter(safePyPath);
  var rootModules = (Array.isArray(manifest.rootModules) ? manifest.rootModules : []).filter(safePyPath);
  if (!modules.length) throw new Error('manifest 里没有 huoban 模块');

  var huobanBase = manifest.huobanBase || '/huoban/';
  var guiBase = manifest.guiBase || '/gui/';
  var rootBase = manifest.rootBase || '/';
  var webPyBase = manifest.webPyBase || '/web/py/';

  var fetches = [];
  modules.forEach(function (name) {
    fetches.push(fetchText(assetUrl(huobanBase, name)).then(function (t) { return { fs: '/huoban/' + name, text: t }; }));
  });
  guiModules.forEach(function (name) {
    fetches.push(fetchText(assetUrl(guiBase, name)).then(function (t) { return { fs: '/gui/' + name, text: t }; }));
  });
  rootModules.forEach(function (name) {
    fetches.push(fetchText(assetUrl(rootBase, name)).then(function (t) { return { fs: '/' + name, text: t }; }));
  });
  ['web_boot.py', 'web_api.py'].forEach(function (name) {
    fetches.push(fetchText(assetUrl(webPyBase, name)).then(function (t) { return { fs: '/web/py/' + name, text: t }; }));
  });
  var files = await Promise.all(fetches);
  py.FS.mkdirTree('/huoban');
  py.FS.mkdirTree('/gui');
  py.FS.mkdirTree('/web/py');
  py.FS.mkdirTree('/work/incoming');
  py.FS.mkdirTree('/work/_plugin_fonts/files');
  py.FS.mkdirTree('/out');
  files.forEach(function (f) { ensureFsDir(f.fs); py.FS.writeFile(f.fs, f.text); });

  // 封面素材：必须在 bootstrap 导入 gui.cover 之前写入（_TEXTURES/_BACKGROUNDS 在 import 时 glob）
  var guiAssets = (Array.isArray(manifest.guiAssets) ? manifest.guiAssets : []).filter(function (n) {
    return typeof n === 'string' && n && n.indexOf('..') < 0 && n.charAt(0) !== '/' && n.indexOf('\\') < 0;
  });
  var guiAssetsBase = manifest.guiAssetsBase || '/gui/assets/';
  if (guiAssets.length) {
    var assetBufs = await Promise.all(guiAssets.map(function (rel) { return fetchBinary(assetUrl(guiAssetsBase, rel)); }));
    for (var ai = 0; ai < guiAssets.length; ai++) {
      var assetPath = '/gui/assets/' + guiAssets[ai];
      ensureFsDir(assetPath);
      py.FS.writeFile(assetPath, assetBufs[ai]);
    }
  }

  post({ v: 1, event: 'progress', stage: 'loading-packages' });
  var pkgs = (Array.isArray(manifest.optionalPackages) ? manifest.optionalPackages : ['pillow', 'fonttools']).map(String);
  var packageLoad = { requested: pkgs.slice(), loaded: [], errors: {} };
  if (pkgs.length) {
    try {
      await py.loadPackage(pkgs);
      packageLoad.loaded = pkgs.slice();
    } catch (ePkg) {
      packageLoad.errors.all = String(ePkg && (ePkg.message || ePkg));
    }
  }

  post({ v: 1, event: 'progress', stage: 'boot' });
  var bootStr = String(py.runPython([
    'import sys, json',
    "for _p in ('/', '/web/py'):",
    '    if _p not in sys.path:',
    '        sys.path.insert(0, _p)',
    'import web_boot',
    'json.dumps(web_boot.bootstrap(), ensure_ascii=False)',
  ].join('\n')));
  var boot = JSON.parse(bootStr);
  py.runPython("import web_api, os; os.environ['HUOBAN_FONT_PLUGIN_DIR'] = '/work/_plugin_fonts'");

  engineInfo = {
    apiVersion: 1,
    phase: '1f',
    workerVersion: WORKER_VERSION,
    huobanVersion: boot.huobanVersion,
    pythonVersion: boot.pythonVersion,
    pyodideVersion: String(py.version || ''),
    buildId: buildId,
    modulesCount: modules.length,
    guiModules: guiModules.slice(),
    guiAssetsCount: guiAssets.length,
    guiLoaded: boot.guiLoaded || [],
    guiErrors: boot.guiErrors || {},
    optionalPackages: boot.optionalPackages || {},
    packageLoad: packageLoad,
    loadMs: +(performance.now() - t0).toFixed(1),
    engineImportMs: engineLoadMs,
    bootMs: boot.bootMs,
  };
  post({ v: 1, event: 'ready', info: engineInfo });
  return engineInfo;
}

/* ---------------- 字体插件（IndexedDB -> /work/_plugin_fonts） ---------------- */
var fontLock = Promise.resolve();
function withFontLock(fn) {
  var p = fontLock.then(fn, fn);
  fontLock = p.then(function () {}, function () {});
  return p;
}
function readIdbRecords() {
  return new Promise(function (resolve, reject) {
    if (typeof indexedDB === 'undefined' || !indexedDB) {
      reject(new Error('IndexedDB 不可用'));
      return;
    }
    var req;
    try {
      req = indexedDB.open(IDB_NAME, IDB_VERSION);
    } catch (e) {
      reject(e);
      return;
    }
    req.onupgradeneeded = function () {
      var db = req.result;
      if (!db.objectStoreNames || !db.objectStoreNames.contains(IDB_STORE)) {
        try { db.createObjectStore(IDB_STORE, { keyPath: 'role' }); } catch (e) { /* ignore */ }
      }
    };
    req.onerror = function () { reject(req.error || new Error('IndexedDB 打开失败')); };
    req.onblocked = function () { reject(new Error('IndexedDB 被占用')); };
    req.onsuccess = function () {
      var db = req.result;
      try {
        var tx = db.transaction(IDB_STORE, 'readonly');
        var store = tx.objectStore(IDB_STORE);
        var getAll = store.getAll();
        getAll.onsuccess = function () {
          try { db.close(); } catch (e) { /* ignore */ }
          resolve(Array.isArray(getAll.result) ? getAll.result : []);
        };
        getAll.onerror = function () {
          try { db.close(); } catch (e) { /* ignore */ }
          reject(getAll.error || new Error('IndexedDB 读取失败'));
        };
      } catch (e) {
        try { db.close(); } catch (e2) { /* ignore */ }
        reject(e);
      }
    };
  });
}
async function bytesOfData(data) {
  if (data instanceof ArrayBuffer) return new Uint8Array(data);
  if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  if (data && typeof data.arrayBuffer === 'function') return new Uint8Array(await data.arrayBuffer());
  if (typeof data === 'string' && data) {
    var bin = atob(data);
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  return null;
}
async function sha256Hex(u8) {
  if (!(self.crypto && self.crypto.subtle && self.crypto.subtle.digest)) {
    throw new Error('crypto.subtle 不可用，无法校验字体哈希');
  }
  var digest = await self.crypto.subtle.digest('SHA-256', u8);
  var arr = new Uint8Array(digest);
  var hex = '';
  for (var i = 0; i < arr.length; i++) hex += arr[i].toString(16).padStart(2, '0');
  return hex;
}
async function syncPluginFonts() {
  var t0 = performance.now();
  var details = [];
  var warnings = [];
  var bytesTotal = 0;
  var roles = {};
  var records = [];
  try {
    records = await readIdbRecords();
  } catch (e) {
    warnings.push('字体插件读取失败（' + String((e && (e.message || e)) || e) + '）：所有角色退回系统字体回退链');
    records = [];
  }
  try {
    py.FS.mkdirTree('/work/_plugin_fonts/files');
  } catch (e) { /* ignore */ }
  for (var i = 0; i < records.length; i++) {
    var rec = records[i] || {};
    var role = String(rec.role || '');
    var name = String(rec.name || '');
    var sha = String(rec.sha256 || '').toLowerCase();
    try {
      if (FONT_ROLES.indexOf(role) < 0) {
        warnings.push('字体插件记录角色不合法：' + role);
        continue;
      }
      if (!name) name = role + '.ttf';
      if (!/^[0-9a-f]{64}$/.test(sha)) {
        warnings.push('字体插件记录损坏：' + name + '（' + role + '，sha256 不合法）');
        continue;
      }
      var u8 = await bytesOfData(rec.data);
      if (!u8 || !u8.length) {
        warnings.push('字体插件记录损坏：' + name + '（' + role + '，数据为空）');
        continue;
      }
      if (u8.length > MAX_PLUGIN_FONT_BYTES) {
        warnings.push('字体插件记录过大：' + name + '（' + role + '，' + u8.length + ' 字节）');
        continue;
      }
      if (typeof rec.bytes !== 'number' || rec.bytes !== u8.length) {
        warnings.push('字体插件记录字节数不符：' + name + '（' + role + '）');
        continue;
      }
      var actual = await sha256Hex(u8);
      if (actual !== sha) {
        warnings.push('字体插件记录哈希不符：' + name + '（' + role + '）');
        continue;
      }
      var m = /\.([A-Za-z0-9]+)$/.exec(name);
      var ext = (m ? m[1] : '').toLowerCase();
      if (['ttf', 'otf', 'ttc', 'otc'].indexOf(ext) < 0) {
        warnings.push('字体插件记录格式不支持：' + name + '（' + role + '）');
        continue;
      }
      var file = sha + '.' + ext;
      var fsPath = '/work/_plugin_fonts/files/' + file;
      try {
        py.FS.writeFile(fsPath, u8);
      } catch (eWrite) {
        warnings.push('字体插件写入失败：' + name + '（' + role + '，' + String((eWrite && (eWrite.message || eWrite)) || eWrite) + '）');
        continue;
      }
      roles[role] = { name: name, sha256: sha, file: file };
      details.push({
        role: role, name: name, bytes: u8.length, sha256: sha,
        file: file, source: 'indexeddb', transfer_size: 0,
      });
      bytesTotal += u8.length;
    } catch (eItem) {
      warnings.push('字体插件记录处理失败：' + name + '（' + role + '，' + String((eItem && (eItem.message || eItem)) || eItem) + '）');
    }
  }
  try {
    py.FS.writeFile('/work/_plugin_fonts/config.json', JSON.stringify({ version: 1, roles: roles }));
  } catch (eCfg) {
    warnings.push('字体插件配置写入失败（' + String((eCfg && (eCfg.message || eCfg)) || eCfg) + '）：所有角色退回系统字体回退链');
  }
  return {
    details: details,
    warnings: warnings,
    ms: +(performance.now() - t0).toFixed(1),
    bytes: bytesTotal,
    transfer: 0,
  };
}

/* ---------------- 封面计划（PlanBackend）与 Canvas 内部桥 ---------------- */
async function planAutoCover(sessionId, opts) {
  var env = JSON.parse(pyCall('preview_cover', { sessionId: sessionId, opts: opts || {} }));
  if (!env || !env.ok) return { error: (env && env.error && env.error.message) || '封面没画出来' };
  var plan = env.result || {};
  if (plan.error) return plan;
  if (Array.isArray(plan.pending_metrics) && plan.pending_metrics.length) {
    try {
      var widths = await measureViaMain(plan.pending_metrics);
      if (Array.isArray(widths) && widths.length === plan.pending_metrics.length) {
        var pairs = [];
        for (var i = 0; i < widths.length; i++) pairs.push([plan.pending_metrics[i], widths[i]]);
        var opts2 = Object.assign({}, opts || {}, { measurements: pairs });
        var env2 = JSON.parse(pyCall('preview_cover', { sessionId: sessionId, opts: opts2 }));
        if (env2 && env2.ok && env2.result && !env2.result.error) plan = env2.result;
      }
    } catch (e) { /* 度量失败：保留 CJK 全宽估算的降级计划 */ }
  }
  return plan;
}
async function prepareBuildCover(sessionId, params) {
  if (String(params.coverMode || '') !== 'auto') return;
  var opts = {
    title: params.title || '',
    author: params.author || '',
    look: params.coverLook || null,
    audit: true,
    width: 1200,
    height: 1600,
  };
  var plan = await planAutoCover(sessionId, opts);
  if (!plan || plan.error || !plan.base_png || !Array.isArray(plan.text_ops)) return;
  try {
    var width = Number(plan.width || 1200);
    var height = Number(plan.height || 1600);
    var png = await composeViaMain(plan.base_png, plan.text_ops, width, height);
    py.FS.mkdirTree('/work/' + String(sessionId || ''));
    var coverPath = '/work/' + String(sessionId || '') + '/cover.png';
    py.FS.writeFile(coverPath, png);
    pyCall('commit_cover', { sessionId: sessionId, look: plan.look, coverPath: coverPath, width: width, height: height });
  } catch (e) { /* Canvas 失败回退无封面，书照常出 */ }
}

function ensureReady() {
  if (engineInfo) return Promise.resolve(engineInfo);
  if (!readyPromise) {
    readyPromise = initEngine().catch(function (e) {
      readyPromise = null;
      throw e;
    });
  }
  return readyPromise;
}

async function doImport(id, params) {
  if (!py) throw { code: 'engine_not_ready', message: '引擎尚未就绪', detail: '' };
  var rawBytes = params.bytes;
  var view = null;
  if (rawBytes instanceof ArrayBuffer) view = new Uint8Array(rawBytes);
  else if (ArrayBuffer.isView(rawBytes)) view = new Uint8Array(rawBytes.buffer, rawBytes.byteOffset, rawBytes.byteLength);
  if (!view) {
    respondError(id, { code: 'bad_request', message: 'import_file 缺少 bytes（ArrayBuffer）', detail: '' });
    return;
  }
  var name = String(params.name || 'book.txt');
  var source = String(params.source || '');
  var expected = String(params.expectedSha256 || '');
  var uploadPath = '/work/incoming/' + id + '.bin';
  currentProgressId = id;
  currentProgressName = name;
  postStage(id, name, 'read');
  py.FS.mkdirTree('/work/incoming');
  py.FS.writeFile(uploadPath, view);
  var t0 = performance.now();
  var env = null;
  try {
    env = JSON.parse(pyCall('import_file', { uploadPath: uploadPath, name: name, source: source, expectedSha256: expected, sessionId: String(params.sessionId || '') }));
  } finally {
    currentProgressId = null;
    currentProgressName = '';
    try { py.FS.unlink(uploadPath); } catch (eUnlink) { /* 临时上传件清理失败不影响结果 */ }
  }
  var workerMs = +(performance.now() - t0).toFixed(1);
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: 'import_failed', message: '导入失败', detail: '' });
    return;
  }
  if (env.result && env.result.timings) env.result.timings.worker_ms = workerMs;
  post({ v: 1, event: 'progress', id: id, stage: 'cleaned', name: name });
  respond(id, env.result);
}

async function doBuild(id, params) {
  if (!py) throw { code: 'engine_not_ready', message: '引擎尚未就绪', detail: '' };
  var fontsRequested = !!params.fonts;
  var coverMode = String(params.coverMode || '');
  var sessionId = String(params.sessionId || '');
  var fontInfo = { details: [], warnings: [], ms: 0, bytes: 0, transfer: 0 };
  await withFontLock(async function () {
    fontInfo = await syncPluginFonts();
    if (coverMode === 'auto') {
      await prepareBuildCover(sessionId, params);
    }
  });
  post({ v: 1, event: 'progress', id: id, stage: 'build', stageIndex: 3, name: 'building' });
  currentProgressId = id;
  currentProgressName = '';
  var t0 = performance.now();
  var buildParams = {
    sessionId: sessionId,
    modified: String(params.modified || ''),
    fonts: fontsRequested,
    format: String(params.format || ''),
  };
  ['azw3', 'title', 'author', 'language', 'coverMode', 'coverLook'].forEach(function (k) {
    if (Object.prototype.hasOwnProperty.call(params, k) && params[k] !== undefined) buildParams[k] = params[k];
  });
  var env = null;
  try {
    env = JSON.parse(pyCall('build', buildParams));
  } finally {
    currentProgressId = null;
    currentProgressName = '';
  }
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: 'build_failed', message: '打包失败', detail: '' });
    return;
  }
  var res = env.result || {};
  var products = Array.isArray(res.products) ? res.products : (res.product ? [res.product] : []);
  var transfer = [];
  for (var pi = 0; pi < products.length; pi++) {
    var p = products[pi];
    var outPath = p.out_path;
    if (!outPath) throw { code: 'build_failed', message: '构建结果缺少产物路径', detail: '' };
    var u8 = py.FS.readFile(outPath);
    var copy = new Uint8Array(u8.length);
    copy.set(u8);
    delete p.out_path;
    p.data = copy.buffer;
    transfer.push(copy.buffer);
  }
  var primaryKind = res.primary_kind || (products[0] && products[0].kind);
  delete res.primary_kind;
  res.products = products;
  res.product = null;
  for (var pj = 0; pj < products.length; pj++) {
    if (products[pj].kind === primaryKind) { res.product = products[pj]; break; }
  }
  if (!res.product) res.product = products[0] || {};
  res.font_details = fontsRequested ? fontInfo.details : [];
  res.font_warnings = fontsRequested ? fontInfo.warnings : [];
  if (fontsRequested && fontInfo.warnings && fontInfo.warnings.length) {
    if (Array.isArray(res.warnings)) {
      fontInfo.warnings.forEach(function (w) { if (res.warnings.indexOf(w) < 0) res.warnings.push(w); });
    }
    if (res.product && Array.isArray(res.product.warnings)) {
      fontInfo.warnings.forEach(function (w) { if (res.product.warnings.indexOf(w) < 0) res.product.warnings.push(w); });
    }
    if (Array.isArray(res.alerts)) {
      fontInfo.warnings.forEach(function (w) {
        var exists = res.alerts.some(function (a) { return a && a.text === w; });
        if (!exists) res.alerts.push({ level: 'layout', text: w });
      });
    }
  }
  res.fonts_fetch_ms = fontsRequested ? fontInfo.ms : 0;
  res.fonts_master_bytes = fontsRequested ? fontInfo.bytes : 0;
  res.fonts_transfer_size = 0;
  res.timings = res.timings || {};
  res.timings.fonts_fetch_ms = fontsRequested ? fontInfo.ms : 0;
  res.timings.fonts_master_bytes = fontsRequested ? fontInfo.bytes : 0;
  res.timings.fonts_transfer_size = 0;
  res.timings.worker_ms = +(performance.now() - t0).toFixed(1);
  post({ v: 1, event: 'progress', id: id, stage: 'built', name: '' });
  respond(id, res, transfer);
}

async function doPrefsSync(id, params) {
  if (!py) throw { code: 'engine_not_ready', message: '引擎尚未就绪', detail: '' };
  var prefs = (params && params.prefs && typeof params.prefs === 'object') ? params.prefs : {};
  var fontsOn = prefs.fonts === true;
  var fontInfo = { details: [], warnings: [], ms: 0, bytes: 0, transfer: 0 };
  var envStr = null;
  await withFontLock(async function () {
    fontInfo = await syncPluginFonts();
    envStr = pyCall('prefs_sync', { prefs: prefs });
  });
  var env = JSON.parse(envStr);
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: 'prefs_sync_failed', message: '偏好同步失败', detail: '' });
    return;
  }
  var res = env.result || {};
  res.fonts = fontsOn;
  res.font_details = fontsOn ? fontInfo.details : [];
  res.font_warnings = fontsOn ? fontInfo.warnings : [];
  res.fonts_fetch_ms = fontsOn ? fontInfo.ms : 0;
  res.fonts_master_bytes = fontsOn ? fontInfo.bytes : 0;
  res.fonts_transfer_size = 0;
  respond(id, res);
}

async function doPickCover(id, params) {
  if (!py) throw { code: 'engine_not_ready', message: '引擎尚未就绪', detail: '' };
  var raw = params.bytes;
  var view = null;
  if (raw instanceof ArrayBuffer) view = new Uint8Array(raw);
  else if (ArrayBuffer.isView(raw)) view = new Uint8Array(raw.buffer, raw.byteOffset, raw.byteLength);
  if (!view) {
    respondError(id, { code: 'bad_request', message: 'pick_cover 缺少 bytes（ArrayBuffer）', detail: '' });
    return;
  }
  var uploadPath = '/work/incoming/' + id + '_cover.bin';
  py.FS.mkdirTree('/work/incoming');
  py.FS.writeFile(uploadPath, view);
  var env = null;
  try {
    env = JSON.parse(pyCall('pick_cover', {
      sessionId: String(params.sessionId || ''),
      uploadPath: uploadPath,
      name: String(params.name || 'cover_image'),
    }));
  } finally {
    try { py.FS.unlink(uploadPath); } catch (eUnlink) { /* ignore */ }
  }
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: 'cover_failed', message: '封面处理失败', detail: '' });
    return;
  }
  respond(id, env.result);
}

async function doSimple(id, method, params) {
  if (!py) throw { code: 'engine_not_ready', message: '引擎尚未就绪', detail: '' };
  var env = JSON.parse(pyCall(method, params || {}));
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: method + '_failed', message: '处理失败', detail: '' });
    return;
  }
  respond(id, env.result);
}

async function handleRequest(msg) {
  var id = msg.id;
  try {
    await ensureReady();
    var params = msg.params || {};
    if (msg.method === 'info') {
      respond(id, Object.assign({}, engineInfo, { workerVersion: WORKER_VERSION }));
      return;
    }
    if (msg.method === 'import_file') { await doImport(id, params); return; }
    if (msg.method === 'build') { await doBuild(id, params); return; }
    if (msg.method === 'pick_cover') { await doPickCover(id, params); return; }
    if (msg.method === 'preview_cover') { await doSimple(id, 'preview_cover', params); return; }
    if (msg.method === 'discard_session') { await doSimple(id, 'discard_session', params); return; }
    if (msg.method === 'apply_adjust' || msg.method === 'force_import') {
      currentProgressId = id;
      currentProgressName = '';
      postStage(id, '', 'read');
      try {
        await doSimple(id, msg.method, params);
      } finally {
        currentProgressId = null;
        currentProgressName = '';
      }
      return;
    }
    if (msg.method === 'review' || msg.method === 'review_more' || msg.method === 'review_detail' || msg.method === 'validate_adjust') {
      await withFontLock(async function () {
        await syncPluginFonts();
        if (msg.method === 'review') {
          py.runPython("import web_api; web_api.invalidate_reviews()");
        }
        await doSimple(id, msg.method, params);
      });
      return;
    }
    if (msg.method === 'app_info' || msg.method === 'about_links') {
      await doSimple(id, msg.method, params);
      return;
    }
    if (msg.method === 'prefs_sync') {
      await doPrefsSync(id, params);
      return;
    }
    respondError(id, { code: 'unknown_method', message: '未知 RPC 方法：' + String(msg.method), detail: '' });
  } catch (e) {
    respondError(id, errorFromException(e, 'engine_not_ready'));
  }
}

/* ---------------- 主线程 RPC 串行队列 ----------------
   同一时间只处理一个主线程 RPC（含 preview_cover / pick_cover / discard_session），
   前一个完成后再跑下一个；内部桥 internal_result 响应在 onmessage 里直接路由给
   internalPending，绝不进入本队列，避免 build/preview_cover 等 Canvas 回包时自死锁。 */
var rpcQueue = [];
var rpcRunning = false;
function pumpRpcQueue() {
  if (rpcRunning) return;
  var next = rpcQueue.shift();
  if (!next) return;
  rpcRunning = true;
  Promise.resolve().then(function () {
    return handleRequest(next);
  }).catch(function (e) {
    try { respondError(next.id, errorFromException(e, 'engine_error')); } catch (e2) { /* 已退出 */ }
  }).then(function () {
    rpcRunning = false;
    pumpRpcQueue();
  });
}
function enqueueRpc(msg) {
  rpcQueue.push(msg);
  pumpRpcQueue();
}

self.onmessage = function (ev) {
  var msg = ev.data;
  if (!msg || msg.v !== 1) return;
  if (msg.internal_result) {
    var entry = internalPending.get(msg.callId);
    if (!entry) return;
    internalPending.delete(msg.callId);
    if (entry.timer) clearTimeout(entry.timer);
    if (msg.ok) entry.resolve(msg.result);
    else entry.reject(msg.error || { code: 'internal_error', message: '内部调用失败', detail: '' });
    return;
  }
  if (msg.id === undefined || msg.id === null) return;
  enqueueRpc(msg);
};
