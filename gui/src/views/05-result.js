  // ---------- ② 结果页渲染 ----------

  // 一个数 + 它下面那个小标签。三个数并排就是一页账。
  function rfig(value, unit) {
    var wrap = document.createElement("div");
    wrap.className = "r-fig";
    var b = document.createElement("b");
    b.textContent = num(value);
    var s = document.createElement("span");
    s.textContent = unit;
    wrap.appendChild(b); wrap.appendChild(s);
    return wrap;
  }

  // 书名 = 文件名去掉扩展名。"山河故人.txt" 里的 .txt 对用户没有信息量
  // （决定35：扩展名对用户无意义）。
  function titleOf(payload) {
    var n = String((payload && (payload.name || payload.file)) || "");
    var cut = n.lastIndexOf(".");
    if (cut > 0) { n = n.slice(0, cut); }
    return n;
  }

  function render(payload) {
    state.currentPayload = payload;
    if (!payload) { showError("没有拿到结果", "后台没有送回结果。",
      { step: 2, stepName: "看清洗结果", detail: "render() 收到的 payload 是空的。" }); return; }

    var isEpub = payload.kind === "epub";
    var stats = payload.stats || {};
    var dropped = payload.dropped || {};
    var fixed = payload.fixed || {};
    var merged = payload.merged || {};
    var lines = payload.lines || {};
    var imp = payload.import || {};

    text(state.el("r-title"), titleOf(payload));
    state.el("r-title").title = payload.file || "";

    // 先说"这本书打开有没有东西读"，再给账单：0 字 0 章的版面跟成功一模一样，
    // 是 docs/gui-design.md 的「验收」一节第 5 条实测六种异常路径后剩下的唯一文案缺口。
    // 状态由后端算（_content_state），前端只配句子 —— 别在这儿再判一次字数。
    var contentState = payload.content_state || "text";
    var emptyBox = state.el("r-empty");
    if (contentState === "empty") {
      emptyBox.classList.remove("calm");
      text(emptyBox, "一个字都没剩下 —— 整页都是目录、广告或空行。" +
        "这样打包是一本空白书，先看原文件。");
      emptyBox.hidden = false;
    } else if (contentState === "images_only") {
      text(emptyBox, "只有 " + num(imp.images_kept) +
        " 张插图。照样能打包，成品里全是图。");
      emptyBox.classList.add("calm");
      emptyBox.hidden = false;
    } else {
      emptyBox.hidden = true;
    }

    // 三个数，就三个（决定12）。选这三个是因为它们各自能改变一个决定：
    // 章节数一眼能判"切章切对没有"（7000 章还是 3 章）；删行与合并直接决定
    // 要不要去复核。字数、编码、文件大小、行数、段落数、平均每章字数全撤 ——
    // 字数没有分母可对照，"改写"那类量级再大也不改变"这本书还能不能读"。
    // 删除量的绝对值本身就是信号，不需要分母。
    var figs = state.el("r-figures");
    figs.innerHTML = "";
    if (isEpub) {
      figs.appendChild(rfig(stats.chapters || 0, "章"));
      figs.appendChild(rfig(imp.images_kept || 0, "图"));
      if (imp.volumes) { figs.appendChild(rfig(imp.volumes, "卷")); }
    } else {
      figs.appendChild(rfig(stats.chapters || 0, "章"));
      figs.appendChild(rfig((dropped.ad || 0) + (dropped.toc || 0), "删行"));
      figs.appendChild(rfig(merged.groups || 0, "合并"));
    }

    // 重跑回来时交代一句"你刚才勾的生效了没有"。
    // 原来的脚注还带产物路径，那条删了（决定15）；留下/断开是用户自己动过手的
    // 结果，得给他回执，否则重跑完数字一变，他不知道变的是不是他勾的那些。
    var adj = payload.adjust || {};
    var prot = adj.protected || {};
    var notes = [];
    if (prot.lines) { notes.push("留下 " + num(prot.lines) + " 行该删的"); }
    if (adj.merge_breaks_hit) { notes.push("断开 " + num(adj.merge_breaks_hit) + " 处合并"); }
    var noteBox = state.el("r-note");
    if (notes.length) { text(noteBox, notes.join(" · ")); noteBox.hidden = false; }
    else { noteBox.hidden = true; }



    // 告警最多三行（决定31）。合并、计数、排序全在后端做完了
    // （gui/api.py 的 _alerts），前端只负责画 —— 级别不该由界面猜。
    var alerts = payload.alerts || [];
    var warnBox = state.el("r-warnings");
    var warnList = state.el("r-warn-list");
    warnList.innerHTML = "";
    if (alerts.length) {
      alerts.forEach(function (a) {
        var li = document.createElement("li");
        li.textContent = a.text;
        warnList.appendChild(li);
      });
      warnBox.hidden = false;
    } else {
      warnBox.hidden = true;
    }

    // ③ 复核只对 TXT 有意义：它画的是 dropped_lines / 碎行合并，导入的书没有这些。
    // 禁掉而不是隐藏 —— 按钮位置跳来跳去比灰着更让人困惑。
    state.el("btn-review").disabled = isEpub;
    state.el("btn-review").title = isEpub
      ? "导入的书没有可复核的删除/合并（它没经过清洗）"
      : "看看这次删了什么、合并了什么";
    state.el("btn-epub").disabled = false;
    state.el("btn-epub").title = "下一步：确认书名与作者";

    // ★ 复核按钮的名单在这里复位：render 只被「清洗完成」调用一次，
    //   旧书留下的「已看过」不能带到新书上。
    state.rv.seen = {};

    setView("result");
  }

