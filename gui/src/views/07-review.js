  // ---------- ③ 复核（校定） ----------
  //
  // 五类事实：删除 / 合并 / 切章 / 章节树 / 缺字。前两类能勾（别删 / 别并），
  // 后三类只能看 —— 它们要么是清洗的结论，要么是字库的事实，界面里摆一个
  // 假开关是骗人。
  //
  // 数据分两次要：进页面时每类只拿前 40 行（后端已压成 60 字摘要），滚到底
  // 再要下一段；点开某一行才要那一行的上下文（决定24/25/27）。
  // 正文只在复核页出现；② 结果页只给形状与计数（决定 12、24）—— 这里不给原文就没法核对。

  state.rv = {
    job: "", name: "", groups: [], byKey: {}, key: "",
    sel: -1, detail: {}, seen: {}, picked: {}, base: {}, loading: false
  };

  function rvPickKey(key, row) {
    return key === "merge" ? "merge:" + row.cut : key + ":" + row.ln;
  }

  // 后端行里的 kept / brk 就是"当前已经是别删 / 已断开"。进页面先把它落进
  // 勾选态，同时记一份 base —— 判断"用户改过没有"要跟 base 比，不能跟"空"
  // 比：重跑一次之后所有勾都还在，那时没动过也不该再跑一遍。
  function rvSeed(g) {
    g.rows.forEach(function (r) {
      var on = g.key === "merge" ? r.brk : r.kept;
      if (!on) { return; }
      var k = rvPickKey(g.key, r);
      state.rv.picked[k] = true;
      state.rv.base[k] = true;
    });
  }

  function rvDirty() {
    return Object.keys(state.rv.picked).sort().join(",") !== Object.keys(state.rv.base).sort().join(",");
  }

  function rvAdjust() {
    var protect = [], breaks = [];
    Object.keys(state.rv.picked).forEach(function (k) {
      if (!state.rv.picked[k]) { return; }
      var parts = k.split(":");
      var n = parseInt(parts[1], 10);
      if (!n) { return; }
      if (parts[0] === "merge") { breaks.push(n); } else { protect.push(n); }
    });
    protect.sort(function (a, b) { return a - b; });
    breaks.sort(function (a, b) { return a - b; });
    var out = {};
    if (protect.length) { out.protect_lines = protect; }
    if (breaks.length) { out.merge_breaks = breaks; }
    return out;
  }

  function rvGroup() { return state.rv.byKey[state.rv.key] || null; }

  function rvAllSeen() {
    if (!state.rv.groups.length) { return false; }
    for (var i = 0; i < state.rv.groups.length; i++) {
      var g = state.rv.groups[i];
      // 判据和左侧那盏灯一致（见 rvDrawDir）：点过了，或者这一类本来就是 0。
      // 数字是 0 说明没有东西要复核，算已看 —— 否则五类全 0 的干净书，
      // 右下角那颗按钮永远不转绿，而那本书根本没有可看的地方。
      if (state.rv.seen[g.key] || g.num === 0) { continue; }
      return false;
    }
    return true;
  }

  // 五盏灯全绿时按钮转绿底。绿不是闸（决定21）——它只说明"五类都过了眼"。
  function rvSyncGo() {
    var go = state.el("btn-accept");
    if (!go || go.classList.contains("go")) { return; }
    go.classList.toggle("ready", rvAllSeen());
  }

  function rvDrawDir() {
    var host = state.el("b-dir");
    host.innerHTML = "";
    state.rv.groups.forEach(function (g) {
      var b = document.createElement("button");
      b.type = "button";
      b.dataset.k = g.key;
      if (g.key === state.rv.key) { b.className = "on"; }
      var dot = document.createElement("span");
      // 两种亮法：这一类点过了，或者它本来就是 0（没有东西要复核）。
      // 0 的那一类让人先点一下才亮，是多余动作（2026-11-22 开发者定）。
      dot.className = "sk-seen" + ((state.rv.seen[g.key] || g.num === 0) ? " on" : "");
      var nm = document.createElement("span");
      nm.className = "nm";
      nm.textContent = g.name;
      var nu = document.createElement("span");
      nu.className = "num";
      nu.textContent = num(g.num);
      b.appendChild(dot);
      b.appendChild(nm);
      b.appendChild(nu);
      host.appendChild(b);
    });
  }

  function rvDrawHead() {
    var g = rvGroup(), host = state.el("b-head");
    host.innerHTML = "";
    if (!g) { return; }
    var box = document.createElement("div");
    box.className = "sk-head rise";
    var nm = document.createElement("span");
    nm.className = "nm";
    nm.textContent = g.name;
    var nu = document.createElement("span");
    nu.className = "num";
    nu.textContent = num(g.num);
    var un = document.createElement("span");
    un.className = "unit";
    un.textContent = g.unit;
    box.appendChild(nm);
    box.appendChild(nu);
    box.appendChild(un);
    host.appendChild(box);
  }

  function rvDrawBar() {
    var g = rvGroup(), host = state.el("b-bar");
    host.innerHTML = "";
    if (!g) { return; }
    var lead = document.createElement("span");
    lead.textContent = "共 " + num(g.num) + " " + g.unit + " · " + g.hint;
    host.appendChild(lead);
    if (!g.act || !g.rows.length) { return; }
    var sp = document.createElement("span");
    sp.className = "spacer";
    host.appendChild(sp);
    var all = document.createElement("button");
    all.type = "button";
    all.className = "sk-act";
    all.textContent = "全选";
    all.addEventListener("click", function () { rvSetAll(true); });
    var none = document.createElement("button");
    none.type = "button";
    none.className = "sk-act";
    none.textContent = "全不选";
    none.addEventListener("click", function () { rvSetAll(false); });
    host.appendChild(all);
    host.appendChild(none);
  }

  // 这一类**全部**候选的行号。后端的 keys 是全量的（不只已经加载的 40 行），
  // 没有 keys（旧 payload）才退回按已加载的行拼 —— 那样又变成假全选。
  function rvAllKeys(g) {
    if (g.keys && g.keys.length) { return g.keys; }
    return g.rows.map(function (r) { return g.key === "merge" ? r.cut : r.ln; });
  }

  function rvSetAll(on) {
    var g = rvGroup();
    if (!g || !g.act) { return; }
    // 只认后端给的全量行号：以前这里遍历 g.rows，用户得先一直往下滚、
    // 把每页都拉出来才可能真的全选上。
    rvAllKeys(g).forEach(function (n) {
      var k = g.key + ":" + n;
      if (on) { state.rv.picked[k] = true; } else { delete state.rv.picked[k]; }
    });
    rvDrawList();
    rvSyncGo();
  }

  function rvRowEl(g, r, i) {
    var li = document.createElement("li");
    li.className = "sk-row" + (i === state.rv.sel ? " sel" : "");
    li.dataset.i = i;
    var ln = document.createElement("span");
    ln.className = "ln";
    ln.textContent = r.ln2 ? (r.ln + "–" + r.ln2)
      : (r.ln === "" || r.ln === null || r.ln === undefined ? "" : String(r.ln));
    li.appendChild(ln);
    var tx = document.createElement("span");
    tx.className = "tx";
    tx.textContent = r.tx || "";
    li.appendChild(tx);
    if (r.tag) {
      var tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = r.tag;
      li.appendChild(tag);
    }
    if (g.act) {
      var k = rvPickKey(g.key, r);
      var lab = document.createElement("label");
      lab.className = "keep";
      var inp = document.createElement("input");
      inp.type = "checkbox";
      inp.checked = !!state.rv.picked[k];
      if (inp.checked) { li.classList.add("kept"); }
      inp.addEventListener("click", function (ev) { ev.stopPropagation(); });
      inp.addEventListener("change", function () {
        if (inp.checked) { state.rv.picked[k] = true; } else { delete state.rv.picked[k]; }
        li.classList.toggle("kept", inp.checked);
        rvSyncGo();
      });
      lab.appendChild(inp);
      lab.appendChild(document.createTextNode(g.key === "merge" ? "别并" : "别删"));
      li.appendChild(lab);
    }
    return li;
  }

  // 左右对照。左原文，右改完的样子；只读类的右栏标题换成「怎么了」。
  function rvCmpEl(d) {
    var wrap = document.createElement("div");
    wrap.className = "cmp" + (d.ro ? " ro" : "");
    var left = document.createElement("div");
    left.className = "cmp-col";
    var lc = document.createElement("div");
    lc.className = "cmp-cap";
    lc.textContent = d.lcap || "原文";
    var lb = document.createElement("div");
    lb.className = "cmp-body";
    (d.left || []).forEach(function (it) {
      var p = document.createElement("p");
      if (it.cls) { p.className = it.cls; }
      if (it.ln !== undefined && it.ln !== null && it.ln !== "") {
        var gl = document.createElement("span");
        gl.className = "gl";
        gl.textContent = it.ln;
        p.appendChild(gl);
      }
      p.appendChild(document.createTextNode(it.t || ""));
      lb.appendChild(p);
    });
    left.appendChild(lc);
    left.appendChild(lb);
    wrap.appendChild(left);

    var right = document.createElement("div");
    right.className = "cmp-col";
    var rc = document.createElement("div");
    rc.className = "cmp-cap";
    rc.textContent = d.rcap || "删除后";
    var rb = document.createElement("div");
    rb.className = "cmp-body";
    if (d.prose) {
      var pp = document.createElement("p");
      pp.className = "cmp-prose";
      pp.textContent = d.prose;
      rb.appendChild(pp);
    } else {
      (d.right || []).forEach(function (it) {
        var p = document.createElement("p");
        p.textContent = it.t || "";
        rb.appendChild(p);
      });
    }
    right.appendChild(rc);
    right.appendChild(rb);
    wrap.appendChild(right);
    return wrap;
  }

  function rvInlineEl(g, i) {
    var li = document.createElement("li");
    li.className = "b-inline";
    var d = state.rv.detail[g.key + ":" + i];
    // 后端理论上不会给空对象，但"给了一份没有内容的对照"比"还在取"更让人困惑，
    // 所以空壳一律按未到处理。
    if (!d || d.pending || (!d.left && !d.right && !d.prose)) {
      var w = document.createElement("div");
      w.className = "cmp-wait";
      w.textContent = "正在取原文…";
      li.appendChild(w);
      return li;
    }
    if (d.error) {
      var e = document.createElement("div");
      e.className = "cmp-wait";
      e.textContent = d.error;
      li.appendChild(e);
      return li;
    }
    li.appendChild(rvCmpEl(d));
    return li;
  }

  function rvDrawList() {
    var g = rvGroup(), host = state.el("b-list");
    host.innerHTML = "";
    if (!g) { return; }
    if (!g.rows.length) {
      // 缺字这一类没有逐条清单（粒度按简版走：只报个数），给一句话。
      if (g.note) {
        var li0 = document.createElement("li");
        li0.className = "rv-note";
        li0.textContent = g.note;
        host.appendChild(li0);
      }
      return;
    }
    g.rows.forEach(function (r, i) {
      host.appendChild(rvRowEl(g, r, i));
      if (i === state.rv.sel) { host.appendChild(rvInlineEl(g, i)); }
    });
  }

  // 展开块滚进视野：优先让选中行露出来，其次尽量把对照块也露出来。
  function rvReveal() {
    var wrap = document.querySelector("#view-review .b-listwrap");
    var row = document.querySelector("#b-list .sk-row.sel");
    var block = document.querySelector("#b-list .b-inline");
    if (!wrap || !row) { return; }
    var wr = wrap.getBoundingClientRect(), rr = row.getBoundingClientRect();
    var bh = block ? block.getBoundingClientRect().height : 0;
    var top = 0;
    if (block && rr.height + bh + 8 <= wr.height) {
      var rb = block.getBoundingClientRect();
      var need = rb.bottom - wr.bottom + 6;
      top = need > 0 ? wrap.scrollTop + need : wrap.scrollTop;
    } else {
      top = wrap.scrollTop + (rr.top - wr.top) - 2;
    }
    wrap.scrollTop = Math.max(0, Math.min(top, wrap.scrollHeight - wrap.clientHeight));
  }

  function rvEnsureDetail(key, i) {
    var ck = key + ":" + i;
    if (state.rv.detail[ck]) { return; }
    state.rv.detail[ck] = { pending: true };
    var a = api();
    if (!a) { return; }
    Promise.resolve(a.review_detail(state.rv.job, key, i)).then(function (d) {
      state.rv.detail[ck] = d || {};
      if (state.rv.key === key && state.rv.sel === i) { rvDrawList(); rvReveal(); }
    }).catch(function (err) {
      state.rv.detail[ck] = { error: String(err) };
      if (state.rv.key === key && state.rv.sel === i) { rvDrawList(); }
    });
  }

  function rvDraw() {
    state.rv.seen[state.rv.key] = true;
    rvDrawDir();
    rvDrawHead();
    rvDrawBar();
    rvDrawList();
    rvReveal();
    rvSyncGo();
  }

  // 滚到底再要下一段（决定27）。40 行一页，翻到边界时才发请求。
  function rvOnScroll() {
    var w = document.querySelector("#view-review .b-listwrap");
    if (!w || state.rv.loading) { return; }
    if (w.scrollTop + w.clientHeight < w.scrollHeight - 48) { return; }
    rvMore();
  }

  function rvMore() {
    var g = rvGroup();
    if (!g || !g.more || state.rv.loading) { return; }
    var a = api();
    if (!a) { return; }
    state.rv.loading = true;
    Promise.resolve(a.review_more(state.rv.job, g.key, g.rows.length, 40)).then(function (res) {
      state.rv.loading = false;
      if (!res || res.error) { return; }
      (res.rows || []).forEach(function (r) { g.rows.push(r); });
      g.more = !!res.more;
      rvSeed(g);
      if (state.rv.key === g.key) { rvDrawList(); rvDrawBar(); }
    }).catch(function () { state.rv.loading = false; });
  }

  function rvSelect(key) {
    if (key === state.rv.key) { return; }
    state.rv.key = key;
    state.rv.sel = -1;
    var g = rvGroup();
    if (g && g.act && g.rows.length) { state.rv.sel = 0; }
    var w = document.querySelector("#view-review .b-listwrap");
    if (w) { w.scrollTop = 0; }
    rvDraw();
    if (state.rv.sel >= 0) { rvEnsureDetail(state.rv.key, state.rv.sel); }
  }

  function rvToggleRow(i) {
    state.rv.sel = (state.rv.sel === i ? -1 : i);
    rvDrawList();
    if (state.rv.sel >= 0) { rvEnsureDetail(state.rv.key, state.rv.sel); }
    rvReveal();
  }

  function renderReview(res) {
    state.rv.job = state.currentJob || "";
    state.rv.name = res.name || "";
    state.rv.groups = res.groups || [];
    state.rv.byKey = {};
    state.rv.detail = {};
    state.rv.seen = {};
    state.rv.picked = {};
    state.rv.base = {};
    state.rv.loading = false;
    state.rv.groups.forEach(function (g) {
      state.rv.byKey[g.key] = g;
      rvSeed(g);
    });
    // 默认打开第一类有内容的；整本干净（五类都是 0）就打开第一类。
    var first = null;
    for (var i = 0; i < state.rv.groups.length; i++) {
      if (state.rv.groups[i].num > 0) { first = state.rv.groups[i]; break; }
    }
    if (!first) { first = state.rv.groups[0] || null; }
    state.rv.key = first ? first.key : "";
    state.rv.sel = -1;
    var g = rvGroup();
    if (g && g.act && g.rows.length) { state.rv.sel = 0; }
    var go = state.el("btn-accept");
    go.classList.remove("go");
    go.classList.remove("ready");
    setView("review");
    rvDraw();
    if (state.rv.sel >= 0) { rvEnsureDetail(state.rv.key, state.rv.sel); }
  }

  // ④ 页那个 AZW3 勾的状态（0.4.0 格式三档）。
  //
  // `azw3Tick` 是启动时从 app_info().azw3_tick 拿到的 {checked, locked}；
  // 拿不到就退回 {checked:false, locked:false}（老后端 = 老行为，不会坏）。
  //
  // 「已勾但不可取消」**不用 disabled**（设计定死，docs/gui-design.md 的
  // 「④ 页控件的「已定、不由这一页改」态」一节）：
  //   · 勾照旧 checked、实心墨色，逐像素与正常已勾一致（disabled 会画成灰底白勾，
  //     看着像没勾上，意思说反）；
  //   · 字色不动、不加删除线、不降不透明度；
  //   · 不可改只体现在**不响应**：点击不改状态、不发请求、不弹不闪不给话；
  //   · 唯一暗示是 cursor: default（普通箭头），不是手型。
  // 机器没能力（app_info().azw3 === false）是另一件事，走下面那段老办法置灰。
  state.azw3Tick = { checked: false, locked: false };

  function applyAzw3Tick() {
    var box = state.el("m-azw3");
    var row = state.el("m-azw3-row");
    if (!box) { return; }
    // 能力缺失时以置灰为准（下面那个分支接手），这里只管"已定但归偏好页管"。
    if (box.disabled) { return; }
    box.checked = !!state.azw3Tick.checked;
    var locked = !!state.azw3Tick.locked;
    if (row) { row.classList.toggle("is-fixed", locked); }
    box.setAttribute("aria-disabled", locked ? "true" : "false");
  }

  function renderMeta(payload) {
    var meta = payload.meta || {};
    state.el("m-title").value = meta.title || "";
    state.el("m-author").value = meta.author || "";
    state.el("m-lang").value = meta.language || "zh-CN";

    // 「原文 TXT · 一百回 · 已校定」那一行已按 2026-11-28 定稿整行删掉：
    // 这一页的主语是书名和封面，章数/段数/编码在 ② 页已经看过一遍，
    // 放在这里只是把版权页撑成报表。别再往回加。

    // 输出目录预填成这次会话的产物目录 —— 用户可以改，也可以点「选目录」。
    // 它收在「更多选项」里，所以 summary 那一行必须带着当前值（syncMoreNote），
    // 否则"收起来"就变成了"藏起来"。
    // 「输出到」**留空**：空 = 听偏好页那一档，用户真填了才算单本覆盖。
    // 旧实现预填会话产物目录，等于每本都单独指定，偏好里的输出目录永远不生效。
    state.el("m-outdir").value = "";
    syncOutdirClear();
    syncMoreNote();

    // 封面：默认直接出一张自动封面（不是空着）。
    // 理由：这个界面的目的是做出一本能读的书，空白封面 + 「阅读器会显示书名」
    // 是个更差的开局 —— 用户还得先点一下才知道封面长什么样。默认给一张，
    // 不满意再点「换一个」或「不要封面」，比"什么都没选"少一步。
    // 原书自带封面（EPUB 导入那条路）优先：那本来就是这本书的封面，
    // 丢掉它才需要理由（试用反馈：「输入 EPUB 时该自动用原始封面」）。
    state.coverState.mode = "none";
    state.coverState.look = null;
    state.coverState.lookKey = "";
    state.coverState.seen = [];
    var hasSource = !!(meta.has_source_cover);
    state.el("btn-cover-source").hidden = !hasSource;
    if (hasSource) {
      requestSourceCover();
    } else {
      requestCoverPreview();
    }
    markCoverButtons();
    // 字体初值：**跟偏好页走**（开发者 2026-11-27 定的口径：④ 页保留这个勾，
    // 但「不碰它就听偏好页的」）。旧做法按「原书带没带字体」猜，会让 ④ 页
    // 永远盖住偏好页 —— 用户在偏好页关掉内嵌字体，转出来照样带，那一项白设。
    // 内嵌字体只由偏好页全局定（④ 页已没有该勾）；付梓时直接读偏好页当前值。
    // AZW3 那个勾**每次进 ④ 页都按当前偏好重算**：偏好页改过格式后要跟着变。
    // 早先只在启动时从 app_info().azw3_tick 取一次，用户在偏好页把格式改成
    // 「EPUB+AZW3」再回来仍不勾（开发者 2026-11-28 报的真 bug）。
    // 规则仍只在 gui/prefs.py 的 azw3_checkbox() 一处实现，界面只摆值。
    var a3 = api();
    if (a3 && a3.app_info) {
      a3.app_info().then(function (info) {
        if (info && info.azw3_tick) {
          state.azw3Tick = {
            checked: !!info.azw3_tick.checked,
            locked: !!info.azw3_tick.locked
          };
        }
        applyAzw3Tick();
      }).catch(function () { applyAzw3Tick(); });
    } else {
      applyAzw3Tick();
    }

    setView("meta");
    // 量字号必须在视图显示之后：display:none 里 clientWidth 是 0，量什么都是 0。
    fitTitle();
  }

