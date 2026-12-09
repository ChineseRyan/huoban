  // ---------- ② 处理中：进出 ----------

  function busyLeave() {
    if (state.busyRevealTimer) { clearTimeout(state.busyRevealTimer); state.busyRevealTimer = null; }
    if (state.busyRotateTimer) { clearTimeout(state.busyRotateTimer); state.busyRotateTimer = null; }
    if (state.busyFadeTimer) { clearTimeout(state.busyFadeTimer); state.busyFadeTimer = null; }
    bgStop();
    var f = state.el("busy-fore");
    if (f) { f.classList.remove("on"); }
    var ln = state.el("busy-line");
    if (ln) { ln.classList.remove("on"); }
    var c = state.el("btn-cancel");
    if (c) { c.classList.remove("on"); }
  }

  // 前 1.1 秒整屏空白（决定9）：清洗快的时候这一屏根本不该被看见。
  function busyEnter(kind, title, back) {
    busyLeave();
    state.busyKind = state.PRAYERS[kind] ? kind : "import";
    state.busyIdx = 0;
    state.busyReturn = back || "drop";
    state.activeJobId = null;
    var nm = state.el("busy-name");
    nm.textContent = title || "";
    nm.hidden = !title;
    var ln = state.el("busy-line");
    ln.textContent = "";
    ln.classList.remove("on");
    setView("busy");
    // 付梓是最后一道工序，演压缩字模；其余三种都在动纸上的字。
    bgStart(state.busyKind === "build" ? "ink" : "clean");
    state.busyRevealTimer = setTimeout(function () {
      state.busyRevealTimer = null;
      state.el("busy-fore").classList.add("on");
      state.el("btn-cancel").classList.add("on");
      busySay(0);
    }, 1100);
  }

  // 一句话不是"换"上去的，是淡进淡出的：8.4 秒一句，太快就是跑马灯，
  // 人还没读完就换了。
  function busySay(i) {
    var list = state.PRAYERS[state.busyKind] || state.PRAYERS.import;
    state.busyIdx = i % list.length;
    var ln = state.el("busy-line");
    ln.textContent = list[state.busyIdx];
    ln.classList.add("on");
    state.busyRotateTimer = setTimeout(function () {
      ln.classList.remove("on");
      state.busyFadeTimer = setTimeout(function () {
        state.busyFadeTimer = null;
        busySay(state.busyIdx + 1);
      }, 900);
    }, 8400);
  }


  // 文件名去掉目录、去掉扩展名 —— 路径不是必要信息（决定8），
  // 用户刚给过；他认得的是书名。
  function metaTitle() {
    var m = state.currentPayload && state.currentPayload.meta;
    return (m && m.title) || "";
  }

  function bookNameOf(path) {
    var s = String(path || "");
    var i = Math.max(s.lastIndexOf("/"), s.lastIndexOf(String.fromCharCode(92)));
    if (i >= 0) { s = s.slice(i + 1); }
    return s.replace(/\.[^.]+$/, "");
  }

  function startImport(path) {
    if (!path) { return; }
    // 新的一本书：忘掉上一次「用户动过字体勾」，初值重新按偏好刷新
    // （上一本的临时覆盖不许带到下一本）。
    // 重置会话不用单独清 —— 回首页之后要再进 ④ 页只能靠下一次 startImport。
    var a = api();
    if (!a) {
      // 桥还没注入完：先记下来，等 pywebviewready 再发。丢文件比报错更让人困惑。
      state.pendingPath = path;
      return;
    }
    stopPolling();
    // 等待页要飘这本书自己的话：拖入的同时只读取几行真内容（不耽误清洗）。
    // 后端没有这个方法、或读不出内容时，这一屏宁可安静也不飘假样例。
    var seq = ++state.bgFeedSeq;
    state.bgFeed = null;
    busyEnter("import", bookNameOf(path), "drop");
    Promise.resolve(a.import_excerpt ? a.import_excerpt(path) : null)
      .then(function (feed) {
        if (seq !== state.bgFeedSeq) { return; }   // 又拖了别的书：别让新屏飘旧书的话
        state.bgFeed = normalizeFeed(feed);
        state.bgQueues = { drop: [], merge: [] };  // 换了内容源，重新洗牌
      })
      .catch(function () { /* 取不到就安静，不必打扰用户 */ });
    a.import_file(path).then(function (res) {
      if (!res || !res.job_id) {
        showError("没能开始", (res && res.error) || "后端没有给出任务号。",
          { step: 2, stepName: "看清洗结果" });
        return;
      }
      state.currentJob = res.job_id;
      state.activeJobId = res.job_id;
      poll(state.currentJob);
    }).catch(function (err) {
      showError("没能开始", "这本书没能交到清洗那一步。\n\n换个文件再试一次。",
        { step: 2, stepName: "看清洗结果", detail: String(err) });
    });
  }

  // 错误页「仍然继续」：只在后端把这次失败标成"默认拒收、但用户可以硬来"时才出现
  // （目前只有整本糊行）。后端 force_import 拿这个 jobId 找回同一个 Session、挂上旗子
  // 再洗一遍；界面这边照正常导入重新走忙碌屏和轮询，不特殊对待 —— 出口是口子，不是另一条流程。
  function forceImport(jobId) {
    if (!jobId) { return; }
    var a = api();
    if (!a) {
      showError("程序没有启动完整", "窗口和程序之间没有连上。重启一次就好。",
        { step: 2, stepName: "看清洗结果",
          detail: "pywebview 的桥没有注入成功（打包缺了 webview 的 hooks 时也会这样）。" });
      return;
    }
    stopPolling();
    // 还是同一本书：沿用上次拖入时取到的真内容，不重新读文件（force 走的是
    // 同一个 Session）。忙碌屏的书名还留在 busy-name 里，也直接沿用。
    ++state.bgFeedSeq;
    busyEnter("import", state.el("busy-name").textContent, "drop");
    a.force_import(jobId).then(function (res) {
      if (!res || !res.job_id) {
        showError("没能继续", (res && res.error) || "后端没有给出任务号。",
          { step: 2, stepName: "看清洗结果" });
        return;
      }
      state.currentJob = res.job_id;
      state.activeJobId = res.job_id;
      poll(state.currentJob);
    }).catch(function (err) {
      showError("没能继续", "这本书没能再洗一遍。\n\n换个文件再试一次。",
        { step: 2, stepName: "看清洗结果", detail: String(err) });
    });
  }

