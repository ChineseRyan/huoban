# 文档地图（docs/）

> 2026-12-31 更新。下表是本目录的现役文档（含本文件）；要改代码/界面时读对应的那几份。

## 现役（有效）

| 文件 | 是什么 | 什么时候读 |
|---|---|---|
| [README.md](README.md) | 本文件：docs/ 文档地图 | 找文档入口时 |
| [gui-design.md](gui-design.md) | 桌面界面的设计权威 | 要改 `gui/` 下任何东西之前读它 |
| [project-framework.md](project-framework.md) | 架构树、入口、运行方式、测试怎么跑、环境 | 改代码或跑测试之前读它 |
| [release-package.md](release-package.md) | 发版流程：打包步骤、发出前自查、GitHub Release 同步、网页版双平台发布（GitHub Pages 主站 + WorkBuddy 备用；含纯网页版无 zip 资产口径） | 准备发版/打包给别人的时候 |
| [release-link-checklist.md](release-link-checklist.md) | 发版前七条链路清单与打勾规矩（`tools/cut_tag.py` 会先跑自动半段） | 准备打 tag / 发版之前 |
| [bugfix-workflow.md](bugfix-workflow.md) | 修 bug 的流程：怎么定位、怎么定版本、修完怎么算完、决策笔记什么时候写 | 接到一个 bug、或修完一个 bug 的时候 |
| [design-workflow.md](design-workflow.md) | 设计需求的流程：需求边界、三稿对比、开发者评判、定稿留痕、落地验收、设计资产同步 | 接到一个设计需求、或出稿/落地的时候 |
| [design-assets.md](design-assets.md) | 设计资产清单：图标 / 底纹 / 背景 / 印面在哪、谁在用、母版与生成关系、新增资产怎么登记 | 要找素材、换素材、加素材之前 |
| [decisions-test-hardening.md](decisions-test-hardening.md) | 测试补强决策：哪些场景进 CI、止损与挂账口径（CI 的 `browser-e2e` 注释引用它） | 改 CI 测试门禁或浏览器场景时 |
| [decisions-0.5.0-round1.md](decisions-0.5.0-round1.md) | 0.5.0 第一轮界面裁决记录 | 查 0.5.0 界面取舍依据时 |
| [decisions-0.5.0-design-language-audit.md](decisions-0.5.0-design-language-audit.md) | 0.5.0 设计语言审计清单逐条裁决 | 查设计语言审计判词时 |
| [rule-enforcement-ledger.md](rule-enforcement-ledger.md) | 规矩台账：`AGENTS.md` 每条规矩靠什么拦住 | 想知道某条项目规矩有没有机器门禁时 |
| [scope-0.7.0.md](scope-0.7.0.md) | 0.7.0 范围与开发测试基线：目标、边界、验收、发布约束、风险与双轨交接 | 参与 0.7.0 开发或测试前 |
| [test-plan-0.7.0.md](test-plan-0.7.0.md) | 0.7.0 测试计划：环境路径、共享契约冻结项、字体夹具、用例矩阵、既有断言清单、基线核对与 CI/发版通过标准 | 参与 0.7.0 开发实现或测试验证前 |
| [test-report-0.7.0.md](test-report-0.7.0.md) | 0.7.0 测试报告：自动化/门禁结果、真实浏览器与打包场景、测试期缺陷与发布建议 | 0.7.0 验收与发版评审前 |
| [release-review-0.7.0.md](release-review-0.7.0.md) | 0.7.0 验收与发版评审：开发/测试汇总、遗留风险与待裁决项、发版与 Pages 同步避坑步骤 | 0.7.0 人工评审与正式发布前 |
| [release-record-0.7.0.md](release-record-0.7.0.md) | 0.7.0 发布记录：tag/Release/Pages 结果、发布前门禁、七条链路结论与发版后冒烟验证 | 查 0.7.0 发版凭据或复盘发布时 |
| [release-record-0.7.1.md](release-record-0.7.1.md) | 0.7.1 发布记录：关于页加载修复的 tag/Release/Pages 结果、门禁与线上核验 | 查 0.7.1 发版凭据或复盘发布时 |
| [release-record-0.7.2.md](release-record-0.7.2.md) | 0.7.2 发布记录：手机端确认书名与封面页顶栏修复的 tag/Release/Pages 结果、门禁与线上核验 | 查 0.7.2 发版凭据或复盘发布时 |
| [release-record-0.7.3.md](release-record-0.7.3.md) | 0.7.3 发布记录：整体审查修复批的 tag/Release/Pages/WorkBuddy 结果、门禁、双端线上真浏览器核验与 MSYS base 踩坑 | 查 0.7.3 发版凭据或复盘发布时 |
| [licenses/](licenses/README.md) | 三份内嵌字体的许可证原文（OFL 1.1 三份 + Hanazono Font License 一份，共四份文本）与来源说明 | 改字体、发版、或有人问「这字库能商用吗」的时候 |

**`gui-design.md` 是带病上岗的**：2026-11-06 复核发现视图数、js_api 方法表、验收里的测试计数三处与代码不符，
已在原文逐处标注订正块（不是悄悄改掉，因为要看得出「设计当初怎么想的」与「代码现在是什么」的差）。
**「视图」与「后端：`gui/api.py`（js_api）」两节一律以 `gui/ui.html` / `gui/api.py` 为准。**

## 归档与素材

- `archive/` —— 历轮界面交接与逐屏挑刺的历史记录，共五份：`ui-handoff.md`（前端交接）、
  `ui-review-round2.md`（第二轮挑刺记录）、`ui-handover.md`（第 3 轮交接）、
  `ui-handover-round3.md`（第 3 轮收尾交接）、`round3-closing.md`（round3 判据账本）。
  每份开头都有「已归档」警示块：**不是现行规范，别照着它判**。本目录不随公开仓库发布
  （`.gitignore` 忽略，本地留存）。
- `images/` —— README 与文档里的展示图。

## 项目根的另外三份

- `README.md` —— 面向使用者的全貌（能用什么、怎么跑、每个模块在干什么、测试怎么跑）。
- `AGENTS.md` —— 面向改代码的人的契约：铁律 / 代码约定 / 测试约定 / 文档约定 / 版本更新原则 / 项目开发管理（架构与测试怎么跑见 `docs/project-framework.md`）。
- `CHANGELOG.md` —— 每个版本改了什么。
