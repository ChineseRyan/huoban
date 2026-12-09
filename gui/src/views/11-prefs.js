  // ---------- 偏好（0.4.0）----------
  // 五项读写全走 gui/prefs.py：这一层只显示与收集，规则不在界面上再判一遍。
  // 写失败静默降级：内存值照常生效，只给角落一行小字，不弹错误页。
  state.prefState = {
    // 与 gui/prefs.py 的 DEFAULTS 一致（single_file 自 2026-11-27 起默认开）。
    // 这里只是 app_info 回来之前的占位，真实值随后端下发。
    delete_source: false, outdir: "", format: "epub", fonts: true, single_file: true, theme: "system"
  };
  state.prefHintTimer = null;
  state.delArmed = false;

  function prefHint(msg) {
    var n = state.el("pf-hint");
    if (!n) { return; }
    window.clearTimeout(state.prefHintTimer);
    if (!msg) { n.hidden = true; return; }
    n.textContent = msg;
    n.hidden = false;
    state.prefHintTimer = window.setTimeout(function () { n.hidden = true; }, 3200);
  }

  // 两块印 ↔ 后端三档。至少点亮一块由调用方守：最后一块亮着的不动。
  function prefTicks(fmt) {
    return { epub: fmt !== "azw3", azw3: fmt === "azw3" || fmt === "epub+azw3" };
  }

  function setPrefChk(id, on) {
    var b = state.el(id);
    if (!b) { return; }
    b.classList.toggle("on", !!on);
    b.setAttribute("aria-checked", on ? "true" : "false");
  }

  // 长路径甲方案：先试全文，放不下就「头…尾」——头保留到能放下为止，
  // 末两级固定。④ summary 与偏好页共用；lead 只加在输出文字前，不参与路径拆段。
  function fitMiddle(node, full, lead) {
    // 量文字节点自己：它 overflow:hidden —— scrollWidth 是「内容要多宽」，
    // clientWidth 是「盒子给多宽」，两者一分就能判。量父级不行：父级的
    // scrollWidth 被 overflow 裁成和 clientWidth 一样，永远「放得下」。
    var prefix = lead || "";
    var put = function (value) { node.textContent = prefix + value; };
    var fits = function () { return node.scrollWidth <= node.clientWidth + 0.5; };
    put(full);
    if (fits()) { return; }
    var segs = full.split("\\");
    var tailN = Math.min(2, segs.length - 1);
    var tail = segs.slice(segs.length - tailN).join("\\");
    var lo = 1, hi = segs.length - tailN - 1, best = -1;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      put(segs.slice(0, mid).join("\\") + "\\…\\" + tail);
      if (fits()) { best = mid; lo = mid + 1; }
      else { hi = mid - 1; }
    }
    if (best > 0) {
      put(segs.slice(0, best).join("\\") + "\\…\\" + tail);
      return;
    }
    put("…\\" + segs[segs.length - 1]);
  }

  function drawPrefOutdir() {
    var v = state.el("pf-outdir-v");
    if (!v) { return; }
    var dir = String(state.prefState.outdir || "").trim();
    v.classList.toggle("pf-pth", !!dir);
    if (dir) { fitMiddle(v, dir); }
    else { v.textContent = "与书稿放在一起"; }
    // 叉的有无跟目录走；箭头在 .pf-pick 里，任何状态都不动它。
    var clear = state.el("pf-outdir-clear");
    if (clear) { clear.hidden = !dir; }
  }

  function drawPrefs() {
    var t = prefTicks(state.prefState.format);
    state.el("pf-fmt-epub").classList.toggle("on", t.epub);
    state.el("pf-fmt-azw3").classList.toggle("on", t.azw3);
    setPrefChk("pf-fonts", state.prefState.fonts);
    setPrefChk("pf-single", state.prefState.single_file);
    // 危险项的长按状态也跟着数据走：重开程序时偏好里是 true，就不该再要求长按。
    state.delArmed = !!state.prefState.delete_source;
    state.el("pf-del").classList.toggle("armed", state.delArmed);
    state.el("pf-danger").classList.toggle("show-note", state.delArmed);
    drawPrefOutdir();
  }

  // 先吃进内存（写失败也生效），再写盘；写失败只闪一句。
  function prefPatch(patch) {
    Object.keys(patch).forEach(function (k) { state.prefState[k] = patch[k]; });
    drawPrefs();
    var a = api();
    if (!a || !a.prefs_save) { return; }
    a.prefs_save(patch).then(function (res) {
      if (res && res.prefs) {
        state.prefState = res.prefs;
        drawPrefs();
      }
      if (!res || !res.ok) {
        prefHint("偏好没能存下来，这次的改动只在本次运行有效");
      } else {
        prefHint("");
      }
    }).catch(function () {
      prefHint("偏好没能存下来，这次的改动只在本次运行有效");
    });
  }

  function openPrefs() {
    // 甲「盖印」：先压深到 .80（120ms），压到底才换页；换页后印回弹。
    var seal = state.el("btn-prefs");
    if (seal) { seal.classList.add("pressing"); }
    window.setTimeout(function () {
      if (seal) { seal.classList.remove("pressing"); }
      setView("prefs");
      // 必须在视图**可见之后**再画：display:none 里 clientWidth 是 0，
      // fitMiddle 会把任何长路径都判成"放得下"（实测踩过）。
      drawPrefs();
    }, 120);
    // 每次进来重读一遍：别的程序改过偏好文件时不会显示旧值。
    var a = api();
    if (a && a.prefs_load) {
      a.prefs_load().then(function (res) {
        if (res && res.prefs) {
          state.prefState = res.prefs;
          if (res.prefs.theme) {
            state.themeMode = normalizeTheme(res.prefs.theme);
            applyTheme(state.themeMode);
          }
          if (document.body.getAttribute("data-view") === "prefs") { drawPrefs(); }
        }
      }).catch(function () {});
    }
  }

  function closePrefs() { setView("drop"); }

  (function () {
    state.el("btn-prefs").addEventListener("click", openPrefs);
    var back = state.el("pf-back");
    if (back) { back.addEventListener("click", closePrefs); }

    // 输出格式：至少点亮一块 —— 点最后一块亮着的不动。
    [["pf-fmt-epub", "epub"], ["pf-fmt-azw3", "azw3"]].forEach(function (pair) {
      var btn = state.el(pair[0]);
      if (!btn) { return; }
      btn.addEventListener("click", function () {
        var t = prefTicks(state.prefState.format);
        var onNow = pair[1] === "epub" ? t.epub : t.azw3;
        var other = pair[1] === "epub" ? t.azw3 : t.epub;
        // toggle：点亮的关掉、点灭的点亮。**只剩一块亮着时，点它自己不动**
        // （不灭、也不跳到另一块）—— 设计稿口径，开发者 2026-11-28 裁定。
        var next = !onNow;
        if (!next && !other) { return; }
        t[pair[1]] = next;
        prefPatch({ format: t.epub && t.azw3 ? "epub+azw3" : (t.azw3 ? "azw3" : "epub") });
      });
    });

    var fonts = state.el("pf-fonts");
    if (fonts) {
      fonts.addEventListener("click", function () {
        prefPatch({ fonts: !state.prefState.fonts });
      });
    }
    var single = state.el("pf-single");
    if (single) {
      single.addEventListener("click", function () {
        prefPatch({ single_file: !state.prefState.single_file });
      });
    }
    var outdir = state.el("pf-outdir");
    if (outdir) {
      outdir.addEventListener("click", function () {
        var a = api();
        if (!a || !a.pick_dir) { return; }
        a.pick_dir(state.prefState.outdir || "").then(function (res) {
          if (!res || !res.path) { return; }
          prefPatch({ outdir: res.path });
        }).catch(function () {});
      });
    }
    // 清空 = 把偏好里的 outdir 置空（回到「与书稿放在一起」），不是写一个空串目录。
    var clear = state.el("pf-outdir-clear");
    if (clear) {
      clear.addEventListener("click", function () {
        prefPatch({ outdir: "" });
      });
    }

    // 删去原稿：共享按住确认；浮字在灌满后常驻，撤销才收起。
    var del = state.el("pf-del");
    var danger = state.el("pf-danger");
    if (!del || !danger) { return; }

    function setArmed(on) {
      state.delArmed = !!on;
      del.classList.toggle("armed", state.delArmed);
    }

    var hold = makeHoldButton(del, {
      isArmed: function () { return state.delArmed; },
      setArmed: setArmed,
      onStart: function () { danger.classList.add("show-note"); },
      onComplete: function () {
        danger.classList.add("show-note");
        prefPatch({ delete_source: true });
      },
      onUndo: function () {
        danger.classList.remove("show-note");
        prefPatch({ delete_source: false });
      },
      onStopWhenDisarmed: function () {
        if (!state.delArmed) { danger.classList.remove("show-note"); }
      }
    });

    // 已有测试与调用仍可用这一名；机制已在 makeHoldButton。
    function stopHold() { return hold.stop(); }
  })();

