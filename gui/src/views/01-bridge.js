  // ---------- 与后端说话 ----------

  function api() {
    return (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
  }

  function renderCoverEmpty(frame) {
    frame.innerHTML = "";
    var d = document.createElement("div");
    d.className = "empty";
    d.textContent = "没有封面\n阅读器会显示书名";
    frame.appendChild(d);
  }

  // 正文按空行拆段：段距由 CSS（.err-body .err-p）说了算，不再靠文案里的空行撑开
  // （2026-11-17 开发者判过乙 —— 原来段间 25–26px，四段吃掉 77px）。
  // 空行之外的空段直接跳过；段内的单换行仍按换行显示，文案口径一个字没改。
  function errBody(node, body) {
    node.textContent = "";
    var blocks = String(body || "").split(/\n{2,}/);
    for (var i = 0; i < blocks.length; i++) {
      if (!blocks[i].trim()) { continue; }
      var p = document.createElement("p");
      p.className = "err-p";
      p.textContent = blocks[i];
      node.appendChild(p);
    }
  }

  // 兜底页面。三件事必须分开说：
  // ①**是什么**（标题）+ **该怎么办**（正文）—— 都是人话，类名与异常原文不进正文；
  // ②**技术细节**收在折角里，默认关着，出问题时人要的是「怎么办」不是「哪一行」；
  // ③**出口按上下文给**：从 ④ 页打包失败退回去是「回上一步」，不是「换一个文件」——
  //   后者会把 currentJob/currentPayload 清空，用户刚拖进来的书、刚改好的书名全没了。
  // 早先全页只有一个「换一个文件」，21 处调用点不管出什么事都把人踢回首页，
  // 最严重的是 ⑤ 页打不开阅读器 —— 成品就在盘上，界面却把这一场会话忘了。
  state.errBack = null;     // { view, label }
  state.errReveal = "";     // 目录或文件路径
  state.errContinue = null; // 函数：默认拒收、但用户可以硬来（目前只有整本糊行）

  function showError(title, body, opts) {
    opts = opts || {};
    stopPolling();
    text(state.el("e-title"), title || "没能处理这个文件");
    errBody(state.el("e-body"), body);

    // 不显示流程步骤；保留页名，只说明是哪一页，不暗示「第几步断的」。
    state.el("e-name").textContent = opts.stepName || "出问题了";

    // 技术细节
    var detail = String(opts.detail || "");
    var more = state.el("e-more");
    state.el("e-detail").textContent = detail;
    more.hidden = !detail;
    more.open = false;

    // 出口 1：退回去（不清会话）或换一个文件（清会话）
    state.errBack = opts.back || null;
    var backBtn = state.el("btn-back");
    if (state.errBack) {
      backBtn.className = "ghost";
      backBtn.textContent = state.errBack.label || "回上一步";
    } else {
      backBtn.className = "primary";
      backBtn.textContent = "换一个文件";
    }

    // 出口 2：打开所在目录（成品还在盘上的时候）
    state.errReveal = String(opts.reveal || "");
    state.el("btn-err-reveal").hidden = !state.errReveal;

    // 出口 3：仍然继续（默认拒收、但用户可以硬来的那一种 —— 现在只有整本糊行）。
    // 这颗按钮的文案是固定的，不随 opts 变：它表达的永远是"我知道有问题，还是要做"。
    state.errContinue = typeof opts.continue === "function" ? opts.continue : null;
    state.el("btn-err-continue").hidden = !state.errContinue;

    setView("error");
  }

  function stopPolling() {
    if (state.pollTimer) { clearTimeout(state.pollTimer); state.pollTimer = null; }
  }

  // ★ 回来的时候先认门牌：jobId 必须还是当前活跃的那个。
  //   stopPolling() 只清得掉 setTimeout，清不掉已经在飞的 promise ——
  //   用户点了取消（activeJobId 置空、回上一屏），三百毫秒后那个 promise
  //   照样会落地：done=false 就自己把轮询接回来（取消等于没取消），
  //   done=true 就直接把用户弹回结果页。两道门都要查。
  function poll(jobId, onDone) {
    var a = api();
    if (!a) { showError("程序没有启动完整", "窗口和程序之间没有连上。重启一次就好；如果反复出现，说明这个程序包本身有问题。",
      { step: 2, stepName: "看清洗结果",
        detail: "pywebview 的桥没有注入成功（打包缺了 webview 的 hooks 时也会这样）。" }); return; }
    a.job_poll(jobId).then(function (res) {
      if (jobId !== state.activeJobId) { return; }
      if (!res) { showError("后台没有回应", "这一次的结果没能拿回来。书还在原来那个位置。",
        { step: 2, stepName: "看清洗结果", detail: "job_poll 返回了空值。" }); return; }
      if (res.error) {
        var errOpts = { step: 2, stepName: "看清洗结果", detail: res.error_detail };
        // 后端标了「默认拒收、但用户可以硬来」（现在只有整本糊行这一类），
        // 就把错误页的「仍然继续」亮出来 —— 点的还是这次被拒的那个 jobId，
        // 后端靠它在会话表里找回同一本书。
        if (res.can_continue) {
          errOpts.continue = function () { forceImport(jobId); };
        }
        showError(res.error_title || "清洗失败", res.error, errOpts);
        return;
      }
      if (res.done) {
        stopPolling();
        // onDone：跑完之后去哪一屏由调用者决定（改样之后直接进 ④，
        // 而不是先回 ③ 再让人点一次）。
        if (onDone) { onDone(res.payload); } else { render(res.payload); }
        return;
      }
      state.pollTimer = setTimeout(function () { poll(jobId, onDone); }, 300);
    }).catch(function (err) {
      if (jobId !== state.activeJobId) { return; }
      showError("和后台失去联系", "等这本书的时候，界面和后台失去了一次联系。\n\n书还在原来那个位置，再拖一次就行。",
        { step: 2, stepName: "看清洗结果", detail: String(err) });
    });
  }

