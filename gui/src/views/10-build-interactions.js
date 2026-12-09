  // ---------- 交互 ----------

  // 整个窗口都是落点，但可点的只有裁切线围出的那个框（0.2.2 收窄）：监听挂在
  // 热区 #drop-hot 上，别再挂回 #drop-area —— 两份监听会连弹两次文件框。
  state.el("drop-hot").addEventListener("click", function () {
    var a = api();
    if (!a) { return; }
    a.pick_file().then(function (res) {
      var paths = (res && res.paths) || [];
      if (paths.length) { startImport(paths[0]); }
      else if (res && res.error) {
        showError("打不开文件选择框", res.error, { step: 1, stepName: "拖进一本书" });
      }
    }).catch(function (err) {
      showError("打不开文件选择框", "没能打开文件选择框。再点一次试试。",
        { step: 1, stepName: "拖进一本书", detail: String(err) });
    });
  });

  state.el("drop-hot").addEventListener("keydown", function (ev) {
    var key = ev.key || "";
    if (key !== "Enter" && key !== " " && key !== "Space" && key !== "Spacebar") { return; }
    ev.preventDefault();
    if (ev.repeat) { return; }
    state.el("drop-hot").click();
  });

