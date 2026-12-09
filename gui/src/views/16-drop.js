  // ---------- 拖放：一团墨跟着手 ----------
  //
  // drop 监听由 Python 端用 DOMEventHandler 注册（docs/gui-design.md 的「三个实现陷阱」一节陷阱 1）：JS 这边拿不到
  // 绝对路径，dragover 阶段连文件名都没有。所以这里只做两件事：
  // ① 拦住默认行为 —— 没有 preventDefault，WebView2 会直接把窗口导航到被
  //    拖进来的那个文件上，界面就没了；
  // ② 摆一团跟手的墨、把题字换成「请松手」，让画面知道"松手就行"。
  //
  // 悬停期不判书/非书（2026-11-17 开发者定）：实测 dragenter / dragover 里
  // getAsFile() 与 webkitGetAsEntry() 一律是 null，.lnk 连 MIME 都没有 ——
  // 判了也是猜。判词留给松手后的 Python：它拿得到路径，按后缀给结论。
  // 实测记录见 _shot/drag_spike.log，取舍见 docs/notes/drag-welcome-five-colors.md。

  // 墨的五支色：四支印色取自封面色板（gui/cover.py 的六套配色），一支是正文墨。
  // 用户之后挑封面见的也是这一套，不是随手找五个好看的颜色。
  //   l / d  ：浅色档、深色档的 RGB 三元组，喂给 rgba(var(--tone), …)
  //   sl / sd：同一支的实色，题字用
  // 每次拖拽抽一支，整段拖拽不换（跳色像故障）。第一支是兜底默认。
  state.DRAG_COLORS = [
    { l: "168, 58, 46", d: "214, 94, 77", sl: "#A83A2E", sd: "#D65E4D" },
    { l: "44, 108, 95", d: "111, 167, 154", sl: "#2C6C5F", sd: "#6FA79A" },
    { l: "53, 87, 125", d: "143, 176, 214", sl: "#35577D", sd: "#8FB0D6" },
    { l: "142, 75, 38", d: "201, 138, 91", sl: "#8E4B26", sd: "#C98A5B" },
    { l: "27, 29, 30", d: "232, 228, 218", sl: "#1B1D1E", sd: "#E8E4DA" }
  ];

  function pickDragTone() {
    var area = state.el("drop-area");
    var c = state.DRAG_COLORS[Math.floor(Math.random() * state.DRAG_COLORS.length)];
    area.style.setProperty("--tone-l", c.l);
    area.style.setProperty("--tone-d", c.d);
    area.style.setProperty("--solid-l", c.sl);
    area.style.setProperty("--solid-d", c.sd);
  }

  // 这次拖的到底是不是文件。悬停期只剩这一个可靠信号（实测，见上）：
  // 拖文件时 types 里一定有 "Files"；拖网页里选中的文字、拖一个图片链接都没有。
  // 没有就不表态 —— 不摆墨团、不改字。
  function isFileDrag(dt) {
    if (!dt || !dt.types) { return false; }
    for (var i = 0; i < dt.types.length; i++) {
      if (dt.types[i] === "Files") { return true; }
    }
    return false;
  }

  // 墨心跟手：坐标量成相对 #drop-area 的像素值，写进两个 CSS 变量。
  //
  // 这一次拖拽里墨团是否已经就过位。收墨时复位 —— 下次拖进来又要重新就位一次。
  //
  // 第一次显形那一帧要特殊处理：平时 --x/--y 是兜底的 50%，那是相对墨团自身
  // 560px 算的，落在区域左上 280,280 处。要是带着 420ms 的 transform 过渡显形，
  // 墨团会从那儿一路飘到光标，看着像从别处飞过来。所以首次写坐标时先挂上
  // bloom-snap 关掉过渡，写完逼一次样式计算让坐标当场就位，再把类摘掉。
  state.bloomSeated = false;

  function placeBloom(ev) {
    var area = state.el("drop-area");
    var box = area.getBoundingClientRect();
    var first = !state.bloomSeated;
    if (first) { area.classList.add("bloom-snap"); }
    area.style.setProperty("--x", (ev.clientX - box.left) + "px");
    area.style.setProperty("--y", (ev.clientY - box.top) + "px");
    if (first) {
      window.getComputedStyle(area.querySelector(".bloom")).transform;
      area.classList.remove("bloom-snap");
      state.bloomSeated = true;
    }
  }

  // dropState: "" 平时 / "drag" 拖着文件（迎宾态：墨团染色 +「请松手」）
  function setDropState(dropState) {
    var area = state.el("drop-area");
    if (dropState) { area.setAttribute("data-drop", dropState); }
    else { area.removeAttribute("data-drop"); state.bloomSeated = false; }
    document.body.setAttribute("data-drop-active", dropState ? "1" : "0");
  }

  ["dragenter", "dragover"].forEach(function (name) {
    document.addEventListener(name, function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      if (ev.dataTransfer) { ev.dataTransfer.dropEffect = "copy"; }
      var area = state.el("drop-area");
      // 只在首屏吃这一手：拖着文件从别的屏路过时不该冒出一团墨
      if (document.body.getAttribute("data-view") !== "drop") { return; }
      // 拖的不是文件（网页里选中的文字、拖一个图片链接）就不表态：
      // 不摆墨团、不改字 —— 松手也不会发生什么。
      if (!isFileDrag(ev.dataTransfer)) { return; }
      // 一次拖拽只抽一次色：dragover 会连着来几十次，每次都重抽就成了跳色
      if (area.getAttribute("data-drop") !== "drag") {
        pickDragTone();
        setDropState("drag");
      }
      placeBloom(ev);
    }, false);
  });
  ["dragleave", "dragend"].forEach(function (name) {
    document.addEventListener(name, function (ev) {
      ev.preventDefault();
      // 只有真的离开窗口才收墨：在子元素之间移动也会触发 dragleave
      if (name === "dragleave" && ev.relatedTarget) { return; }
      setDropState("");
    }, false);
  });

  // 松手必须收墨，但**不是立刻**：.txt 松手瞬间跳回「把书拖到此处」就是
  // 无条件清态造成的（0.2.3 第 2 条）。现在的规矩：
  //   已表态（迎宾态「请松手」）→ 保持到 __onDropPath 到达；
  //   兜底 750ms：拖的是网页文字 / 图片时 Python 取不到路径，__onDropPath
  //   根本不会来，到点自己清态并复位墨团；
  //   完全没表态 → 立即清，不留残影。
  //
  // 默认行为**必须在 JS 侧兜底拦住**（2026-11-22 定因），绝对路径仍由 Python 侧
  // 的 DOMEventHandler 取，两者互不干扰 —— 这是两件事，别混成一件：
  //   · 取路径：只有 Python 侧的 DOMEventHandler 拿得到 `pywebviewFullPath`，
  //     JS 这边拿不到，所以注册必须在 Python 侧（见 gui/app.py 的 _register_drop）。
  //   · 拦默认动作：谁拦都行，而且 JS 侧**必须**拦。Python 侧那条路要
  //     `num_listeners > 0` 才起效，而页面从 pywebview 注入运行时起就能接收鼠标 ——
  //     到 _register_drop 做完两次 evaluate_js 之间有一段窗口期，那时没有任何人
  //     preventDefault，WebView2 的 AllowExternalDrop（默认 True）会接管，
  //     表现为偶发弹出系统的「打开文件」窗口。
  //
  // 补这一句**不会妨碍取路径**：pywebview 在 dom/element.py 生成的 handler 是
  //     function(e){ e.preventDefault(); window.pywebview._jsApiCallback(...) }
  // —— preventDefault 在前、取路径的 postMessageWithAdditionalObjects 在后，
  // 同一个函数内；而且 preventDefault 只取消默认动作，不阻止事件送达其它监听器。
  // 所以谁要是想把这句删掉，先看 tests/test_gui.py 的
  // case_ui_drop_listener_blocks_the_default_action。
  state.dropClearTimer = null;

  function scheduleDropClear() {
    if (state.dropClearTimer) { clearTimeout(state.dropClearTimer); }
    state.dropClearTimer = setTimeout(function () {
      state.dropClearTimer = null;
      setDropState("");
    }, 750);
  }

  document.addEventListener("drop", function (ev) {
    // 兜底拦默认行为（见上面那段）：与 Python 侧是否已注册无关。
    ev.preventDefault();
    var area = state.el("drop-area");
    var dropEventState = area.getAttribute("data-drop");
    if (dropEventState === "drag") {
      scheduleDropClear();
    } else {
      setDropState("");
    }
  }, false);

  // Python 端拿到绝对路径后调这个（utils.py 注入的 pywebviewFullPath 只在
  // 那一侧可见，JS 这里拿不到，只能由 Python 转回来）。
  // 先取消兜底定时器：否则它会带着旧状态在导入页/错误页里再动一次。
  window.__onDropPath = function (path) {
    if (state.dropClearTimer) { clearTimeout(state.dropClearTimer); state.dropClearTimer = null; }
    setDropState("");
    startImport(path);
  };

