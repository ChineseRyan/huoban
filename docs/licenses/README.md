# 字体许可证（font licenses，历史留档）

> 0.7.0 起发行包与网页版**不再随带任何字体母版**；本目录的许可证原文只留仓库作历史说明，
> 不再打进 `_internal/fonts/`。下面关于 `fonts/` 随包/构建复制的描述属于历史口径。

本目录收存项目历史随包字体 / 内置字体的**字体**许可证原文。

项目根 `fonts/` 下的三个字体文件不入 git（约 82.7 MB），其许可证原文收在这里。

| 字体文件 | 用在哪 | 许可证 | 本目录的文本 |
|---|---|---|---|
| `fonts/NotoSerifCJKsc-Regular.otf` | 正文（宋体） | SIL OFL 1.1 | [`OFL-NotoSerifCJK.txt`](OFL-NotoSerifCJK.txt) |
| `fonts/LXGWWenKai-Regular.ttf` | 楷体（章标题 / 诗词 / 图说这类版面） | SIL OFL 1.1 | [`OFL-LXGWWenKai.txt`](OFL-LXGWWenKai.txt) |
| `fonts/HanaMinB.otf` | 扩展 B 区补字（日式字形） | 双许可：SIL OFL 1.1 **或** Hanazono Font License（二选一） | [`OFL-HanaMinB.txt`](OFL-HanaMinB.txt) + [`Hanazono-Font-License.txt`](Hanazono-Font-License.txt) |

## 文本从哪来（可复核）

**OFL 1.1 正文**（三份 OFL 文件里的那段，去掉空白后三份逐字相同）取自
[`notofonts/noto-cjk` 的 `Serif/LICENSE`](https://github.com/notofonts/noto-cjk/blob/main/Serif/LICENSE)
原文，未改写。这也是思源宋体 / Noto Serif CJK 的官方许可文本。

**Noto Serif CJK SC 的版权头**取自字体文件自身的 name 表（nameID 0 / 7 / 14）
与 [Google Fonts 的 `ofl/notoserifsc/OFL.txt`](https://github.com/google/fonts/blob/main/ofl/notoserifsc/OFL.txt)。
字体文件内记录的版权是 `© 2017-2024 Adobe (http://www.adobe.com/).`，
Google Fonts 的分发版头写 `Copyright 2012 Google Inc. All Rights Reserved.`，两者都列上。

**花园明朝 B 的版权头**取自 Debian `fonts-hanazono` 包的
[`debian/copyright`](https://sources.debian.org/src/fonts-hanazono/20170904-3/debian/copyright/)
（上游 `http://fonts.jp/hanazono/` 与 `http://glyphwiki.org/license.html` 现在都已 404，
Debian 包是能拿到原文的权威副本）。字体文件自身 nameID 0 写的是
`2007-2018 GlyphWiki. All Rights Reserved.`，与 Debian 记录的上游版权年份
（2008-2011）不一致 —— 两处都照原样保留在文本里，不做统一。

**霞鹜文楷的版权头**按字体自带许可证原文保留（`OFL-LXGWWenKai.txt` 首段）：
版权为 `2021-2026 LXGW` 与 `2020 The Klee Project Authors`，另带 Reserved Font Name
（霞鹜 / 霞鶩 / 落霞孤鹜 / 落霞孤鶩 / LXGW）与一段 ADDITIONAL PERMISSION，逐字未改。

## 一点说明

- 项目**内嵌的只是子集**（按每本书实际用到的字裁出来的），不是完整字库；
  但 OFL 管的是"Font Software 的副本"，子集仍然是副本，所以许可证照样要带。
- 0.7.0 起用户显式选择的本地字体不再走 OFL 白名单：只校验文件格式、可读性与字体自身
  `OS/2.fsType` 嵌入许可（受限位拒绝），许可由用户自行确认；也不再随包分发三份母版。
- 构建时（`build/gui.spec`）不再把 `fonts/` 或本目录的许可证复制进 `_internal/fonts/`。
