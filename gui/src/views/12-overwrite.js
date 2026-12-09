  // ---------- 同名覆盖弹窗（第二批）----------
  // 后端两段式：build 撞车时只回 needs_confirm + conflict，一个字节都不写；
  // 这里弹窗问人，按住 1000ms 确认后才带 confirm_overwrite 发起第二次调用。
  // 「换个位置」/ Esc / 点遮罩 = 什么都不做（第一趟本来就没写东西）。
  state.ovlConflict = null;
  state.ovlArmed = false;
  state.ovlTimer = null;
  state.ovlSwallow = false;

  // 两套文案：kind 由后端判，界面只按它挑字。
  state.OVL_COPY = {
    source: { line: "文件覆盖，当心！", hold: "删去原稿", toast: "原稿送进回收站，能捡回来" },
    product: { line: "发现同名文件，要覆盖吗？", hold: "覆盖旧的", toast: "旧书送进回收站，能捡回来" }
  };

  function ovlIsOpen() {
    var s = state.el("ovl");
    return !!(s && s.classList.contains("is-open"));
  }

  function ovlShowToast(on) {
    var t = state.el("ovl-toast");
    if (t) { t.classList.toggle("is-shown", !!on); }
  }

  function ovlSetArmed(on) {
    state.ovlArmed = !!on;
    var h = state.el("ovl-hold");
    if (h) { h.classList.toggle("armed", state.ovlArmed); }
  }

  function ovlStopHold() { if (state.ovlHold) { state.ovlHold.stop(); } }

  function openOverwrite(conflict) {
    var c = conflict || {};
    var kind = c.kind === "source" ? "source" : "product";
    var copy = state.OVL_COPY[kind];
    state.ovlConflict = { kind: kind, name: c.name || "", path: c.path || "" };
    state.el("ovl-line").textContent = copy.line;
    state.el("ovl-hold-label").textContent = copy.hold;
    state.el("ovl-toast").textContent = copy.toast;
    ovlSetArmed(false);
    ovlShowToast(false);
    var h = state.el("ovl-hold");
    if (h) { h.classList.remove("filling", "retract"); }
    state.el("ovl").classList.add("is-open");
    // 键盘用户先看到安全出口
    var ok = state.el("ovl-ok");
    if (ok) { ok.focus(); }
  }

  function closeOverwrite() {
    var s = state.el("ovl");
    if (s) { s.classList.remove("is-open"); }
    ovlStopHold();
    // 浮字**不归关窗管**：它常驻，只有撤销才收（稿上四条实测之一）。
  }

  // 关窗 + 收浮字：只在「换个位置」/ Esc / 点遮罩 / 构建结束时用。
  function ovlReset() {
    closeOverwrite();
    ovlSetArmed(false);
    ovlShowToast(false);
    state.ovlConflict = null;
  }

  (function () {
    var hold = state.el("ovl-hold");
    var scrim = state.el("ovl");
    var ok = state.el("ovl-ok");
    if (!hold || !scrim) { return; }

    // 左那颗：共享按住确认；视觉与回调仍为同名覆盖弹窗。
    state.ovlHold = makeHoldButton(hold, {
      isArmed: function () { return state.ovlArmed; },
      setArmed: ovlSetArmed,
      getSwallow: function () { return state.ovlSwallow; },
      setSwallow: function (on) { state.ovlSwallow = !!on; },
      setTimer: function (value) { state.ovlTimer = value; },
      onComplete: function () {
        ovlShowToast(true);            // 灌满那一下才浮出，之后常驻
        // 确认：关窗、**保留浮字**，带标记重新发起
        closeOverwrite();
        startBuild({ confirm_overwrite: true });
      },
      onUndo: function () {
        ovlShowToast(false);           // 撤销 = 唯一能让浮字收起的动作
      }
    });

    // 右那颗：点一下关窗。不换屏、不重试（第一趟本来就没写东西）。
    if (ok) {
      ok.addEventListener("click", function () {
        ovlReset();
        if (document.body.getAttribute("data-view") !== "meta") { setView("meta"); }
      });
    }

    // 点遮罩＝关；点弹窗本体不穿透
    scrim.addEventListener("mousedown", function (e) {
      if (e.target === scrim) { ovlReset(); }
    });
  })();

