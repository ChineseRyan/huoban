  // ---------- ⑤ 完成页渲染 ----------

  function renderDone(payload) {
    // ★ 这一行是这一页所有按钮的命根子：「打开这本书」要 payload.epub、
    //   「打开所在目录」要 payload.epub || payload.outdir。早先漏了这一行，
    //   currentPayload 一直是 ② 结果页那份（上面没有 epub 键），于是
    //   「打开这本书」静默 return、「打开所在目录」打开的是清洗产物目录 ——
    //   后端辛苦算的 epub/stem/cover 全白给，用户却以为程序没做出书。
    state.currentPayload = payload;
    if (!payload) { showError("没有拿到打包结果", "后台没有送回结果。",
      { step: 5, stepName: "完成", detail: "renderDone() 收到的 payload 是空的。" }); return; }

    // 书名当大标题，不带扩展名（决定35）：`.epub` 对读者零信息，
    // 而"这本书叫什么"才是他等了十分钟想确认的东西。
    // 后端特意分开给了 stem，这里不自己拿 name 去切 —— 书名里本来就可能有点。
    text(state.el("d-title"), payload.stem || payload.title || "未命名");

    text(state.el("d-author"), payload.author || "未署名");

    // 篇幅只说章数。段数在 ③ 页已经删过一次（决定12），跑到最后一页又
    // 冒出来是同一件事说两遍；字数同理。章数是这本书的骨架，一页说得完。
    var len = payload.chapters ? (num(payload.chapters) + " 章") : "";
    text(state.el("d-length"), len || "—");

    // 封面：这次真打进包里的那一张，不是又一版预览。
    var frame = state.el("d-frame");
    frame.innerHTML = "";
    if (payload.cover) {
      var img = document.createElement("img");
      img.src = payload.cover;
      img.alt = "这本书的封面";
      frame.appendChild(img);
    } else {
      renderCoverEmpty(frame);
    }

    // 告警（决定30/31/32）：只用 payload.alerts —— 后端已经按"丢了 / 会跳错 /
    // 只是难看"分好级、同类合并成一句带计数的话了。这里不再碰 warnings /
    // problems 原文：那是两条不同来源的流水账，平铺出来就是上一版那面字墙。
    var box = state.el("d-alerts");
    box.innerHTML = "";
    var alerts = payload.alerts || [];
    if (alerts.length) {
      alerts.forEach(function (a) {
        var row = document.createElement("div");
        row.className = "done-alert";
        row.setAttribute("data-lv", a.level || "layout");
        var p = document.createElement("p");
        p.textContent = a.text;
        row.appendChild(p);
        box.appendChild(row);
      });
      box.hidden = false;
    } else {
      box.hidden = true;
    }

    setView("done");
  }

  // 打包要十几秒（字体子集化那一步最慢），复用处理中那一屏，
  // 但换个说法：这一步不是在清洗，是在排版与打包。
  function startBuild(opts) {
    var a = api();
    if (!a || !state.currentJob) { return; }
    var meta = {
      title: state.el("m-title").value.trim(),
      author: state.el("m-author").value.trim(),
      language: state.el("m-lang").value.trim() || "zh-CN",
      outdir: state.el("m-outdir").value.trim(),
      // 内嵌字体只由偏好页全局定；这一层不再送 fonts，后端 prefs.resolve() 直接读偏好页当前值。
      azw3: state.el("m-azw3").checked
    };
    // 覆盖确认（第二批两段式）：用户在弹窗里按住左按钮之后才带这个标记
    // 重新发起。后端只认它来跳过「先问一句」，别处不读。
    if (opts && opts.confirm_overwrite) {
      meta.confirm_overwrite = true;
    }
    // 封面模式一起送过去。不给 cover_mode 就是"无封面"——
    // 打包层据此完全不碰 cover_path 参数（docs/gui-design.md 的「`gui/cover.py` 接口」一节：不给 build_epub 加新参数）。
    if (state.coverState.mode === "auto" && state.coverState.look) {
      meta.cover_mode = "auto";
      // 送整项而不是拆开送 template/theme/background：
      // 队列里两种形态（版式 / 整幅画）字段不同，拆开送会让后端多一层拼装。
      meta.cover_look = state.coverState.look;
    } else if (state.coverState.mode === "image") {
      meta.cover_mode = "image";
    } else if (state.coverState.mode === "source") {
      meta.cover_mode = "source";
    }
    stopPolling();
    // 打包可以从 ③ 也可以从 ④ 发起，取消之后就回发起的那一屏。
    var back = document.body.getAttribute("data-view") || "result";
    // 顺序（2026-11-29 开发者定）：点「付梓」→ 界面**不动**（还留在 ④ 页）→
    // 撞车就弹窗 → 用户确认 → 这时才切到处理页。所以忙态必须等这次调用的回包：
    // 后端撞了同名文件会**同步**回 `needs_confirm`（它一个字节都没写），这里直接
    // 在 ④ 页上弹窗；只有拿到 job_id（真开始打包）才进忙态。
    // 早先是先 busyEnter 再发请求，弹窗浮上来时背景已经是处理页了。
    a.build_epub(state.currentJob, meta).then(function (res) {
      if (res && res.needs_confirm) {
        openOverwrite(res.conflict);
        return;
      }
      if (!res || !res.job_id) {
        showError("没能开始打包", (res && res.error) || "后端没有给出任务号。",
          { step: 4, stepName: "确认书名与封面", back: { view: "meta", label: "回上一步" } });
        return;
      }
      busyEnter("build", meta.title || metaTitle(), back);
      state.activeJobId = res.job_id;
      pollBuild(res.job_id);
    }).catch(function (err) {
      showError("没能开始打包", "打包这一步没能启动。书名、封面、输出目录都还在。",
        { step: 4, stepName: "确认书名与封面",
          detail: String(err), back: { view: "meta", label: "回上一步" } });
    });
  }

  function pollBuild(jobId) {
    var a = api();
    if (!a) { showError("程序没有启动完整", "窗口和程序之间没有连上。重启一次就好。",
      { step: 4, stepName: "确认书名与封面",
        detail: "pywebview 的桥没有注入成功（打包缺了 webview 的 hooks 时也会这样）。" }); return; }
    a.job_poll(jobId).then(function (res) {
      if (jobId !== state.activeJobId) { return; }
      if (!res) { showError("后台没有回应", "这一次的结果没能拿回来。书和封面都还在。",
        { step: 4, stepName: "确认书名与封面", back: { view: "meta", label: "回上一步" },
          detail: "job_poll 返回了空值。" }); return; }
      if (res.error) {
        // 浮字**不收**：它说的是「原稿在回收站」，构建失败这句也成立。
        // 打包失败是最需要「退回去改改」的那种错：书名、封面、输出目录都在 ④ 页，
        // 一颗「换一个文件」会把这三样全扔了。
        showError(res.error_title || "打包失败", res.error, {
          step: 4,
          stepName: "确认书名与封面",
          detail: res.error_detail,
          back: { view: "meta", label: "回上一步" }
        });
        return;
      }
      if (res.done) {
        stopPolling();
        // 两段式：撞了同名文件，后端**一个字节都没写**，只回一个确认请求。
        // 弹窗问人；用户不确认就永远不会有第二次调用。
        //
        // 兜底（竞态）：正常撞车在 startBuild 的回包那一刻就弹完了，根本到不了
        // 这里；能走到这一步只可能是「同步预检之后、worker 动手之前文件才冒
        // 出来」。那时已经进了忙态 —— 先退回 ④ 页再弹，别让弹窗浮在处理页上。
        if (res.payload && res.payload.needs_confirm) {
          busyLeave();
          setView("meta");
          openOverwrite(res.payload.conflict);
          return;
        }
        // 浮字也不收：它常驻在页底，只有撤销才收（定案稿四条之一）。
        // ⑤ 页那行字正好当告知——「原稿进回收站了」。
        renderDone(res.payload);
        return;
      }
      state.pollTimer = setTimeout(function () { pollBuild(jobId); }, 300);
    }).catch(function (err) {
      if (jobId !== state.activeJobId) { return; }
      showError("打包时出错", "打包的时候界面和后台失去了一次联系。\n\n退回去再点一次「付梓」就行。",
        { step: 4, stepName: "确认书名与封面",
          detail: String(err), back: { view: "meta", label: "回上一步" } });
    });
  }

