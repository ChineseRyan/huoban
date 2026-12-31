/* 活板网页版封面 Canvas 文字层（0.7.0 甲方案）。
   浏览器主线程用系统字体度量与落字；worker 负责版式与 textOps 规划。
   不请求同源字体母版或任何外网字体。 */
(function (global) {
  'use strict';

  var FAMILIES = {
    serif: '"Noto Serif SC", "Songti SC", "SimSun", serif',
    sans: '"Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif'
  };

  var _measureCache = new Map();
  var _measureCanvas = null;

  function familyStack(family) {
    return FAMILIES[String(family || 'serif')] || FAMILIES.serif;
  }

  function fontString(size, weight, family) {
    return String(weight || 400) + ' ' + String(size || 16) + 'px ' + familyStack(family);
  }

  function getMeasureCtx() {
    if (_measureCanvas) return _measureCanvas.getContext('2d');
    if (typeof document === 'undefined') return null;
    _measureCanvas = document.createElement('canvas');
    _measureCanvas.width = 8;
    _measureCanvas.height = 8;
    return _measureCanvas.getContext('2d');
  }

  function measureOne(ctx, text, size, weight, family) {
    var key = [String(text), String(size), String(weight || 400), String(family || 'serif')].join('|');
    if (_measureCache.has(key)) return _measureCache.get(key);
    ctx.font = fontString(size, weight, family);
    var w = ctx.measureText(String(text)).width;
    _measureCache.set(key, w);
    return w;
  }

  /* 批量量测：requests 接受 [[text,size,weight,family], ...] 或同字段对象数组。 */
  function measureBatch(requests) {
    var ctx = getMeasureCtx();
    if (!ctx) throw new Error('Canvas 2D 不可用');
    var out = [];
    var list = Array.isArray(requests) ? requests : [];
    for (var i = 0; i < list.length; i++) {
      var item = list[i];
      var text, size, weight, family;
      if (Array.isArray(item)) {
        text = item[0]; size = item[1]; weight = item[2]; family = item[3];
      } else {
        text = item && item.text; size = item && item.size;
        weight = item && item.weight; family = item && item.family;
      }
      out.push(measureOne(ctx, text == null ? '' : text, size, weight, family));
    }
    return out;
  }

  function fillStyle(fill) {
    if (Array.isArray(fill) || (fill && typeof fill === 'object' && fill.length >= 3)) {
      return 'rgb(' + Math.round(fill[0]) + ',' + Math.round(fill[1]) + ',' + Math.round(fill[2]) + ')';
    }
    return String(fill || '#000');
  }

  function loadImage(basePng) {
    return new Promise(function (resolve, reject) {
      var url = basePng;
      var revoke = null;
      if (basePng instanceof ArrayBuffer) {
        url = URL.createObjectURL(new Blob([basePng], { type: 'image/png' }));
        revoke = url;
      } else if (basePng && basePng.buffer instanceof ArrayBuffer) {
        url = URL.createObjectURL(new Blob([basePng], { type: 'image/png' }));
        revoke = url;
      } else if (basePng && typeof basePng === 'object' && typeof basePng.arrayBuffer === 'function') {
        url = URL.createObjectURL(basePng);
        revoke = url;
      }
      var img = new Image();
      img.onload = function () {
        if (revoke) { try { URL.revokeObjectURL(revoke); } catch (e) {} }
        resolve(img);
      };
      img.onerror = function () {
        if (revoke) { try { URL.revokeObjectURL(revoke); } catch (e) {} }
        reject(new Error('封面底图载入失败'));
      };
      img.src = String(url || '');
    });
  }

  function canvasToBytes(canvas) {
    return new Promise(function (resolve) {
      if (canvas.toBlob) {
        canvas.toBlob(function (blob) {
          if (!blob) { resolve(null); return; }
          blob.arrayBuffer().then(function (buf) {
            resolve(new Uint8Array(buf));
          }, function () { resolve(null); });
        }, 'image/png');
      } else {
        resolve(null);
      }
    });
  }

  function drawOps(ctx, ops) {
    var list = Array.isArray(ops) ? ops : [];
    for (var i = 0; i < list.length; i++) {
      var op = list[i] || {};
      var size = Number(op.size || 16);
      var weight = Number(op.weight || 400);
      var text = String(op.text == null ? '' : op.text);
      if (!text) continue;
      var color = fillStyle(op.fill);
      ctx.font = fontString(size, weight, op.family);
      ctx.fillStyle = color;
      ctx.textBaseline = 'alphabetic';
      var tracking = Number(op.tracking || 0);
      if (op.kind === 'v') {
        var step = size * Number(op.stepRatio || 1.05);
        ctx.textAlign = 'center';
        for (var ci = 0; ci < text.length; ci++) {
          ctx.fillText(text.charAt(ci), Number(op.x || 0), Number(op.y || 0) + ci * step + size * 0.88);
        }
        continue;
      }
      var w = 0;
      if (tracking) {
        for (var ti = 0; ti < text.length; ti++) {
          w += ctx.measureText(text.charAt(ti)).width;
          if (ti < text.length - 1) w += tracking;
        }
      } else {
        w = ctx.measureText(text).width;
      }
      var x = Number(op.x || 0);
      if (op.align === 'center') x -= w / 2;
      else if (op.align === 'right') x -= w;
      var y = Number(op.y || 0) + size * 0.88;
      if (tracking) {
        var cx = x;
        for (var cj = 0; cj < text.length; cj++) {
          var ch = text.charAt(cj);
          ctx.textAlign = 'left';
          ctx.fillText(ch, cx, y);
          cx += ctx.measureText(ch).width + tracking;
        }
      } else {
        ctx.textAlign = 'left';
        ctx.fillText(text, x, y);
      }
    }
  }

  function bytesToDataUrl(bytes) {
    var bin = '';
    var chunk = 0x8000;
    for (var i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return 'data:image/png;base64,' + btoa(bin);
  }

  function dataUrlToBytes(dataUrl) {
    var bin = atob(String(dataUrl || '').split(',')[1] || '');
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  /* 先画 Pillow 底图，再用系统字体栈按 textOps 绘字。
     只编码一次 PNG：优先 toBlob 拿字节再转 base64 dataUrl（保证两者同源同字节）；
     仅在 toBlob 不可用或返回空时退回一次 toDataURL 再解出字节。
     返回 Promise<{dataUrl, bytes, width, height}>。 */
  function composeCoverText(basePng, textOps, width, height) {
    return loadImage(basePng).then(function (img) {
      var w = Math.max(1, Math.round(Number(width) || img.naturalWidth || img.width || 600));
      var h = Math.max(1, Math.round(Number(height) || img.naturalHeight || img.height || 800));
      var canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      var ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('Canvas 2D 不可用');
      ctx.drawImage(img, 0, 0, w, h);
      drawOps(ctx, textOps);
      if (typeof canvas.toBlob === 'function') {
        return canvasToBytes(canvas).then(function (bytes) {
          if (bytes && bytes.length) return { dataUrl: bytesToDataUrl(bytes), bytes: bytes, width: w, height: h };
          var fallbackUrl = canvas.toDataURL('image/png');
          return { dataUrl: fallbackUrl, bytes: dataUrlToBytes(fallbackUrl), width: w, height: h };
        });
      }
      var onlyUrl = canvas.toDataURL('image/png');
      return Promise.resolve({ dataUrl: onlyUrl, bytes: dataUrlToBytes(onlyUrl), width: w, height: h });
    });
  }

  global.HuobanCoverCanvas = {
    FAMILIES: FAMILIES,
    familyStack: familyStack,
    fontString: fontString,
    measureBatch: measureBatch,
    composeCoverText: composeCoverText
  };
  global.measureCoverTextBatch = measureBatch;
  global.measureCoverText = measureBatch;
  global.composeCoverText = composeCoverText;
  global.composeCover = composeCoverText;
})(typeof window !== 'undefined' ? window : self);
