  // ---------- 封面按钮 ----------
  //
  // 四个动作 + 一个（EPUB 导入才有的）「用原书封面」。
  // 「换一个」不是状态而是动作，所以它不亮；其余四个各自对应一种模式。


  // 「自动生成」第一下：从确定性起点拿一张（同一本书每次打开都是这张）。
  // 第二下起：**换一个** —— 队列里往后走一格，跳过这次已经看过的。
  // 这一下以前是断的：requestCoverPreview 从来没被传过 step=true，
  // 于是 cover.next_look() 永远够不着，「换一个」只是个挂在注释里的概念。
  // 现在按钮自己会改名，用户不用猜「再点一次会怎样」。
  state.el("btn-cover-auto").addEventListener("click", function () {
    if (!state.currentJob) { return; }
    if (state.coverState.mode === "auto" && state.coverState.lookKey) {
      requestCoverPreview(true);   // 换一个：往后走一格
      return;
    }
    // 从头开始：不传 look、不传 current，后端按书名给确定性起点。
    // （lookKey 只在自动款时非空，走到这里说明屏幕上不是自动封面。）
    state.coverState.mode = "auto";
    state.coverState.look = null;
    state.coverState.lookKey = "";
    state.coverState.seen = [];
    requestCoverPreview();
  });

  state.el("btn-cover-pick").addEventListener("click", function () {
    var a = api();
    if (!a || !state.currentJob) { return; }
    a.pick_cover(state.currentJob).then(function (res) {
      if (!res || res.cancelled) { return; }
      if (res.error) {
        showError("这张图用不了", res.error,
          { step: 4, stepName: "确认书名与封面", back: { view: "meta", label: "回上一步" } });
        return;
      }
      state.coverState.mode = "image";
      state.coverState.look = null;
      state.coverState.lookKey = "";
      if (res.data_url) { showCoverImage(res.data_url); }
      coverCap(res.name || "自己选的图");
      coverNote("");
      markCoverButtons();
    }).catch(function (err) {
      showError("选图失败", "没能打开图片选择框。",
        { step: 4, stepName: "确认书名与封面",
          detail: String(err), back: { view: "meta", label: "回上一步" } });
    });
  });

  state.el("btn-cover-none").addEventListener("click", function () {
    state.coverState.mode = "none";
    state.coverState.look = null;
    state.coverState.lookKey = "";
    showCoverEmpty();
    coverCap("");
    coverNote("");
    markCoverButtons();
  });

  // 「用原书封面」只在 EPUB 导入且原包真有封面时显示（renderMeta 里控制 hidden）。
  state.el("btn-cover-source").addEventListener("click", function () {
    if (!state.currentJob) { return; }
    requestSourceCover();
  });

  // ④ 页书名一改，封面上的字跟着改（防抖 400ms）。
  state.el("m-title").addEventListener("input", onTitleChanged);
  state.el("m-author").addEventListener("input", onAuthorChanged);
  // 窗口一变窄，原来放得下的书名可能就放不下了，得重新量一次。
  window.addEventListener("resize", function () {
    if (document.body.getAttribute("data-view") === "meta") { fitTitle(); }
  });
  // 手填输出目录时，收起的 summary 与清空叉都跟着变。
  state.el("m-outdir").addEventListener("input", function () {
    syncOutdirClear();
    syncMoreNote();
  });

