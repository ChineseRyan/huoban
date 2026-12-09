  // ---------- 关于 ----------
  // 2026-11-14 落地 v2 后这一屏多了页脚（两条外链 + 「请喝杯茶」），
  // 但出口不变：Esc、点空白处。规则只有一条，讲一次就懂。
  // 唯一的变化是印面：它现在要接彩蛋的连点（条目里定的骨架），
  // 所以点印面不再关页 —— 否则连点 7 次永远凑不满。

  function openAbout() { setView("about"); }

  function closeAbout() {
    // 入口只有 ① 首页一处，所以退回哪一屏是确定的，不用记来源。
    setView("drop");
  }

  // 页脚三条去向全部经 js_api 走系统浏览器（方案 C）：地址由 about_links() 给，
  // 这里不出现任何 URL 字面量 —— tests/test_gui.py 的 case_ui_has_no_external_links 钉着这条。
  state.aboutLinks = null;

  function openAboutUrl(key) {
    if (!state.aboutLinks || !state.aboutLinks[key]) { return; }
    var a = api();
    if (!a || !a.open_url) { return; }
    a.open_url(state.aboutLinks[key]).catch(function () {});
  }

  function stopAndOpen(key) {
    return function (e) {
      e.preventDefault();
      e.stopPropagation();
      openAboutUrl(key);
    };
  }

  state.el("ab-link-xhs").addEventListener("click", stopAndOpen("xiaohongshu"));
  state.el("ab-link-gh").addEventListener("click", stopAndOpen("github"));
  state.el("ab-btn-donate").addEventListener("click", stopAndOpen("ifdian"));
  // 二维码本身不是按钮：点它既不关关于页，也不弹浏览器。
  state.el("ab-donate").addEventListener("click", function (e) { e.stopPropagation(); });

  // 彩蛋骨架（2026-11-14 定：本版只留口子，不做可见效果）。
  // 印面可点但不给任何视觉提示（不加光标变化、不弹提示）；1.5 秒内连点 7 次算触发。
  state.eggCount = 0;
  state.eggLast = 0;
  state.el("ab-mark").addEventListener("click", function (e) {
    e.stopPropagation();
    var now = Date.now();
    state.eggCount = (now - state.eggLast > 1500) ? 1 : state.eggCount + 1;
    state.eggLast = now;
    if (state.eggCount >= 7) {
      state.eggCount = 0;
      // 口子：彩蛋形式定了再从这儿接，别自己设计。
      document.body.setAttribute("data-egg", "1");
    }
  });

  state.el("btn-about").addEventListener("click", function (e) {
    // #btn-about 挂在 #view-drop 里面、但不在 #drop-area 里面 —— 后者自己接
    // click 弹文件选择框。这一行是双保险：将来谁把它挪进去了也不会连弹两次。
    e.stopPropagation();
    openAbout();
  });

  state.el("view-about").addEventListener("click", closeAbout);

  window.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" && e.keyCode !== 27) { return; }
    // 覆盖弹窗盖在任何一屏之上：先关它（第一趟什么都没写，关掉＝不覆盖）。
    if (ovlIsOpen()) { ovlReset(); return; }
    var view = document.body.getAttribute("data-view");
    // 只有「浮层式」的两屏吃 Esc：关于页与偏好页。别的页 Esc 不该乱跳。
    if (view !== "about" && view !== "prefs") { return; }
    if (view === "prefs") { closePrefs(); return; }
    closeAbout();
  });

  // 「换一个文件」/「回上一步」。前者清会话（这次不要了），后者只是退一屏
  // —— 后者是这一页最后一次改动里最要紧的一处：打包失败的成品还没出来，
  // 可书名、封面、输出目录都在，退回去就能改，不该把这一场会话扔掉。
  state.el("btn-back").addEventListener("click", function () {
    if (state.errBack) {
      setView(state.errBack.view);
      return;
    }
    state.currentJob = null;
    state.currentPayload = null;
    setView("drop");
  });

  state.el("btn-err-reveal").addEventListener("click", function () {
    var a = api();
    if (!a || !state.errReveal) { return; }
    a.reveal_in_explorer(state.errReveal).catch(function () {});
  });

  // 「仍然继续」：函数由 showError 那一次调用给，没有给就是 hidden，
  // 所以这里不用再判一次"该不该出现"，按钮自己不会亮。
  state.el("btn-err-continue").addEventListener("click", function () {
    var fn = state.errContinue;
    if (fn) { fn(); }
  });

  // ② 页「复核」：进 ③ 校样页。这一步以前是断的 —— renderReview 有定义、
  // setView("review") 也只在它内部被调，于是按钮永远没有反应，
  // 而按钮明明显示着可点。46 处监听里就少了这一根线。
  state.el("btn-review").addEventListener("click", function () {
    var a = api();
    if (!a || !state.currentJob) { return; }
    // 不起处理中那一屏：review() 是同步返回的（清单算一次挂在会话上，
    // 实测 30ms 量级）。为它闪一屏动画反而像卡了一下。
    Promise.resolve(a.review(state.currentJob)).then(function (res) {
      if (!res || res.error) {
        showError("打不开复核页", (res && res.error) || "后端没有给出复核数据。",
          { step: 3, stepName: "复核删改", back: { view: "result", label: "回上一步" } });
        return;
      }
      renderReview(res);
    }).catch(function (err) {
      showError("打不开复核页", "没能打开复核页。刚才那些改动都还在。",
        { step: 3, stepName: "复核删改", back: { view: "result", label: "回上一步" },
          detail: String(err) });
    });
  });

  // ② 页「取消」：这本书不要了。产物已经落盘，先让后端收进回收站再回首页
  // —— 与 ② 处理中的取消同一个语义：取消 = 这次没发生。
  // 不 await：收摊是后端的事，界面该立刻回到首页，不该等一个"正在取消"。
  state.el("btn-discard").addEventListener("click", function () {
    var jid = state.currentJob;
    state.currentJob = null;
    state.currentPayload = null;
    var a = api();
    if (a && jid) { a.discard(jid).catch(function () {}); }
    setView("drop");
  });

  // ② 页「打包 EPUB」：进 ④ 元数据页（G2 已接上，这里不再是占位）。
  state.el("btn-epub").addEventListener("click", function () {
    if (!state.currentPayload) { return; }
    renderMeta(state.currentPayload);
  });

  state.el("btn-meta-back").addEventListener("click", function () {
    // 改样之后 currentPayload 已经换成新的一份，回上一页要重画 ③ 页。
    if (state.currentPayload) { render(state.currentPayload); }
  });

  // AZW3 那个勾「已勾但不可取消」时，吃掉点击：不改状态、不发请求、不给提示。
  // 三处都要拦，缺一处就能被绕过去：
  //   · input 的 click/keydown —— 直接点那个小方块、或键盘敲空格；
  //   · label 的 click —— 点说明文字，label 会把点击转给关联的 input；
  //   · change 兜底把值摆回去 —— 万一有别的路径改了它。
  // 全部只在 locked 时生效；能力缺失走 disabled，浏览器自己就不让点。
  (function () {
    var box = state.el("m-azw3");
    var row = state.el("m-azw3-row");
    if (!box) { return; }
    function lockedNow() { return state.azw3Tick.locked && !box.disabled; }
    function swallow(ev) {
      if (!lockedNow()) { return; }
      ev.preventDefault();
      ev.stopPropagation();
      box.checked = !!state.azw3Tick.checked;
      return false;
    }
    box.addEventListener("click", swallow, true);
    box.addEventListener("keydown", swallow, true);
    box.addEventListener("change", function () {
      if (lockedNow()) { box.checked = !!state.azw3Tick.checked; }
    });
    if (row) { row.addEventListener("click", swallow, true); }
  })();

  state.el("btn-build").addEventListener("click", function () {
    startBuild();
  });

