  // ---------- 右键菜单：只给书名 / 作者 / 输出目录三个框 ----------
  //
  // 正式包里全局右键是关的（pywebview 把右键菜单、浏览器快捷键、DevTools 绑在同一个
  // debug 开关上，见 gui/app.py 的 _debug()）。这里**不去动那道闸**，只在三个输入框上
  // 给一个自家的菜单：粘贴 / 全选。
  //
  // 触发用 mousedown（button === 2），不是 contextmenu：WebView2 关掉默认菜单之后
  // contextmenu 还派不派发，引擎之间说法不一（一边实测照样触发，另一边专门绕开它），
  // 而 mousedown 一定会来。contextmenu 只留一个 preventDefault 兜底，别让系统菜单
  // 有机会冒头。
  //
  // 菜单的样式在「右键菜单」那一段：纸底墨字，深浅跟着主题走，不像系统弹的。
  state.CTX_IDS = ["m-title", "m-author", "m-outdir"];
  state.ctxTarget = null;

  function ctxClose() {
    var m = state.el("ctx-menu");
    if (m && !m.hidden) { m.hidden = true; }
    state.ctxTarget = null;
  }

  function ctxOpen(input, x, y) {
    var m = state.el("ctx-menu");
    if (!m) { return; }
    var a = api();
    // 后端没有 paste_text 时「粘贴」置灰但不隐藏：位置不跳，也让人看见这颗按钮
    // 本来是在的（可缺省方法的降级动作，契约见 todo/0.3.0.md 那一节）。
    state.el("ctx-paste").disabled = !(a && a.paste_text);
    m.hidden = false;
    state.ctxTarget = input;
    var box = m.getBoundingClientRect();
    var left = Math.min(x, window.innerWidth - box.width - 8);
    var top = Math.min(y, window.innerHeight - box.height - 8);
    m.style.left = Math.max(8, left) + "px";
    m.style.top = Math.max(8, top) + "px";
  }

  // 往输入框里插字：替换当前选中，插完把光标放到新字后面。
  // 程序改 value 不会触发 input，得自己派一次 —— 书名要重排字号、输出目录要更新
  // 摘要，这两件事都挂在 input 事件上。
  function ctxInsert(input, s) {
    input.focus();
    var start = input.selectionStart;
    var end = input.selectionEnd;
    if (typeof start !== "number" || typeof end !== "number") {
      input.value += s;
    } else {
      input.value = input.value.slice(0, start) + s + input.value.slice(end);
      var pos = start + s.length;
      input.setSelectionRange(pos, pos);
    }
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  document.addEventListener("mousedown", function (ev) {
    var m = state.el("ctx-menu");
    if (ev.button !== 2) {
      if (m && !m.hidden && !m.contains(ev.target)) { ctxClose(); }
      return;
    }
    var t = ev.target;
    if (!t || state.CTX_IDS.indexOf(t.id) < 0) { ctxClose(); return; }
    // 这里 preventDefault 是拦「右键按下顺带做的那点默认事」（比如选中变化），
    // 不是为了让系统菜单出来 —— 它本来就不出。
    ev.preventDefault();
    ctxOpen(t, ev.clientX, ev.clientY);
  }, true);

  document.addEventListener("contextmenu", function (ev) {
    var t = ev.target;
    if (t && state.CTX_IDS.indexOf(t.id) >= 0) { ev.preventDefault(); }
  }, false);

  state.el("ctx-paste").addEventListener("click", function () {
    var t = state.ctxTarget;
    var a = api();
    ctxClose();
    if (!t || !a || !a.paste_text) { return; }
    a.paste_text().then(function (res) {
      var s = (res && typeof res.text === "string") ? res.text : "";
      if (!s) { return; }
      ctxInsert(t, s);
    }).catch(function () {
      // 读不到剪贴板就什么也不做：这不是「书出问题」，不该弹错误页把人赶出这一屏。
    });
  });

  state.el("ctx-selectall").addEventListener("click", function () {
    var t = state.ctxTarget;
    ctxClose();
    if (!t) { return; }
    t.focus();
    t.select();
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") { ctxClose(); }
  });

  // 输出目录：手填或点「选目录」。取消时 pick_dir 返回 {"path": ""}，保持原值。
  state.el("btn-outdir").addEventListener("click", function () {
    var a = api();
    if (!a) { return; }
    a.pick_dir(state.el("m-outdir").value.trim()).then(function (res) {
      if (res && res.path) {
        state.el("m-outdir").value = res.path;
        syncOutdirClear();
        syncMoreNote();
      }
    }).catch(function (err) {
      showError("选目录失败", "没能打开目录选择框。输出目录还是原来那个。",
        { step: 4, stepName: "确认书名与封面",
          detail: String(err), back: { view: "meta", label: "回上一步" } });
    });
  });

  // 清空叉：只清这一本的单本覆盖，退回「跟随偏好」；不写偏好文件。
  state.el("m-outdir-clear").addEventListener("click", function () {
    state.el("m-outdir").value = "";
    syncOutdirClear();
    syncMoreNote();
  });

  state.el("btn-done-open").addEventListener("click", function () {
    var a = api();
    if (!a || !state.currentPayload) { return; }
    // 完成页打开的是 epub 所在目录，不是清洗产物目录（用户这一刻要的是成品）。
    var target = state.currentPayload.epub || state.currentPayload.outdir;
    a.reveal_in_explorer(target).then(function (res) {
      if (res && res.ok === false) {
        showError("打不开目录", (res.error || "") + "\n\n资源管理器没能起来，书还在盘上。" +
          "再点一次可能就好了。",
          { step: 5, stepName: "完成",
            back: { view: "done", label: "回上一步" }, reveal: target });
      }
    }).catch(function (err) {
      showError("打不开目录", "没能调起资源管理器。",
        { step: 5, stepName: "完成", detail: String(err),
          back: { view: "done", label: "回上一步" }, reveal: target });
    });
  });

  // 「打开这本书」：这一步唯一的「拿到」动作（决定34）。用系统默认阅读器开成品。
  // 打不开（没装阅读器、文件被挪走）时**不回首页**：书就在盘上，
  // 这一页给「回上一步」和「打开所在目录」两个出口 —— 说「左边」是没有的事，
  // 那一页上根本没有第二个按钮。
  state.el("btn-done-read").addEventListener("click", function () {
    var a = api();
    if (!a || !state.currentPayload || !state.currentPayload.epub) { return; }
    var file = state.currentPayload.epub;
    a.open_file(file).then(function (res) {
      if (res && res.ok === false) {
        showError("打不开这本书", (res.error || "") +
          "\n\n书已经做好了，点下面那行小字就能找到它。", {
            step: 5, stepName: "完成",
            back: { view: "done", label: "回上一步" },
            reveal: file
          });
      }
    }).catch(function (err) {
      showError("打不开这本书", "没能打开这本书。\n\n书已经做好了，点下面那行小字就能找到它。", {
        step: 5, stepName: "完成",
        back: { view: "done", label: "回上一步" },
        reveal: file,
        detail: String(err)
      });
    });
  });

  // 「再来一本」：清干净会话回首页。它是最轻的那个动作（纯文字），
  // 因为这一页对"再做一本"的答案是"已经做完了"。
  state.el("btn-again").addEventListener("click", function () {
    state.currentJob = null;
    state.currentPayload = null;
    setView("drop");
  });

  state.el("btn-review-back").addEventListener("click", function () {
    setView(state.currentPayload ? "result" : "drop");
  });

  // 目录换类：换过去就把这一类记成"看过"（rvDraw 里做），并把列表滚回顶部。
  state.el("b-dir").addEventListener("click", function (ev) {
    var b = ev.target.closest("button");
    if (!b || !b.dataset.k) { return; }
    rvSelect(b.dataset.k);
  });

  state.el("b-list").addEventListener("click", function (ev) {
    if (ev.target.closest(".keep")) { return; }
    var row = ev.target.closest(".sk-row");
    if (!row) { return; }
    rvToggleRow(parseInt(row.dataset.i, 10));
  });

  // 滚动发生在 .b-listwrap 上（不是 ul），所以要挂在它身上。
  state.rvWrap = document.querySelector("#view-review .b-listwrap");
  if (state.rvWrap) { state.rvWrap.addEventListener("scroll", rvOnScroll); }

  // 校定 = 转场，不是新命令：点下去描边收成实底、旧字上移、
  // 「装帧」从下面顶上来，翻完自己往下走，不需要再点第二次。
  state.el("btn-accept").addEventListener("click", function () {
    var go = state.el("btn-accept");
    if (go.classList.contains("go")) { return; }
    go.classList.add("go");
    var adjust = rvAdjust();
    var dirty = rvDirty();
    setTimeout(function () {
      if (!dirty) {
        // 没改过就不用重跑：几十秒的等待换不来任何变化。
        renderMeta(state.currentPayload);
        return;
      }
      var a = api();
      if (!a || !state.currentJob) { renderMeta(state.currentPayload); return; }
      busyEnter("rerun", state.rv.name || metaTitle(), "review");
      Promise.resolve(a.apply_adjust(state.currentJob, adjust)).then(function (res) {
        if (!res || !res.job_id) {
          showError("改样没能开始", (res && res.error) || "后端没有给出任务号。",
            { step: 3, stepName: "复核删改", back: { view: "review", label: "回上一步" } });
          return;
        }
        // 新 job 的 id 先不写进 currentJob：中途取消的话，复核页还得能按
        // 原来那个 job 继续用。只有真跑完才换。
        var fresh = res.job_id;
        state.activeJobId = fresh;
        poll(fresh, function (payload) {
          state.currentJob = fresh;
          state.currentPayload = payload;
          renderMeta(payload);
        });
      }).catch(function (err) {
        showError("改样失败", "刚才那几处改动没能重新跑一遍。\n\n你已经改的东西还在这张单子上。",
          { step: 3, stepName: "复核删改",
            detail: String(err), back: { view: "review", label: "回上一步" } });
      });
    }, 330);
  });

  state.el("btn-cancel").addEventListener("click", function () {
    var jid = state.activeJobId;
    state.activeJobId = null;
    stopPolling();
    // 取消 = 这次没发生（决定10）：后端会把这次刚产出的东西收进回收站，
    // 界面这边立刻退回上一屏 —— 不转圈、不问"确定吗"。退路不该还要审批。
    var a = api();
    if (jid && a && a.cancel) {
      Promise.resolve(a.cancel(jid)).catch(function () {});
    }
    var back = state.busyReturn || "drop";
    setView(back);
    if (back === "drop") {
      state.currentJob = null;
      state.currentPayload = null;
    }
  });

