
  // pywebview 注入的桥在 pywebviewready 之后才可用。所有调用前先等它。
  var state = { bridgeReady: undefined, pendingPath: undefined, currentJob: undefined, currentPayload: undefined, pollTimer: undefined, el: undefined, errBack: undefined, errReveal: undefined, errContinue: undefined, PRAYERS: undefined, busyKind: undefined, busyIdx: undefined, busyReturn: undefined, busyRevealTimer: undefined, busyRotateTimer: undefined, busyFadeTimer: undefined, activeJobId: undefined, bgFeed: undefined, bgFeedSeq: undefined, bgMode: undefined, bgStage: undefined, bgTimers: undefined, bgLive: undefined, bgSlots: undefined, bgKeepOut: undefined, bgQueues: undefined, bgGlyphIdx: undefined, BG_AREA0: undefined, bgRand: undefined, BG_GAPS: undefined, bgT0: undefined, rv: undefined, azw3Tick: undefined, coverState: undefined, TITLE_SIZES: undefined, titlePreviewTimer: undefined, prefState: undefined, prefHintTimer: undefined, delArmed: undefined, ovlConflict: undefined, ovlArmed: undefined, ovlTimer: undefined, ovlSwallow: undefined, ovlHold: undefined, OVL_COPY: undefined, aboutLinks: undefined, eggCount: undefined, eggLast: undefined, CTX_IDS: undefined, ctxTarget: undefined, rvWrap: undefined, DRAG_COLORS: undefined, bloomSeated: undefined, dropClearTimer: undefined, themeMode: undefined, THEME_ORDER: undefined, THEME_LABEL: undefined, THEME_ICONS: undefined, earlyApi: undefined };

  state.bridgeReady = false;
  state.pendingPath = null;   // 桥还没好时拖进来的文件先存这儿
  state.currentJob = null;
  state.currentPayload = null;
  state.pollTimer = null;

  state.el = function (id) { return document.getElementById(id); };

  function renderSharedIcons() {
    var SVG_NS = "http://www.w3.org/2000/svg";
    Array.prototype.forEach.call(document.querySelectorAll("svg[data-icon]"), function (svg) {
      var template = state.el("icon-" + svg.getAttribute("data-icon") + "-path");
      if (!template || !template.content.firstElementChild) { return; }
      // <template> 里的 <path> 被解析成 HTML 元素；直接 clone 进 <svg> 画不出来。
      // 必须建 SVG 命名空间的 path，再逐属性抄过去。
      var source = template.content.firstElementChild;
      var path = document.createElementNS(SVG_NS, source.tagName.toLowerCase());
      Array.prototype.forEach.call(source.attributes, function (attr) {
        path.setAttribute(attr.name, attr.value);
      });
      svg.appendChild(path);
    });
  }
  renderSharedIcons();

  // Shared hold-to-confirm. Components provide armed access, callbacks and
  // visual details; the hold duration and pointer/cancel/release mechanics
  // live only here. Size, letter-spacing, fill color and `.t` remain per button.
  function makeHoldButton(hold, options) {
    options = options || {};
    var timer = null;
    var swallow = false;
    var fillingClass = options.fillingClass || "filling";
    var retractClass = options.retractClass || "retract";
    var isArmed = options.isArmed || function () { return false; };
    var setArmed = options.setArmed || function () {};
    var getSwallow = options.getSwallow || function () { return swallow; };
    var setSwallowState = options.setSwallow || function (on) { swallow = on; };

    function setSwallow(on) { setSwallowState(!!on); }
    function setTimer(value) {
      timer = value;
      if (options.setTimer) { options.setTimer(value); }
    }
    function clearTimer() {
      if (timer) { window.clearTimeout(timer); }
      setTimer(null);
    }
    function stop() {
      clearTimer();
      hold.classList.remove(fillingClass);
      hold.classList.add(retractClass);
      window.setTimeout(function () { hold.classList.remove(retractClass); }, 220);
      if (!isArmed() && options.onStopWhenDisarmed) { options.onStopWhenDisarmed(); }
    }
    function release() {
      if (timer) { stop(); }
      if (getSwallow()) { window.setTimeout(function () { setSwallow(false); }, 260); }
    }

    hold.addEventListener("pointerdown", function (ev) {
      if (isArmed()) { return; }               // armed 时点击走 click 撤销
      if (ev.preventDefault) { ev.preventDefault(); }
      try { hold.setPointerCapture(ev.pointerId); } catch (err) {}
      hold.classList.remove(retractClass);
      hold.classList.add(fillingClass);
      if (options.onStart) { options.onStart(); }
      var scheduledTimer = window.setTimeout(function () {
        setTimer(null);
        hold.classList.remove(fillingClass);
        setArmed(true);
        setSwallow(true);
        if (options.onComplete) { options.onComplete(); }
      }, 1000);
      setTimer(scheduledTimer);
    });
    hold.addEventListener("pointerup", release);
    hold.addEventListener("pointercancel", release);
    hold.addEventListener("pointerleave", function () { if (timer) { stop(); } });
    hold.addEventListener("click", function () {
      if (getSwallow()) { setSwallow(false); return; }
      if (!isArmed()) { return; }
      setArmed(false);
      hold.classList.remove(fillingClass);
      if (options.onUndo) { options.onUndo(); }
    });

    return { stop: stop };
  }

  function setView(name) {
    // 离开这一屏就把它的定时器全掐掉，否则轮换文案会一直在后台跑。
    if (name !== "busy") { busyLeave(); }
    // 右键菜单是 fixed 浮层，换屏时必须跟着收，否则会悬在下一屏上。
    ctxClose();
    document.body.setAttribute("data-view", name);
  }

  function text(node, s) { node.textContent = s; }

  function num(n) {
    return (n === null || n === undefined || n === "") ? "—" : Number(n).toLocaleString("zh-CN");
  }

