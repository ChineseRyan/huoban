"""4 倍截图逐像素量墨迹中线（#W39 第 2、3 条；#W135 扩到偏好页那一行）。

为什么不用 DOM 的 rect：薄盒子的 top+height/2 只是「盒子中心」，不等于「字的墨迹中心」——
`line-height`、上下 padding、字形 ascent/descent 都会让墨迹偏离盒中心。管家明确说过
「薄盒子量会得出假绿」，所以这里走像素：

  1. Python 起一个 HTTP 桥（复用 tools/e2e_ui.py 的 Bridge/Handler），把 gui/api.py 挂成 /api；
  2. Node（tools/e2e_ink_capture.js）起 headless Chrome、驱动页面到目标屏、
     对每个元素 `Page.captureScreenshot{scale:4}` 截图；
  3. Python 用 Pillow 逐行数「与背景不同的像素」，取第一个/最后一个有墨迹的行当上下缘，
     中线 = 上下缘像素中心的中点；
  4. 两两比中线，差超阈值报红。

两种 target：
  meta  —— ④ 页「输出到」那一行三段字（输出到 / 跟随偏好 / 选目录），阈值 0.5px；
           另附下划线与 padding A/B。
  prefs —— 偏好页「输出到」那一行：路径文字 + 右侧箭头，深浅两版各量一次，阈值 1px。

用法：
    python tools/e2e_ink.py --target meta
    python tools/e2e_ink.py --target prefs --chrome <chrome> --sample <txt> [--mutate]
    python tools/e2e_ink.py --target prefs --json-out <path>   # 机器可读结果
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import e2e_ui as harness  # noqa: E402  —— 复用它的 HTTP 桥与 pywebview 桩

SAMPLE_SRC = Path(r"D:\新建文件夹 (2)\用户提供的书\高尔基-童年.txt")
SCALE = 4
INK_THRESHOLD = 40        # RGB 单通道差超过它算墨迹
INK_MIN_PIXELS = 6        # 一行至少这么多墨迹像素才当"有字"（滤掉抗锯齿噪声）
LINE_MIN_RATIO = 0.55     # 一行墨迹像素占到图宽这个比例 → 当它是下划线
PREFS_TOLERANCE = 1.0     # 偏好页「文字 vs 箭头」的判据：1px 以内（开发者定）


# ---------------------------------------------------------------------------
# 起桥 + 截
# ---------------------------------------------------------------------------


def start_bridge(tmp: Path, sample_src: Path | None = None):
    sample_dir = tmp / "samples"
    sample_dir.mkdir(parents=True, exist_ok=True)
    src = Path(sample_src) if sample_src else SAMPLE_SRC
    if not src.is_file():
        raise SystemExit(f"样本不存在：{src}")
    sample = sample_dir / src.name
    shutil.copyfile(src, sample)

    os.environ["HUOBAN_PREFS_PATH"] = str(tmp / "prefs.json")
    os.environ["HUOBAN_WORK_ROOT"] = str(tmp / "work")

    bridge = harness.Bridge()
    bridge.ui_html = (ROOT / "gui" / "ui.html").read_text(encoding="utf-8")
    bridge.env = {"sample": str(sample), "tmp": str(tmp)}
    from gui.api import Api

    bridge.api = Api()
    harness.Handler.bridge = bridge
    httpd = harness.ThreadingHTTPServer(("127.0.0.1", 0), harness.Handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port, sample


def capture(tmp: Path, port: int, sample: Path, shot_dir: Path, *,
            target: str = "meta", mutate: bool = False, equiv: bool = False) -> dict:
    url = f"http://127.0.0.1:{port}/ui.html"
    cmd = [
        "node", str(ROOT / "tools" / "e2e_ink_capture.js"),
        url, str(shot_dir), str(sample), f"--target={target}",
    ]
    if mutate:
        cmd.append("--mutate")
    if equiv:
        cmd.append("--equiv")
    print(f"→ 起浏览器截图（4 倍，target={target}{'，反证变异' if mutate else ''}）…")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=420)
    if r.returncode != 0:
        raise SystemExit("✗ 截图失败：\n" + (r.stderr or r.stdout)[-1500:])
    data = json.loads((shot_dir / "rects.json").read_text(encoding="utf-8"))
    return data


# ---------------------------------------------------------------------------
# 像素分析
# ---------------------------------------------------------------------------


def _background(im: Image.Image) -> tuple[int, int, int]:
    w, h = im.size
    px = im.load()
    pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
           (w // 2, 0), (w // 2, h - 1)]
    acc = [0, 0, 0]
    for x, y in pts:
        c = px[x, y]
        acc[0] += c[0]
        acc[1] += c[1]
        acc[2] += c[2]
    n = len(pts)
    return (acc[0] // n, acc[1] // n, acc[2] // n)


def row_ink_counts(im: Image.Image, bg: tuple[int, int, int], step: int = 2,
                   thresh: int = INK_THRESHOLD) -> list[int]:
    """每一行的墨迹像素数（横向隔 step 采一点，够用且快）。"""
    w, h = im.size
    px = im.load()
    out = []
    for y in range(h):
        cnt = 0
        for x in range(0, w, step):
            c = px[x, y]
            if (abs(c[0] - bg[0]) > thresh
                    or abs(c[1] - bg[1]) > thresh
                    or abs(c[2] - bg[2]) > thresh):
                cnt += 1
        out.append(cnt)
    return out


def text_band(im: Image.Image, *, min_pixels: int = INK_MIN_PIXELS,
              step: int = 2) -> dict:
    """文字墨迹的上下缘与中线（全部换算成 CSS 坐标，图是 4 倍）。

    `min_pixels`/`step` 是给「又小又细的字形」用的：13px 的箭头 `›` 在 4 倍图里
    只有 48px 宽、笔画 3–4 px，按 step=2 采样后每行最多 3 个点，会被默认阈值 6
    当成噪声丢掉。箭头这类元素传 step=1、min_pixels=2。
    """
    bg = _background(im)
    counts = row_ink_counts(im, bg, step=step)
    ys = [y for y, c in enumerate(counts) if c >= min_pixels]
    if not ys:
        return {"ok": False, "bg": bg, "rows": counts}
    y_top, y_bottom = ys[0], ys[-1]
    return {
        "ok": True,
        "bg": bg,
        "rows": counts,
        "y_top_px": y_top,
        "y_bottom_px": y_bottom,
        "top_css": (y_top + 0.5) / SCALE,
        "bottom_css": (y_bottom + 0.5) / SCALE,
        "mid_css": ((y_top + y_bottom) / 2 + 0.5) / SCALE,
        "height_css": (y_bottom - y_top + 1) / SCALE,
    }


def underline_rows(im: Image.Image) -> dict:
    """输入框那条下划线：找「墨迹像素接近满宽」的行，取最下面那一段。

    下划线的颜色是 `--rule-soft`（深色档 11% 白），跟背景只差二十几，
    用文字那套阈值（40）根本扫不到 —— 这里单独放低到 10。
    """
    bg = _background(im)
    step = 2
    counts = row_ink_counts(im, bg, step=step, thresh=10)
    w = im.size[0]
    # counts 是「采样点数」，最大就是 w/step —— 阈值也得按采样后的数量算，
    # 拿 w*0.55 当阈值会永远够不着（第一版就是这么没找到的）。
    need = (w / step) * LINE_MIN_RATIO
    ys = [y for y, c in enumerate(counts) if c >= need]
    if not ys:
        return {"ok": False, "bg": bg, "max_count": max(counts), "need": need, "img_w": w}
    # 取最后一段连续的
    seg = [ys[-1]]
    for y in reversed(ys[:-1]):
        if seg[0] - y <= 2:
            seg.append(y)
        else:
            break
    seg.sort()
    return {
        "ok": True,
        "rows_px": seg,
        "y_css": ((seg[0] + seg[-1]) / 2 + 0.5) / SCALE,
        "counts": [counts[y] for y in seg],
        "need": need,
        "img_w": w,
    }


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _measure_meta(*, sample_src: Path | None = None, mutate: bool = False,
                  json_out: Path | None = None) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="huoban-e2e-ink-"))
    shot_dir = tmp / "shots"
    httpd, port, sample = start_bridge(tmp, sample_src)
    try:
        data = capture(tmp, port, sample, shot_dir, target="meta", mutate=mutate)
    finally:
        httpd.shutdown()

    meta = data["meta"]
    items = data.get("items") or {}
    items_old = data.get("itemsOld") or {}
    print(f"视口 {meta['vw']}×{meta['vh']}，DPR={meta['dpr']}，截图 {SCALE} 倍")
    print(f"行高 {meta['row']['height']:.2f}，输入框 {meta['input']['top']:.2f}~"
          f"{meta['input']['bottom']:.2f}")

    names = [
        ("label", "「输出到」"),
        ("input_text", "「跟随偏好」"),
        ("btn", "「选目录」"),
    ]

    def analyze(bag: dict) -> dict:
        out = {}
        for key, label in names:
            info = bag.get(key)
            if not info:
                out[key] = None
                continue
            im = Image.open(info["file"]).convert("RGB")
            band = text_band(im)
            if not band.get("ok"):
                out[key] = None
                continue
            clip_y = info["clip"]["y"]
            out[key] = {
                "label": label,
                "clip_y": clip_y,
                "top": clip_y + band["top_css"],
                "bottom": clip_y + band["bottom_css"],
                "mid": clip_y + band["mid_css"],
                "height": band["height_css"],
                "px_rows": (band["y_top_px"], band["y_bottom_px"]),
            }
        return out

    def underline_of(bag: dict):
        info = bag.get("input")
        if not info:
            return None
        im_full = Image.open(info["file"]).convert("RGB")
        u = underline_rows(im_full)
        if not u.get("ok"):
            return {"ok": False, "info": u}
        return {"ok": True, "y": info["clip"]["y"] + u["y_css"],
                "rows": u["rows_px"], "img": im_full.size}

    now = analyze(items)
    old = analyze(items_old) if items_old else {}
    if any(v is None for v in now.values()):
        print("✗ 有一张图里一个墨迹像素都没找到（见下方缺失项）")
        for k, v in now.items():
            if v is None:
                print("   缺：" + k)
        return 1

    ul_now = underline_of(items)
    ul_old = underline_of(items_old) if items_old else None

    print("\n=== 墨迹中线（4 倍截图逐像素）===")
    print("| 元素 | 现状（padding 4/5）上缘 / 下缘 / 中线 | 改前（3/6）中线 | 位移 |")
    print("|---|---|---|---|")
    for key, _label in names:
        r = now[key]
        o = old.get(key) if old else None
        shift = f"{o['mid'] - r['mid']:+.3f}px" if o else "—"
        omid = f"{o['mid']:.2f}" if o else "—"
        print(f"| {r['label']} | {r['top']:.2f} / {r['bottom']:.2f} / **{r['mid']:.2f}** | "
              f"{omid} | {shift} |")

    print("\n=== 三对中线差（判据：≤0.5px）===")
    bad = 0
    pairs = [
        ("label", "input_text", "「输出到」↔「跟随偏好」"),
        ("label", "btn", "「输出到」↔「选目录」"),
        ("input_text", "btn", "「跟随偏好」↔「选目录」"),
    ]
    pair_result: dict = {}
    for a, b, name in pairs:
        d = now[b]["mid"] - now[a]["mid"]
        ok = abs(d) <= 0.5
        if not ok:
            bad += 1
        pair_result[name] = {"diff": round(d, 4), "ok": ok, "tolerance": 0.5}
        print(f"  {'ok  ' if ok else 'FAIL'} {name}：{d:+.4f}px")

    if old:
        print("\n=== 对照：改前 padding（3/6）那组的同一对 ===")
        d_old = old["input_text"]["mid"] - old["label"]["mid"]
        print(f"  「输出到」↔「跟随偏好」改前 = {d_old:+.4f}px "
              f"（本次 {now['input_text']['mid'] - now['label']['mid']:+.4f}px）")
        print("  这就是「同一页面、同一视口、只换 padding」的 A/B，不掺版本差异。")

    print("\n=== 下划线（两组的 y 必须相同）===")
    if ul_now and ul_now.get("ok"):
        print(f"  现状：像素行 {ul_now['rows'][0]}–{ul_now['rows'][-1]} → "
              f"CSS y = **{ul_now['y']:.3f}**（4 倍图 {ul_now['img'][0]}×{ul_now['img'][1]}）")
        if ul_old and ul_old.get("ok"):
            dy = ul_now["y"] - ul_old["y"]
            ok = abs(dy) <= 0.25
            if not ok:
                bad += 1
            print(f"  改前：像素行 {ul_old['rows'][0]}–{ul_old['rows'][-1]} → "
                  f"CSS y = {ul_old['y']:.3f}")
            print(f"  差 = **{dy:+.3f}px** → "
                  f"{'ok（同一行像素，padding 没把它带歪）' if ok else 'FAIL'}")
        else:
            print("  改前那组没量到下划线")
    else:
        print("  没量到下划线：", ul_now.get("info") if ul_now else "没截图")

    print("\n" + ("✓ 现状三项两两差都在 0.5px 内" if not bad else f"✗ {bad} 项不过"))
    print(f"（临时目录：{tmp}）")
    if json_out:
        Path(json_out).write_text(json.dumps({
            "target": "meta", "mutate": bool(mutate), "ok": bad == 0,
            "pairs": pair_result,
            "mids": {k: round(v["mid"], 3) for k, v in now.items()},
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if not bad else 1


def _measure_prefs(*, sample_src: Path | None = None, mutate: bool = False,
                   equiv: bool = False, json_out: Path | None = None) -> int:
    """偏好页「输出到」那一行：文字 vs 右侧箭头，三个状态各量一次。

    三个状态：未配目录（15px serif「与书稿放在一起」）、长路径浅色、长路径深色。
    量法只有一种：4 倍截图逐像素取墨迹上下缘，不读 textContent 当字形。
    """
    tmp = Path(tempfile.mkdtemp(prefix="huoban-e2e-ink-prefs-"))
    shot_dir = tmp / "shots"
    httpd, port, sample = start_bridge(tmp, sample_src)
    try:
        data = capture(tmp, port, sample, shot_dir, target="prefs", mutate=mutate, equiv=equiv)
    finally:
        httpd.shutdown()

    states = data.get("states") or {}
    result: dict = {"target": "prefs", "mutate": bool(data.get("mutate")),
                    "equiv": bool(data.get("equiv")),
                    "tolerance_px": PREFS_TOLERANCE, "states": {}}
    bad = 0
    print("\n=== 偏好页「输出到」墨迹中线（4 倍截图逐像素）===")
    for key, cn in (("empty", "未配目录"), ("light", "长路径·浅色"), ("dark", "长路径·深色")):
        info = states.get(key) or {}
        items = info.get("items") or {}
        t_info = items.get("text")
        c_info = items.get("chev")
        if not t_info or not c_info:
            print(f"  ✗ {cn}：没截到 {'文字' if not t_info else '箭头'}")
            result["states"][key] = {"ok": False, "error": "截图缺失", "desc": info.get("desc")}
            bad += 1
            continue
        t_band = text_band(Image.open(t_info["file"]).convert("RGB"))
        # 箭头是内联 SVG、又小又细：逐像素采样、阈值降到 2，否则会被当成噪声丢光。
        c_band = text_band(Image.open(c_info["file"]).convert("RGB"), min_pixels=2, step=1)
        if not t_band.get("ok") or not c_band.get("ok"):
            print(f"  ✗ {cn}：有一张图里一个墨迹像素都没找到")
            result["states"][key] = {"ok": False, "error": "无墨迹像素", "desc": info.get("desc")}
            bad += 1
            continue
        t_mid = t_info["clip"]["y"] + t_band["mid_css"]
        c_mid = c_info["clip"]["y"] + c_band["mid_css"]
        diff = c_mid - t_mid
        diff_px = diff * SCALE
        ok = abs(diff) <= PREFS_TOLERANCE
        if not ok:
            bad += 1
        print(f"  {'ok  ' if ok else 'FAIL'} {cn}：文字中线 {t_mid:.2f}，箭头中线 {c_mid:.2f}，"
              f"差 {diff:+.3f}px（4 倍图 {diff_px:+.1f} 像素）；文字 {info.get('textContent')!r}")
        print(f"        文字像素行 {t_band['y_top_px']}–{t_band['y_bottom_px']}，"
              f"箭头像素行 {c_band['y_top_px']}–{c_band['y_bottom_px']}；"
              f"文字 {info.get('textFont')}，箭头 {info.get('chevFont')}")
        result["states"][key] = {
            "ok": ok, "desc": info.get("desc"),
            "text_mid": round(t_mid, 3), "chev_mid": round(c_mid, 3),
            "diff": round(diff, 3), "diff_px": round(diff_px, 2),
            "text_rows": [t_band["y_top_px"], t_band["y_bottom_px"]],
            "chev_rows": [c_band["y_top_px"], c_band["y_bottom_px"]],
            "text_content": info.get("textContent"), "chev_content": info.get("chevContent"),
        }
    empty = result["states"].get("empty") or {}
    light = result["states"].get("light") or {}
    dark = result["states"].get("dark") or {}
    print(f"\n  未配目录中线差 = {empty.get('diff')} px；浅色版中线差 = {light.get('diff')} px；"
          f"深色版 = {dark.get('diff')} px（判据 {PREFS_TOLERANCE:g}px 以内）")
    result["ok"] = bad == 0
    print("\n" + ("✓ 三个状态都在 1px 内" if not bad else f"✗ {bad} 个状态超过 1px"))
    print(f"（临时目录：{tmp}）")
    if json_out:
        Path(json_out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
    return 0 if not bad else 1


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="4 倍截图逐像素量墨迹中线")
    ap.add_argument("--target", choices=("meta", "prefs"), default="meta")
    ap.add_argument("--sample", default="")
    ap.add_argument("--chrome", default="")
    ap.add_argument("--mutate", action="store_true", help="反证：内存里把排版弄坏")
    ap.add_argument("--equiv", action="store_true",
                    help="等价改写：用字面值重声明同一组计算值，结果必须不变")
    ap.add_argument("--json-out", default="")
    ns = ap.parse_args(argv)
    if ns.chrome:
        os.environ["CHROME"] = ns.chrome
    sample = Path(ns.sample) if ns.sample else None
    json_out = Path(ns.json_out) if ns.json_out else None
    if ns.target == "prefs":
        return _measure_prefs(sample_src=sample, mutate=ns.mutate, equiv=ns.equiv,
                              json_out=json_out)
    return _measure_meta(sample_src=sample, mutate=ns.mutate, json_out=json_out)


if __name__ == "__main__":
    raise SystemExit(main())
