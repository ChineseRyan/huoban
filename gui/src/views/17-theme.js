  // ---------- 主题：跟随系统 / 固定深 / 固定浅 ----------
  //
  // 三态由 <html data-theme="system|dark|light"> 记，另外用 data-dark="1|0"
  // 把"当前到底是不是深色"算出来交给 CSS —— CSS 只认 data-dark，
  // 这样"固定浅色"在系统是深色时也真的浅（只认 media query 做不到）。
  //
  // 为什么要存：用户明确要"跟随系统"。跟随系统意味着用户改了系统主题要跟着变，
  // 而 WebView2 的 matchMedia 不会主动通知我们 —— 靠打开窗口时读一次 + 切换时读一次，
  // 够用（这个应用不会长时间挂着等主题变化）。三档都由后端 prefs.json 保留。
  state.themeMode = "system";
  state.THEME_ORDER = ["system", "dark", "light"];
  state.THEME_LABEL = { system: "跟随系统", dark: "深色", light: "浅色" };
  state.THEME_ICONS = {
    light: '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"><path d="M8 1.6v1.5M8 12.9v1.5M1.6 8h1.5M12.9 8h1.5M3.5 3.5l1 1M11.5 11.5l1 1M12.5 3.5l-1 1M4.5 11.5l-1 1"/><circle cx="8" cy="8" r="2.9"/></svg>',
    dark: '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"><path d="M13.4 9.6A5.6 5.6 0 0 1 6.4 2.6a5.7 5.7 0 1 0 7 7z"/></svg>',
    system: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v2"/><path d="M14.837 16.385a6 6 0 1 1-7.223-7.222c.624-.147.97.66.715 1.248a4 4 0 0 0 5.26 5.259c.589-.255 1.396.09 1.248.715"/><path d="M16 12a4 4 0 0 0-4-4"/><path d="M19 5l-1.256 1.256"/><path d="M20 12h2"/></svg>'
  };

  function verifyRequiredFont() {
    var root = document.documentElement;
    root.setAttribute("data-font-status", "checking");
    if (!document.fonts || !document.fonts.check || !document.fonts.ready) {
      root.setAttribute("data-font-status", "unsupported");
      console.error("活板：document.fonts 不可用，内置字体无法验证；已退回系统字体。");
      return;
    }
    document.fonts.ready.then(function () {
      var loaded = document.fonts.check('13.5px "Noto Serif SC"');
      root.setAttribute("data-font-status", loaded ? "loaded" : "missing");
      if (!loaded) {
        console.error("活板：内置 Noto Serif SC 未加载；已退回系统字体。检查 gui/ + ../fonts 路径与 app.py url= 加载方式。");
      }
    }).catch(function (err) {
      root.setAttribute("data-font-status", "missing");
      console.error("活板：字体加载检查失败；已退回系统字体。", err);
    });
  }

  function prefersDark() {
    try {
      return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    } catch (e) { return false; }
  }

  function readTheme() { return state.themeMode; }

  function normalizeTheme(mode) {
    return mode === "dark" || mode === "light" || mode === "system" ? mode : "system";
  }

  function applyTheme(mode) {
    mode = normalizeTheme(mode);
    var dark = mode === "dark" || (mode === "system" && prefersDark());
    document.documentElement.setAttribute("data-theme", mode);
    document.documentElement.setAttribute("data-dark", dark ? "1" : "0");
    var btn = state.el("btn-theme");
    if (btn) {
      btn.title = "主题：" + state.THEME_LABEL[mode] + "（点一下换一个）";
      btn.setAttribute("aria-label", btn.title);
      // 图标本身就是当前状态的说明：太阳＝固定浅，月亮＝固定深，日月合璧＝跟随系统。
      btn.innerHTML = state.THEME_ICONS[mode];
    }
  }

  function restoreSavedTheme(info) {
    var savedTheme = info && (info.theme || (info.prefs && info.prefs.theme));
    if (savedTheme) {
      state.themeMode = normalizeTheme(savedTheme);
      applyTheme(state.themeMode);   // 页面显形前就恢复 data-dark，避免首屏闪烁。
    }
  }

  function persistTheme(mode) {
    if (state.prefState) { state.prefState.theme = mode; }
    var a = api();
    if (!a || !a.prefs_save) { return; }
    a.prefs_save({ theme: mode }).then(function (res) {
      if (!res || !res.ok) { prefHint("偏好没能存下来，这次的改动只在本次运行有效"); }
      else { prefHint(""); }
    }).catch(function () {
      prefHint("偏好没能存下来，这次的改动只在本次运行有效");
    });
  }

  function cycleTheme() {
    var i = state.THEME_ORDER.indexOf(readTheme());
    if (i < 0) { i = 0; }
    state.themeMode = state.THEME_ORDER[(i + 1) % state.THEME_ORDER.length];
    applyTheme(state.themeMode);
    persistTheme(state.themeMode);   // 每次切换立即异步写盘，不等退出。
  }

  // 系统主题变了（且我们是"跟随系统"）就重算一次。
  try {
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      var onScheme = function () { if (readTheme() === "system") { applyTheme("system"); } };
      if (mq.addEventListener) { mq.addEventListener("change", onScheme); }
      else if (mq.addListener) { mq.addListener(onScheme); }
    }
  } catch (e) { /* 老 WebView 没有 matchMedia，跟随系统就退化成浅色 */ }

  applyTheme(readTheme());
  verifyRequiredFont();
  if (state.el("btn-theme")) { state.el("btn-theme").addEventListener("click", cycleTheme); }

  // WebView2 已注入时尽早恢复；否则等下面的 pywebviewready。两路都只做同一件事。
  state.earlyApi = api();
  if (state.earlyApi && state.earlyApi.app_info) {
    state.earlyApi.app_info().then(restoreSavedTheme).catch(function () { /* pywebviewready 仍可恢复。 */ });
  }

  window.addEventListener("pywebviewready", function () {
    state.bridgeReady = true;
    var a = api();
    if (a && a.app_info) {
      a.app_info().then(function (info) {
        restoreSavedTheme(info);
        // 版本号在界面上只出现在一个地方：关于页。决定4 撤掉的是顶栏
        // 每屏都要挂的那个版本号 —— 「这是什么程序」一辈子问一次，
        // 问的时候翻到牌记上看，别的时候它不该占版面。
        if (info && info.version) {
          var v = state.el("ab-ver");
          if (v) { v.textContent = info.version; }
        }
        // AZW3 是内置能力（自研 KF8），不再有「本机没装 Calibre」那条置灰分支。
        // ④ 页那个勾的初值：偏好是「只出 AZW3 / EPUB+AZW3」时该勾上，
        // 「EPUB」档不勾。规则在 gui/prefs.py 的 azw3_checkbox() 一处实现，
        // 界面只接值 —— 早先写死 false，偏好选「两个都要」的用户拿不到 AZW3。
        // 拿不到这个键（老后端）就保持默认 {false,false}，行为与 0.4.0 之前一致。
        if (info && info.azw3_tick) {
          state.azw3Tick = {
            checked: !!info.azw3_tick.checked,
            locked: !!info.azw3_tick.locked
          };
        }
        applyAzw3Tick();
        // 偏好页五项：启动时一次拿全，打开偏好页时再刷一次（别人改过文件也不会显示旧值）。
        if (info && info.prefs) {
          state.prefState = info.prefs;
          drawPrefs();
        }
      }).catch(function () { /* 版本号拿不到就不显示，不值得为此报错 */ });
    }
    // 关于页三条地址由后端给（白名单单源，ui.html 里不写死 URL）。
    // 拿不到就保持页脚隐藏 —— 点了没反应的死链比不显示更糟。
    if (a && a.about_links) {
      a.about_links().then(function (res) {
        if (!res || !res.links) { return; }
        var l = res.links;
        if (!l.xiaohongshu || !l.github || !l.ifdian) { return; }
        state.aboutLinks = l;
        var f = state.el("ab-footer");
        if (f) { f.hidden = false; }
      }).catch(function () {});
    }
    if (state.pendingPath) {
      var p = state.pendingPath;
      state.pendingPath = null;
      startImport(p);
    }
  }, false);
