  // ---------- ④ 封面 ----------

  // 封面状态。2026-10-28 按试用反馈重做：
  // 原来分"程序化版式"和"用一张画"两条互斥的路，还要用户先理解这个区别。
  // 这个判断是对的 —— 对使用者来说都是"这本书能长的样子"，分路是我们的实现细节，
  // 不该漏到界面上。
  // 现在只有一个队列（后端 cover.all_looks），界面只留四个动作：
  // 自动生成 / 换一个 / 打开图片 / 不要封面；EPUB 自带封面时多一个「用原书封面」。
  //
  // `seen` 记这次会话里给过哪些，让「换一个」优先给没见过的；
  // 全都看过了后端按队列顺序接着转，不会卡在原地。
  state.coverState = { mode: "none", look: null, lookKey: "", seen: [] };

  // 版式名压在画面下沿（贴着画，不另起一行自报家门）。右下角那个「3 / 45」
  // 按试用反馈删了：知道一共有 45 种只会让人想去数还剩几种，对选封面没帮助。
  function coverCap(name) {
    var cap = state.el("cover-cap");
    if (!cap) { return; }
    state.el("cover-cap-name").textContent = name || "";
    cap.hidden = !name;
  }

  // 临时提示条：只说坏消息（画不出来、读不出原书封面）。好消息不占地方。
  function coverNote(msg) {
    var n = state.el("cover-note");
    if (!n) { return; }
    n.textContent = msg || "";
    n.hidden = !msg;
  }

  // 「更多选项」收起时，summary 上要能看出成品会落在哪个目录。
  // 与偏好页共用 fitMiddle() 按实际可用宽度截断；完整路径放在 title，
  // 展开后的输入框与偏好页输出目录仍提供完整路径。
  function syncMoreNote() {
    var note = state.el("more-note");
    if (!note) { return; }
    var dir = state.el("m-outdir").value.trim();
    if (dir) { fitMiddle(note, dir, "输出到 "); }
    else { note.textContent = ""; }
    note.title = dir || "";
  }

  // ④ 页「输出到」的清空叉：有值才出，空 = 跟随偏好（不动偏好文件）。
  function syncOutdirClear() {
    var inp = state.el("m-outdir");
    var clear = state.el("m-outdir-clear");
    if (!inp || !clear) { return; }
    clear.hidden = inp.value.trim() === "";
  }

  function showCoverImage(dataUrl) {
    var frame = state.el("cover-frame");
    frame.innerHTML = "";
    var img = document.createElement("img");
    img.src = dataUrl;
    img.alt = "封面预览";
    frame.appendChild(img);
  }

  function showCoverEmpty() {
    renderCoverEmpty(state.el("cover-frame"));
  }

  // ④ 页书名改了就重新出一次预览：封面上的字必须跟着改。
  // 书名只有一个 input，而 input 不换行：长一点的书名在窄窗口会被活活切掉
  // （实测 720×520：14 个字 → scrollWidth 424，可宽度只有 352）。
  // 这里不用省略号 —— 书名决定成品文件名，切掉了等于让人看不见自己要做出一本什么书。
  // 按档降字号：36 是主角的号，24 是还读得清的底线，再长也只能横着滚（有光标可拖）。
  state.TITLE_SIZES = [36, 33, 30, 27, 24];
  function fitTitle() {
    var t = state.el("m-title");
    if (!t) { return; }
    t.style.fontSize = "";
    for (var i = 1; i < state.TITLE_SIZES.length; i++) {
      if (t.scrollWidth <= t.clientWidth + 1) { break; }
      t.style.fontSize = state.TITLE_SIZES[i] + "px";
    }
  }

  // 用 400ms 防抖 —— 每敲一个字就画一张 1200×1600 太浪费。
  state.titlePreviewTimer = null;
  function scheduleCoverPreview() {
    if (state.coverState.mode !== "auto" && state.coverState.mode !== "source") return;
    if (state.titlePreviewTimer) clearTimeout(state.titlePreviewTimer);
    state.titlePreviewTimer = setTimeout(function () {
      state.titlePreviewTimer = null;
      if (state.coverState.mode === "auto") requestCoverPreview(false);
      else if (state.coverState.mode === "source") requestSourceCover();
    }, 400);
  }
  // 书名要先按长度降字号（大字在窄格里会溢出），再重画封面。
  function onTitleChanged() {
    fitTitle();
    scheduleCoverPreview();
  }
  // 作者只进封面，不影响字号。
  function onAuthorChanged() {
    scheduleCoverPreview();
  }

  // step=true 是"换一个"，false 是"在当前这张上重画"（改书名/作者触发）。
  // 两种都要把屏幕上当前那张一起发给后端：不带的话后端只认队列第一项，
  // 用户换了几个封面再改书名，画面就跳回第一张（试用反馈第 1 条）。
  function requestCoverPreview(step) {
    var a = api();
    var opts = {
      title: state.el("m-title").value.trim(),
      author: state.el("m-author").value.trim()
    };
    if (state.coverState.look) { opts.look = state.coverState.look; }
    if (step) {
      opts.step = true;
      opts.current = state.coverState.lookKey || "";
      opts.seen = state.coverState.seen;
    }
    var sent = opts;
    a.preview_cover(state.currentJob, opts).then(function (res) {
      if (!res || res.error) {
        showCoverEmpty();
        coverCap("");
        coverNote((res && res.error) || "封面没画出来");
        return;
      }
      state.coverState.mode = "auto";
      // 后端没回 look 时留着发出去那份，别把状态清空 —— 下一次重画还要用它。
      state.coverState.look = res.look || sent.look || null;
      state.coverState.lookKey = res.look_key || "";
      if (state.coverState.lookKey && state.coverState.seen.indexOf(state.coverState.lookKey) < 0) {
        state.coverState.seen.push(state.coverState.lookKey);
      }
      if (res.data_url) { showCoverImage(res.data_url); }
      coverCap(res.look_name || "");
      coverNote("");
      markCoverButtons();
    }).catch(function (err) {
      coverNote("封面预览没刷新出来：" + String(err || ""));
    });
  }

  function requestSourceCover() {
    var a = api();
    a.preview_cover(state.currentJob, { source: true }).then(function (res) {
      if (!res || res.error) {
        showCoverEmpty();
        coverCap("");
        coverNote("原书封面读不出来");
        return;
      }
      state.coverState.mode = "source";
      state.coverState.look = null;
      state.coverState.lookKey = "";
      if (res.data_url) { showCoverImage(res.data_url); }
      coverCap("原书封面");
      coverNote("");
      markCoverButtons();
    });
  }

  function markCoverButtons() {
    // 已经有自动封面时，这颗按钮的下一个动作是「换一个」——
    // 文案跟着变，省得人去猜「再点一次会给我一张一样的吗」。
    state.el("btn-cover-auto").textContent =
      (state.coverState.mode === "auto" && state.coverState.lookKey) ? "换一个" : "自动生成";
    state.el("btn-cover-auto").classList.toggle("on", state.coverState.mode === "auto");
    state.el("btn-cover-pick").classList.toggle("on", state.coverState.mode === "image");
    state.el("btn-cover-none").classList.toggle("on", state.coverState.mode === "none");
    var src = state.el("btn-cover-source");
    if (src) src.classList.toggle("on", state.coverState.mode === "source");
  }

