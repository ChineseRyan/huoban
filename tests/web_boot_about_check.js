/* 回归用例：网页版关于页数据由构建时注入的静态配置直接应答，不启动 worker/Pyodide。 */
const fs = require('fs');
const vm = require('vm');

const bootPath = process.argv[2];
if (!bootPath) {
  console.error('缺少 boot.js 路径');
  process.exit(2);
}

let workerStarts = 0;
const opened = [];
const store = new Map([
  ['huoban.web.prefs.v1', JSON.stringify({ format: 'azw3', theme: 'dark', fonts: false })],
]);

const window = {
  HUOBAN_WEB_CONFIG: {
    buildId: 'testbuild',
    workerUrl: '/base/web/worker.js',
    pyodideBase: '/base/pyodide/',
    manifestUrl: '/base/web/manifest.json',
    about: {
      version: '9.8.7',
      maxInputMb: 50,
      azw3: true,
      links: {
        xiaohongshu: 'https://example.test/x',
        github: 'https://example.test/g',
        ifdian: 'https://example.test/i',
      },
      azw3Ticks: {
        epub: { checked: false, locked: false },
        'epub+azw3': { checked: true, locked: false },
        azw3: { checked: true, locked: true },
      },
    },
  },
  localStorage: {
    getItem(key) { return store.has(key) ? store.get(key) : null; },
    setItem(key, value) { store.set(String(key), String(value)); },
  },
  addEventListener() {},
  dispatchEvent() {},
  open(url) { opened.push(url); },
};

const timers = [];
const sandbox = {
  window,
  document: { readyState: 'complete', addEventListener() {}, body: {} },
  location: { href: 'https://example.test/base/index.html' },
  navigator: { onLine: true },
  URL,
  Worker: function () {
    workerStarts += 1;
    throw new Error('worker 不应在关于页 API 调用时启动');
  },
  setTimeout(fn) { timers.push(fn); return timers.length; },
  clearTimeout() {},
  console,
  Promise,
  Map,
  Event: function (type) { this.type = type; },
};
sandbox.globalThis = sandbox;

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

vm.runInNewContext(fs.readFileSync(bootPath, 'utf8'), sandbox, { filename: bootPath });

(async function () {
  const api = window.pywebview.api;
  assert(api && api.app_info && api.about_links, 'boot 没有暴露关于页 API');

  const info = await api.app_info();
  assert(info.version === '9.8.7', '版本号没有直接返回：' + JSON.stringify(info));
  assert(info.max_input_mb === 50, 'max_input_mb 不对：' + JSON.stringify(info));
  assert(info.web === true && info.azw3 === true, 'web/azw3 字段不对：' + JSON.stringify(info));
  assert(info.prefs && info.prefs.format === 'azw3' && info.prefs.theme === 'dark', '网页偏好没有并回：' + JSON.stringify(info));
  assert(info.azw3_tick && info.azw3_tick.checked === true && info.azw3_tick.locked === true,
    'azw3_tick 不对：' + JSON.stringify(info));
  assert(info.capabilities && info.capabilities.web === true, 'capabilities 丢失');

  const linksRes = await api.about_links();
  assert(linksRes && linksRes.links, '外链没有返回：' + JSON.stringify(linksRes));
  assert(linksRes.links.github === 'https://example.test/g', '外链内容不对：' + JSON.stringify(linksRes));
  assert(workerStarts === 0, 'app_info/about_links 启动了 worker，次数=' + workerStarts);

  const status = window.HuobanWeb.getStatus();
  assert(status.aboutLinksLoaded === true, '关于页外链没有在启动时缓存');

  const bad = await api.open_url('https://evil.example/');
  assert(bad && bad.error, '非法地址未被白名单拦截：' + JSON.stringify(bad));
  const ok = await api.open_url('https://example.test/x');
  assert(ok && ok.ok === true, '白名单地址没有放行：' + JSON.stringify(ok));
  assert(opened.length === 1 && opened[0] === 'https://example.test/x', 'window.open 收到：' + JSON.stringify(opened));

  console.log('ok web boot about no worker');

  // 首屏就绪后应自动排一次后台预热（建 worker），且只排一次。
  for (let round = 0; round < 4; round++) {
    const batch = timers.splice(0);
    for (const fn of batch) fn();
    await new Promise(function (resolve) { setImmediate(resolve); });
  }
  assert(workerStarts === 1, '进入网页后没有在后台启动 worker 预热，次数=' + workerStarts);
  assert(timers.length === 0, '后台预热重复排了定时器：' + timers.length);
  console.log('ok web boot warmup starts worker');
})().catch(function (err) {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
