/* 活板网页版运行时 worker（阶段 1A）。
   module worker：加载钉死版本 Pyodide 314.0.8，按 manifest 把 huoban 19 模块、platform_layer.py、
   gui 纯逻辑模块与 web/py 薄适配写入 MEMFS，经 RPC 执行 import_file / build / info。
   失败一律回 {ok:false, error:{code,message,detail}}，不向主线程抛异常。 */
const WORKER_VERSION = '1a';
const qs = new URL(self.location.href).searchParams;
const PYODIDE_BASE = qs.get('pyodideBase') || '/pyodide/';
const MANIFEST_URL = qs.get('manifestUrl') || '/web/manifest.json';
const SAFE_PY = /^[A-Za-z_][A-Za-z0-9_]*\.py$/;

var py = null;
var engineInfo = null;
var readyPromise = null;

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
function pyCall(method, params) {
  py.globals.set('_WEB_REQ_METHOD', method);
  py.globals.set('_WEB_REQ_PARAMS', JSON.stringify(params || {}));
  var out = py.runPython("import web_api\nweb_api.dispatch(_WEB_REQ_METHOD, _WEB_REQ_PARAMS)");
  return String(out);
}

async function initEngine() {
  var t0 = performance.now();
  post({ v: 1, event: 'progress', stage: 'loading-engine' });
  var pyodideRoot = absUrl(ensureSlash(PYODIDE_BASE));
  var mod = await import(absUrl(ensureSlash(PYODIDE_BASE) + 'pyodide.mjs'));
  py = await mod.loadPyodide({ indexURL: pyodideRoot });
  var engineLoadMs = +(performance.now() - t0).toFixed(1);

  post({ v: 1, event: 'progress', stage: 'loading-modules' });
  var manifest = await fetchJson(absUrl(MANIFEST_URL));
  var modules = (Array.isArray(manifest.modules) ? manifest.modules : []).filter(function (n) { return SAFE_PY.test(n); });
  var guiModules = (Array.isArray(manifest.guiModules) ? manifest.guiModules : []).filter(function (n) { return SAFE_PY.test(n); });
  var rootModules = (Array.isArray(manifest.rootModules) ? manifest.rootModules : []).filter(function (n) { return SAFE_PY.test(n); });
  if (!modules.length) throw new Error('manifest 里没有 huoban 模块');

  var huobanBase = manifest.huobanBase || '/huoban/';
  var guiBase = manifest.guiBase || '/gui/';
  var rootBase = manifest.rootBase || '/';
  var webPyBase = manifest.webPyBase || '/web/py/';

  var fetches = [];
  modules.forEach(function (name) {
    fetches.push(fetchText(resolveAsset(huobanBase, name)).then(function (t) { return { fs: '/huoban/' + name, text: t }; }));
  });
  guiModules.forEach(function (name) {
    fetches.push(fetchText(resolveAsset(guiBase, name)).then(function (t) { return { fs: '/gui/' + name, text: t }; }));
  });
  rootModules.forEach(function (name) {
    fetches.push(fetchText(resolveAsset(rootBase, name)).then(function (t) { return { fs: '/' + name, text: t }; }));
  });
  ['web_boot.py', 'web_api.py'].forEach(function (name) {
    fetches.push(fetchText(resolveAsset(webPyBase, name)).then(function (t) { return { fs: '/web/py/' + name, text: t }; }));
  });
  var files = await Promise.all(fetches);
  py.FS.mkdirTree('/huoban');
  py.FS.mkdirTree('/gui');
  py.FS.mkdirTree('/web/py');
  py.FS.mkdirTree('/work/incoming');
  py.FS.mkdirTree('/out');
  files.forEach(function (f) { py.FS.writeFile(f.fs, f.text); });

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
  py.runPython('import web_api');

  engineInfo = {
    apiVersion: 1,
    phase: '1a',
    workerVersion: WORKER_VERSION,
    huobanVersion: boot.huobanVersion,
    pythonVersion: boot.pythonVersion,
    pyodideVersion: String(py.version || ''),
    modulesCount: modules.length,
    guiModules: guiModules.slice(),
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
  py.FS.mkdirTree('/work/incoming');
  py.FS.writeFile(uploadPath, view);
  post({ v: 1, event: 'progress', id: id, stage: 'cleaning', name: name });
  var t0 = performance.now();
  var env = null;
  try {
    env = JSON.parse(pyCall('import_file', { uploadPath: uploadPath, name: name, source: source, expectedSha256: expected, sessionId: String(params.sessionId || '') }));
  } finally {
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
  post({ v: 1, event: 'progress', id: id, stage: 'building' });
  var t0 = performance.now();
  var env = JSON.parse(pyCall('build', {
    sessionId: String(params.sessionId || ''),
    modified: String(params.modified || ''),
    fonts: !!params.fonts,
    format: String(params.format || 'epub'),
  }));
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: 'build_failed', message: '打包失败', detail: '' });
    return;
  }
  var res = env.result || {};
  var product = res.product || {};
  var outPath = product.out_path;
  if (!outPath) throw { code: 'build_failed', message: '构建结果缺少产物路径', detail: '' };
  var u8 = py.FS.readFile(outPath);
  var copy = new Uint8Array(u8.length);
  copy.set(u8);
  delete product.out_path;
  product.data = copy.buffer;
  res.timings = res.timings || {};
  res.timings.worker_ms = +(performance.now() - t0).toFixed(1);
  post({ v: 1, event: 'progress', id: id, stage: 'built' });
  respond(id, res, [copy.buffer]);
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
    if (msg.method === 'apply_adjust' || msg.method === 'force_import') {
      post({ v: 1, event: 'progress', id: id, stage: 'cleaning' });
      await doSimple(id, msg.method, params);
      return;
    }
    if (msg.method === 'review' || msg.method === 'review_more' || msg.method === 'review_detail' || msg.method === 'validate_adjust') {
      await doSimple(id, msg.method, params);
      return;
    }
    respondError(id, { code: 'unknown_method', message: '未知 RPC 方法：' + String(msg.method), detail: '' });
  } catch (e) {
    respondError(id, errorFromException(e, 'engine_not_ready'));
  }
}

self.onmessage = function (ev) {
  var msg = ev.data;
  if (!msg || msg.v !== 1 || msg.id === undefined || msg.id === null) return;
  handleRequest(msg).catch(function (e) {
    respondError(msg.id, errorFromException(e, 'engine_error'));
  });
};
