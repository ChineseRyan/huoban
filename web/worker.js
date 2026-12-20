/* 活板网页版运行时 worker（阶段 1A）。
   module worker：加载钉死版本 Pyodide 314.0.8，按 manifest 把 huoban 19 模块、platform_layer.py、
   gui 纯逻辑模块与 web/py 薄适配写入 MEMFS，经 RPC 执行 import_file / build / info。
   失败一律回 {ok:false, error:{code,message,detail}}，不向主线程抛异常。 */
const WORKER_VERSION = '1e';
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

// 阶段 5A 之后的手机档一期：真实四阶段打点（0 读入原稿 / 1 清洗原文 / 2 切分章节 / 3 整理成书）。
// worker 在调 Python 前把当前 RPC id 记下；Python 层在 clean / tree 边界回调 _WEB_STAGE_CB。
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

  // 封面素材：必须在 bootstrap 导入 gui.cover 之前写入（_TEXTURES/_BACKGROUNDS 在 import 时 glob）
  var guiAssets = (Array.isArray(manifest.guiAssets) ? manifest.guiAssets : []).filter(function (n) {
    return typeof n === 'string' && n && n.indexOf('..') < 0 && n.charAt(0) !== '/';
  });
  var guiAssetsBase = manifest.guiAssetsBase || '/gui/assets/';
  if (guiAssets.length) {
    var assetBufs = await Promise.all(guiAssets.map(function (rel) { return fetchBinary(resolveAsset(guiAssetsBase, rel)); }));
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
  py.runPython('import web_api');

  engineInfo = {
    apiVersion: 1,
    phase: '1e',
    workerVersion: WORKER_VERSION,
    huobanVersion: boot.huobanVersion,
    pythonVersion: boot.pythonVersion,
    pyodideVersion: String(py.version || ''),
    modulesCount: modules.length,
    guiModules: guiModules.slice(),
    guiAssetsCount: guiAssets.length,
    coverFonts: (Array.isArray(manifest.coverFonts) ? manifest.coverFonts : []).map(String),
    fonts: (Array.isArray(manifest.fonts) ? manifest.fonts : []).map(function (x) { return (typeof x === 'string') ? { name: x } : { name: String(x && x.name || ''), bytes: x && x.bytes }; }),
    fontBase: manifest.fontBase || '/fonts/',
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

// 字体装载锁：封面字体、build 的 fonts=true、prefs_sync 的缺字检测字体可能先后/并发请求，
// 统一串行写 /fonts/，避免一边写同一份母版一边被 fontTools 读。
var fontLock = Promise.resolve();
function withFontLock(fn) {
  var p = fontLock.then(fn, fn);
  fontLock = p.then(function () {}, function () {});
  return p;
}

var coverFontsPromise = null;
function ensureCoverFonts() {
  if (coverFontsPromise) return coverFontsPromise;
  var names = (engineInfo && Array.isArray(engineInfo.coverFonts)) ? engineInfo.coverFonts : [];
  if (!names.length) { coverFontsPromise = Promise.resolve(false); return coverFontsPromise; }
  coverFontsPromise = withFontLock(async function () {
    py.FS.mkdirTree('/fonts');
    var base = engineInfo.fontBase || '/fonts/';
    for (var i = 0; i < names.length; i++) {
      var name = String(names[i]);
      if (!name || name.indexOf('..') >= 0 || name.charAt(0) === '/' || name.indexOf('/') >= 0) continue;
      var buf = await fetchBinary(resolveAsset(base, name));
      py.FS.writeFile('/fonts/' + name, buf);
    }
    return true;
  }).catch(function (e) { coverFontsPromise = null; throw e; });
  return coverFontsPromise;
}

// 阶段 2B：缺字检测要用的三份母版——已在 /fonts/ 里的跳过，缺的从同源 /fonts/ 拉取并写虚拟 FS。
async function ensureReviewFonts() {
  var fList = (engineInfo && Array.isArray(engineInfo.fonts)) ? engineInfo.fonts : [];
  var names = [];
  for (var i = 0; i < fList.length; i++) {
    var fo = fList[i];
    names.push(typeof fo === 'string' ? fo : String(fo && fo.name || ''));
  }
  if (!names.length) names = ['NotoSerifCJKsc-Regular.otf', 'LXGWWenKai-Regular.ttf', 'HanaMinB.otf'];
  py.FS.mkdirTree('/fonts');
  var details = [];
  var transfer = 0;
  var t0 = performance.now();
  for (var fi = 0; fi < names.length; fi++) {
    var name = names[fi];
    if (!name || name.indexOf('..') >= 0 || name.charAt(0) === '/' || name.indexOf('/') >= 0) continue;
    var have = false;
    var size = 0;
    try {
      var st = py.FS.stat('/fonts/' + name);
      have = !!(st && st.size > 0);
      size = have ? st.size : 0;
    } catch (eStat) { have = false; size = 0; }
    if (have) {
      details.push({ name: name, bytes: size, fetch_ms: 0, transfer_size: 0, source: 'memfs' });
      continue;
    }
    var tf0 = performance.now();
    var buf = await fetchBinary(resolveAsset(engineInfo.fontBase || '/fonts/', name));
    var ms = +(performance.now() - tf0).toFixed(1);
    py.FS.writeFile('/fonts/' + name, buf);
    var tr = null;
    try {
      var entries = performance.getEntriesByType('resource').filter(function (e) {
        return e.name.indexOf('/fonts/' + name) >= 0 || e.name.indexOf('/fonts/' + encodeURIComponent(name)) >= 0;
      });
      var last = entries.length ? entries[entries.length - 1] : null;
      tr = (last && typeof last.transferSize === 'number') ? last.transferSize : null;
    } catch (ePerf) { /* ignore */ }
    if (typeof tr === 'number') transfer += tr;
    details.push({ name: name, bytes: buf.length, fetch_ms: ms, transfer_size: tr, source: 'fetch' });
  }
  return { details: details, ms: +(performance.now() - t0).toFixed(1), transfer: transfer, bytes: details.reduce(function (a, b) { return a + (b.bytes || 0); }, 0) };
}

async function doPrefsSync(id, params) {
  if (!py) throw { code: 'engine_not_ready', message: '引擎尚未就绪', detail: '' };
  var prefs = (params && params.prefs && typeof params.prefs === 'object') ? params.prefs : {};
  var fontsOn = prefs.fonts === true;
  var fontInfo = { details: [], ms: 0, transfer: 0, bytes: 0 };
  var envStr = null;
  try {
    await withFontLock(async function () {
      if (fontsOn) fontInfo = await ensureReviewFonts();
      envStr = pyCall('prefs_sync', { prefs: prefs });
    });
  } catch (eFont) {
    respondError(id, {
      code: 'fonts_fetch_failed',
      message: '字体母版加载失败：' + String((eFont && (eFont.message || eFont)) || '未知错误'),
      detail: 'prefs_sync fonts',
    });
    return;
  }
  var env = JSON.parse(envStr);
  if (!env || !env.ok) {
    respondError(id, (env && env.error) || { code: 'prefs_sync_failed', message: '偏好同步失败', detail: '' });
    return;
  }
  var res = env.result || {};
  res.fonts = fontsOn;
  res.font_details = fontInfo.details;
  res.fonts_fetch_ms = fontInfo.ms;
  res.fonts_master_bytes = fontInfo.bytes;
  res.fonts_transfer_size = fontInfo.transfer;
  if (fontsOn) coverFontsPromise = Promise.resolve(true);
  respond(id, res);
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
  if (coverMode === 'auto' && !fontsRequested) await ensureCoverFonts();
  var fontDetails = [];
  var fontsFetchMs = 0;
  var fontsTransferSize = 0;
  if (fontsRequested) {
    post({ v: 1, event: 'progress', id: id, stage: 'build', stageIndex: 3, name: 'fonts-fetch' });
    var fList = (engineInfo && Array.isArray(engineInfo.fonts)) ? engineInfo.fonts : [];
    var fNames = [];
    for (var fni = 0; fni < fList.length; fni++) {
      var fobj = fList[fni];
      fNames.push(typeof fobj === 'string' ? fobj : String(fobj && fobj.name || ''));
    }
    if (!fNames.length) fNames = ['NotoSerifCJKsc-Regular.otf', 'LXGWWenKai-Regular.ttf', 'HanaMinB.otf'];
    var tFonts0 = performance.now();
    py.FS.mkdirTree('/fonts');
    try {
      await withFontLock(async function () {
      for (var fi = 0; fi < fNames.length; fi++) {
        var fname = fNames[fi];
        if (!fname || fname.indexOf('..') >= 0 || fname.charAt(0) === '/' || fname.indexOf('/') >= 0) continue;
        var tf0 = performance.now();
        var fbuf = await fetchBinary(resolveAsset(engineInfo.fontBase || '/fonts/', fname));
        var fetchMs = +(performance.now() - tf0).toFixed(1);
        py.FS.writeFile('/fonts/' + fname, fbuf);
        var entries = [];
        try {
          entries = performance.getEntriesByType('resource').filter(function (e) {
            return e.name.indexOf('/fonts/' + fname) >= 0 || e.name.indexOf('/fonts/' + encodeURIComponent(fname)) >= 0;
          });
        } catch (ePerf) { /* ignore */ }
        var lastE = entries.length ? entries[entries.length - 1] : null;
        var tr = (lastE && typeof lastE.transferSize === 'number') ? lastE.transferSize : null;
        if (typeof tr === 'number') fontsTransferSize += tr;
        fontDetails.push({
          name: fname,
          bytes: fbuf.length,
          fetch_ms: fetchMs,
          transfer_size: tr,
          encoded_body_size: lastE ? lastE.encodedBodySize : null,
          decoded_body_size: lastE ? lastE.decodedBodySize : null,
        });
      }
      });
    } catch (eFont) {
      respondError(id, {
        code: 'fonts_fetch_failed',
        message: '字体母版加载失败：' + String((eFont && (eFont.message || eFont)) || '未知错误'),
        detail: 'font fetch failed',
      });
      return;
    }
    fontsFetchMs = +(performance.now() - tFonts0).toFixed(1);
    coverFontsPromise = Promise.resolve(true);
  }
  post({ v: 1, event: 'progress', id: id, stage: 'build', stageIndex: 3, name: 'building' });
  currentProgressId = id;
  currentProgressName = '';
  var t0 = performance.now();
  var buildParams = {
    sessionId: String(params.sessionId || ''),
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
  res.font_details = fontDetails;
  res.fonts_fetch_ms = fontsFetchMs;
  res.fonts_master_bytes = fontDetails.reduce(function (a, b) { return a + (b.bytes || 0); }, 0);
  res.fonts_transfer_size = fontsTransferSize;
  res.timings = res.timings || {};
  res.timings.fonts_fetch_ms = fontsFetchMs;
  res.timings.fonts_master_bytes = res.fonts_master_bytes;
  res.timings.fonts_transfer_size = fontsTransferSize;
  res.timings.worker_ms = +(performance.now() - t0).toFixed(1);
  post({ v: 1, event: 'progress', id: id, stage: 'built', name: '' });
  respond(id, res, transfer);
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
    if (msg.method === 'preview_cover') {
      if (!(params.opts && params.opts.source)) await ensureCoverFonts();
      await doSimple(id, 'preview_cover', params);
      return;
    }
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
      await doSimple(id, msg.method, params);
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

self.onmessage = function (ev) {
  var msg = ev.data;
  if (!msg || msg.v !== 1 || msg.id === undefined || msg.id === null) return;
  handleRequest(msg).catch(function (e) {
    respondError(msg.id, errorFromException(e, 'engine_error'));
  });
};
