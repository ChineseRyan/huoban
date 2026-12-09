  // ---------- ② 处理中：背景 ----------
  //
  // 两套共用一个骨架：量出前景占的那块（bgKeepOut）、在屏上找个不打架的
  // 位置、造一片、演完化掉、再补下一片。区别只在"一片是什么"和"它做什么"。

  // 这一屏飘的字必须是这本书自己的：由后端 api.import_excerpt(path) 在拖入时
  // 只读解码文件头挑出来（真广告行 / 真断行对 / 相邻两行真正文），装进 bgFeed。
  // 不再放写死的样例文字 —— 用户一眼就认得出「那不是我的书」。EPUB 或读不出
  // 内容时 bgFeed 为空，这一屏宁可安静，也不拿假字凑数。
  // 演的是"这本书里有这样的行会被处理"，不是"本次运行删掉了第 7 行"。
  state.bgFeed = null;             // { drop: [str], merge: [[str, str]] } 或 null
  state.bgFeedSeq = 0;             // 换书时作废旧一次异步回报，别让新屏飘旧书的话

  // 上字模的字只从这本书自己的正文里抽（payload.glyphs，见 api._book_glyphs）。
  // 这里不再放写死的《兰亭集序》兜底：0 章书、纯外文、纯图之类抽不出真字时，
  // 宁可这一屏一枚字模都不印，也不能印一段跟这本书无关的古文 —— 用户一眼
  // 就能认出来那不是自己的书。取不到就返回空串，bgTickInk 会跳过造字。
  function bgGlyphSource() {
    var g = state.currentPayload && state.currentPayload.glyphs;
    if (typeof g === "string" && g.length >= 8) { return g; }
    return "";
  }

  state.bgMode = "";               // "" / "clean" / "ink"
  state.bgStage = null;
  state.bgTimers = [];             // 这一轮背景排下的所有定时器，退出时一次清干净
  state.bgLive = [];               // 清洗：在场碎片的像素盒
  state.bgSlots = [];              // 付梓：位置池
  state.bgKeepOut = null;          // 前景占的那块，谁也不许落进去
  state.bgQueues = { drop: [], merge: [] };
  state.bgGlyphIdx = 0;
  // 屏越大，同时在场的碎片越多 —— 但"疏密"要一样，所以按面积折算。
  state.BG_AREA0 = 1013 * 580;

  state.bgRand = function (a, b) { return a + Math.random() * (b - a); };

  // 所有延时都走这里，退出时能一次清干净（漏一个，切屏之后还会冒出来）。
  function bgLater(fn, ms) {
    var t = setTimeout(function () {
      var k = state.bgTimers.indexOf(t);
      if (k >= 0) { state.bgTimers.splice(k, 1); }
      fn();
    }, ms);
    state.bgTimers.push(t);
    return t;
  }

  // 后端给的真内容校验成固定形状，免得桥上带回怪东西把动画搞坏。
  // 这里只裁长度、不改写字：飘在屏上的每一个字都还是原文里的。
  function normalizeFeed(res) {
    if (!res || typeof res !== "object") { return null; }
    var out = { drop: [], merge: [] };
    var i, v;
    if (Object.prototype.toString.call(res.drop) === "[object Array]") {
      for (i = 0; i < res.drop.length && out.drop.length < 24; i++) {
        v = res.drop[i];
        if (typeof v === "string" && v) { out.drop.push(v.slice(0, 40)); }
      }
    }
    if (Object.prototype.toString.call(res.merge) === "[object Array]") {
      for (i = 0; i < res.merge.length && out.merge.length < 24; i++) {
        v = res.merge[i];
        if (Object.prototype.toString.call(v) === "[object Array]" &&
            typeof v[0] === "string" && typeof v[1] === "string" && v[0] && v[1]) {
          out.merge.push([v[0].slice(0, 40), v[1].slice(0, 40)]);
        }
      }
    }
    return (out.drop.length || out.merge.length) ? out : null;
  }

  function bgStop() {
    for (var i = 0; i < state.bgTimers.length; i++) { clearTimeout(state.bgTimers[i]); }
    state.bgTimers = [];
    if (state.bgStage) { state.bgStage.innerHTML = ""; }
    state.bgStage = null;
    state.bgLive = [];
    state.bgSlots = [];
    state.bgKeepOut = null;
    state.bgQueues = { drop: [], merge: [] };
    state.bgMode = "";
  }

  // 书名 + 文案占的那块（像素），碎纸与字模都不许落进去。
  // 横向让得比纵向开：同一高度上的碎纸贴到书名边上，会被读成书名的注脚。
  // 纵向本来就像纸边上的字，让开一点点就够。
  function bgMeasure() {
    state.bgKeepOut = null;
    if (!state.bgStage) { return; }
    var st = state.bgStage.getBoundingClientRect();
    var t = state.el("busy-name");
    var l = state.el("busy-line");
    var tr = t ? t.getBoundingClientRect() : null;
    var lr = l ? l.getBoundingClientRect() : null;
    if (!tr || (!tr.width && !lr)) { return; }
    if (!lr || !lr.width) { lr = tr; }
    var left = Math.min(tr.left, lr.left) - st.left;
    var right = Math.max(tr.right, lr.right) - st.left;
    var top = Math.min(tr.top, lr.top) - st.top;
    var bottom = Math.max(tr.bottom, lr.bottom) - st.top;
    var padX = state.bgMode === "ink" ? 52 : 96;
    var padY = state.bgMode === "ink" ? 40 : 58;
    state.bgKeepOut = { l: left - padX, t: top - padY, r: right + padX, b: bottom + padY };
  }

  function bgStageSize() {
    if (!state.bgStage) { return { w: 0, h: 0 }; }
    return { w: state.bgStage.clientWidth, h: state.bgStage.clientHeight };
  }

  // ---- 清洗：一片碎纸 ----

  function bgNextSample(kind) {
    var src = (state.bgFeed && state.bgFeed[kind]) ? state.bgFeed[kind] : [];
    if (!src.length) { return null; }   // 没有真内容就不造这一片
    var q = state.bgQueues[kind];
    if (!q.length) {
      // 一轮之内每句只上一次：同屏并排两条一模一样的碎行，一眼就看穿是动画。
      q = src.slice();
      for (var i = q.length - 1; i > 0; i--) {
        var j = (Math.random() * (i + 1)) | 0;
        var t = q[i]; q[i] = q[j]; q[j] = t;
      }
      state.bgQueues[kind] = q;
    }
    return q.pop();
  }

  function bgTypeInto(node, str) {
    for (var i = 0; i < str.length; i++) {
      var sp = document.createElement("span");
      sp.className = "ch";
      sp.textContent = str.charAt(i);
      sp.style.transitionDelay = Math.round(i * 20) + "ms";
      node.appendChild(sp);
    }
  }

  // 位置：不用固定槽位表 —— 碎片宽度差得远（一条广告 240px，一截碎行 60px），
  // 按格子摆会一边挤一边空。先造出来量到实际尺寸，再找一个放得下、又跟别人
  // 不打架的地方；找不到就一级级把缝收紧，宁可密一点，也不要只剩两片像卡住了。
  state.BG_GAPS = [[26, 20], [16, 12], [8, 6], [2, 2]];

  function bgPlaceClean(w, h) {
    var sz = bgStageSize();
    var fw = sz.w, fh = sz.h;
    var mx = 24, my = 22;
    var halfW = w / 2, halfH = h / 2;
    if (fw - 2 * mx < w || fh - 2 * my < h) { return null; }

    for (var g = 0; g < state.BG_GAPS.length; g++) {
      var gx = state.BG_GAPS[g][0], gy = state.BG_GAPS[g][1];
      var best = null, bestNear = -1;
      for (var t = 0; t < 90; t++) {
        var x = state.bgRand(mx + halfW, fw - mx - halfW);
        var y = state.bgRand(my + halfH, fh - my - halfH);
        var box = { l: x - halfW, t: y - halfH, r: x + halfW, b: y + halfH };

        // 右下角是「取消」，它必须点得到。
        if (box.r > fw - 170 && box.b > fh - 120) { continue; }
        if (state.bgKeepOut &&
            !(box.r < state.bgKeepOut.l || box.l > state.bgKeepOut.r ||
              box.b < state.bgKeepOut.t || box.t > state.bgKeepOut.b)) { continue; }

        var clash = false, near = 1e9;
        for (var i = 0; i < state.bgLive.length; i++) {
          var o = state.bgLive[i];
          if (!(box.r < o.l - gx || box.l > o.r + gx ||
                box.b < o.t - gy || box.t > o.b + gy)) { clash = true; break; }
          // 不打架还不够：还要尽量离得远。取"最近的邻居有多远"打分。
          var dx = Math.max(0, Math.max(o.l - box.r, box.l - o.r));
          var dy = Math.max(0, Math.max(o.t - box.b, box.t - o.b));
          var d = Math.sqrt(dx * dx + dy * dy);
          if (d < near) { near = d; }
        }
        if (clash) { continue; }
        if (near > bestNear) { bestNear = near; best = { x: x, y: y, box: box }; }
      }
      if (best) { return best; }     // 这一级已经够松，不必再收紧
    }
    return null;
  }

  // kind: "drop" 划掉 / "merge" 并段
  function bgSpawnClean(kind) {
    var sample = bgNextSample(kind);
    if (!sample) { return false; }   // 这本书没有这类真内容，这一片就不造
    var pc = document.createElement("div");
    var pl = null, mg = null;

    if (kind === "drop") {
      pl = document.createElement("div");
      pl.className = "bg-line";
      bgTypeInto(pl, sample);
      var rk = document.createElement("i");
      rk.className = "bg-rk";
      pl.appendChild(rk);
      pc.appendChild(pl);
    } else {
      mg = document.createElement("div");
      mg.className = "bg-merge";
      var x1 = document.createElement("span");
      x1.className = "bg-ml";
      x1.textContent = sample[0];
      var x2 = document.createElement("span");
      x2.className = "bg-ml";
      x2.textContent = sample[1];
      mg.appendChild(x1);
      mg.appendChild(x2);
      pc.appendChild(mg);
    }
    pc.className = "bg-pc";

    // 先挂到一个不出现在屏上的位置量尺寸（opacity 0 由默认值承担）。
    pc.style.left = "-9999px";
    pc.style.top = "-9999px";
    state.bgStage.appendChild(pc);

    var spot = bgPlaceClean(pc.offsetWidth, pc.offsetHeight);
    if (!spot) {
      state.bgStage.removeChild(pc);
      return false;                  // 屏上实在挤不下，这一枚就算了
    }

    pc.style.left = spot.x.toFixed(1) + "px";
    pc.style.top = spot.y.toFixed(1) + "px";
    pc.style.setProperty("--rot", state.bgRand(-2.6, 2.6).toFixed(2) + "deg");
    // 纸有新旧：有的字清楚，有的只剩一点影。红线不跟着淡 —— 它要一直是真的。
    pc.style.setProperty("--pa", state.bgRand(0.86, 1).toFixed(2));

    state.bgLive.push(spot.box);
    pc._box = spot.box;
    pc.classList.add("in");

    var t0;
    if (kind === "drop") {
      pl.classList.add("on");                       // 逐字打出来
      var typeMs = pl.textContent.length * 20 + 260;
      var t1 = typeMs + 300;                        // 打完停一下，再划
      bgLater(function () { pl.classList.add("rule"); }, t1);
      t0 = t1 + 430 + 240;                          // 划完几乎不停，一起化
    } else {
      // 两截各自打出来之后才谈得上"缝"。按行字数算，别写死。
      var tm = Math.max(x1.textContent.length, x2.textContent.length) * 20 + 420;
      bgLater(function () { mg.classList.add("merged"); }, tm);
      t0 = tm + 980 + 700;                          // 缝收拢、看清是一个段，再化
    }

    // 整块（字与红线）一起化掉，不在屏上留痕。
    bgLater(function () {
      pc.classList.remove("in");
      pc.classList.add("out");
      bgLater(function () {
        var k = state.bgLive.indexOf(pc._box);
        if (k >= 0) { state.bgLive.splice(k, 1); }
        if (pc.parentNode) { pc.parentNode.removeChild(pc); }
      }, 820);
    }, t0);

    return true;
  }

  // ---- 付梓：一枚字模 ----

  function bgBuildSlots() {
    state.bgSlots = [];
    var sz = bgStageSize();
    var fw = sz.w, fh = sz.h;
    if (!fw || !fh) { return; }
    // 抖动网格：纯网格读作表格，纯随机读作画糊了，两个点会叠在一起。
    var COLS = 9, ROWS = 5;
    var placed = [];
    var MIN_D = 0.135;
    for (var r = 0; r < ROWS; r++) {
      for (var c = 0; c < COLS; c++) {
        var ok = false, x = 0, y = 0;
        for (var t = 0; t < 60 && !ok; t++) {
          x = 0.06 + ((c + 0.5) / COLS) * 0.88 + state.bgRand(-0.5, 0.5) * (0.88 / COLS) * 0.82;
          y = 0.09 + ((r + 0.5) / ROWS) * 0.82 + state.bgRand(-0.5, 0.5) * (0.82 / ROWS) * 0.82;
          if (x < 0.04 || x > 0.96 || y < 0.055 || y > 0.945) { continue; }
          var far = true;
          for (var i = 0; i < placed.length; i++) {
            var ax = x - placed[i][0];
            var ay = (y - placed[i][1]) * 1.5;   // 竖向拉长：窗口矮时不挤
            if (ax * ax + ay * ay < MIN_D * MIN_D) { far = false; break; }
          }
          if (!far) { continue; }
          ok = true;
        }
        if (!ok) { continue; }
        placed.push([x, y]);

        var slot = document.createElement("div");
        slot.className = "bg-slot";
        slot.style.left = (x * 100).toFixed(2) + "%";
        slot.style.top = (y * 100).toFixed(2) + "%";
        var blk = document.createElement("div");
        blk.className = "bg-blk";
        var gl = document.createElement("span");
        gl.className = "bg-glyph";
        blk.appendChild(gl);
        slot.appendChild(blk);
        state.bgStage.appendChild(slot);
        state.bgSlots.push({ x: x, y: y, busy: false, blk: blk, gl: gl });
      }
    }
  }

  // 这枚字模的中心能不能落在那儿：右下角是「取消」、中间是书名。
  function bgInkBlocked(x, y) {
    var sz = bgStageSize();
    var px = x * sz.w, py = y * sz.h;
    if (px > sz.w - 150 && py > sz.h - 96) { return true; }
    if (!state.bgKeepOut) { return false; }
    return px > state.bgKeepOut.l && px < state.bgKeepOut.r &&
           py > state.bgKeepOut.t && py < state.bgKeepOut.b;
  }

  // 取下一枚该印的字。
  // 字模表本身已经去过重（后端 _book_glyphs 保证 48 个互不相同），但表是会
  // 绕圈的：付梓等待动辄一分钟，每秒添一枚，绕回表头时表头那几个字可能还活
  // 在屏幕上 —— 同一枚字印两遍，看着就像画面卡住了（试用反馈第 3 条）。
  // 所以取字时跳过"此刻正印在屏幕上"的那些，绕一圈也撞不上。
  function bgNextGlyph() {
    var src = bgGlyphSource();
    if (!src) { return ""; }
    var n = src.length;
    var live = {};
    for (var i = 0; i < state.bgSlots.length; i++) {
      if (state.bgSlots[i].busy && state.bgSlots[i].gl) { live[state.bgSlots[i].gl.textContent] = true; }
    }
    for (var k = 0; k < n; k++) {
      var ch = src.charAt((state.bgGlyphIdx + k) % n);
      if (!live[ch]) {
        state.bgGlyphIdx = (state.bgGlyphIdx + k + 1) % n;
        return ch;
      }
    }
    // 全表恰好在场（字模表比屏幕放得下的还少）：只能按顺序重复了。
    var one = src.charAt(state.bgGlyphIdx % n);
    state.bgGlyphIdx = (state.bgGlyphIdx + 1) % n;
    return one;
  }

  function bgBornInk(slot) {
    var ch = bgNextGlyph();
    if (!ch) { return; }   // 没有真字就不占这个位置，也不排队空字模
    slot.busy = true;
    slot.gl.textContent = ch;
    slot.blk.style.setProperty("--rot", state.bgRand(-2.4, 2.4).toFixed(1) + "deg");
    // 每一枚自己的呼吸周期：8–14 秒。全都一样就成了心跳。
    slot.blk.style.setProperty("--bt", Math.round(state.bgRand(12000, 18000)) + "ms");
    slot.blk.classList.remove("out");
    slot.blk.classList.add("in");

    // 活 9–16 秒，少数活到 22 秒（少数活很久，画面才有"底"）。
    var hold = state.bgRand(9000, 16000);
    if (Math.random() < 0.12) { hold = state.bgRand(17000, 22000); }

    bgLater(function () {
      slot.blk.classList.remove("in");
      slot.blk.classList.add("out");
      bgLater(function () {
        slot.blk.classList.remove("out");
        slot.busy = false;
      }, 2400);
    }, 2000 + hold);
  }

  // ---- 节奏：一片接一片，疏密由一条很慢的正弦调制 ----
  // 不是"一波一波"：波次会让画面读作机器在按批干活。这里连续不断，
  // 只是有时四五片同时在，有时只剩一片。周期 41 秒 —— 比任何一次等待都长。
  state.bgT0 = 0;

  function bgBreath() {
    var ph = ((Date.now() - state.bgT0) / 41000) * Math.PI * 2 - Math.PI / 2;
    return (Math.sin(ph) + 1) / 2;   // 0 = 最疏，1 = 最密
  }

  function bgTickClean() {
    var b = bgBreath();
    var sz = bgStageSize();
    var area = (sz.w * sz.h) / state.BG_AREA0;
    var scale = Math.min(1.5, Math.max(0.92, area));
    var target = Math.max(4, Math.round((5 + b * 4) * scale));

    if (state.bgLive.length < target) {
      // 这本书里有什么真内容就演什么：只有碎行对时别一直空转 drop。
      // 两种都没有（EPUB、读不出内容）就一片都不造，这一屏安静。
      var hasDrop = !!(state.bgFeed && state.bgFeed.drop && state.bgFeed.drop.length);
      var hasMerge = !!(state.bgFeed && state.bgFeed.merge && state.bgFeed.merge.length);
      var kind = (hasDrop && hasMerge) ? (Math.random() < 0.62 ? "drop" : "merge")
               : hasDrop ? "drop" : hasMerge ? "merge" : null;
      if (kind) { bgSpawnClean(kind); }
    }
    bgLater(bgTickClean, 330 + (1 - b) * 460 + Math.random() * 260);
  }

  function bgTickInk() {
    // 这本书抽不出真字：一枚字模都不印，也不拿写死的古文凑数。
    // 仍然接着排队，万一后端稍后把 glyphs 补进来还能接上。
    if (!bgGlyphSource()) {
      bgLater(bgTickInk, 600);
      return;
    }
    var b = bgBreath();
    var live = [], idle = [], i;
    for (i = 0; i < state.bgSlots.length; i++) {
      (state.bgSlots[i].busy ? live : idle).push(state.bgSlots[i]);
    }
    var target = 5 + Math.round(b * 4);   // 疏时 5 枚，密时 9 枚

    if (live.length < target && idle.length) {
      // 在空位里挑"离在场字模足够远"的。
      // ★ 不挑最远的那个 —— 挑最远会把字模全推到四角、中间空一圈，读作"描了个边框"。
      var GOOD = 0.20, ok = [], best = null, bestD = -1;
      for (i = 0; i < idle.length; i++) {
        var sp = idle[i], near = 9;
        for (var m = 0; m < live.length; m++) {
          var dx = sp.x - live[m].x, dy = (sp.y - live[m].y) * 1.5;
          var d = dx * dx + dy * dy;
          if (d < near) { near = d; }
        }
        if (!bgInkBlocked(sp.x, sp.y) && near >= GOOD * GOOD) { ok.push(sp); }
        if (near > bestD) { bestD = near; best = sp; }
      }
      var sel = ok.length ? ok[(Math.random() * ok.length) | 0]
                          : (bgInkBlocked(best.x, best.y) ? null : best);
      if (sel) { bgBornInk(sel); }
    }
    // 补一枚的间隔：密时 480–760ms，疏时 1100–1600ms
    bgLater(bgTickInk, 480 + (1 - b) * 640 + Math.random() * 280);
  }

  // 开工：mode = "clean" 划掉并段 / "ink" 压字模。两套共用同一批可见性规则。
  function bgStart(mode) {
    bgStop();
    state.bgMode = mode;
    state.bgStage = state.el("busy-stage");
    if (!state.bgStage) { return; }
    state.bgStage.className = "busy-stage" + (mode === "ink" ? " is-ink" : "");
    state.bgT0 = Date.now();
    bgMeasure();
    if (mode === "ink") {
      // 每次付梓都从这套字模的第一个字开始印；接着上一轮往下数，
      // 第二本书会从上一本的第七个字起步 —— 看不出问题，但不对。
      state.bgGlyphIdx = 0;
      bgBuildSlots();
    }
    // 前面留一口气：决定9 —— 快的时候用户根本看不到这一屏。
    bgLater(mode === "ink" ? bgTickInk : bgTickClean, 900);
  }

  // 换一句、改字号、改窗口，书名那块矩形都会变 —— 重新量。
  window.addEventListener("resize", function () { bgMeasure(); });

