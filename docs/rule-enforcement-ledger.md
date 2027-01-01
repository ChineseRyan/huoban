# 规矩台账：AGENTS.md 每条规矩靠什么拦住

审计日期：2026-12-01（2026-12-26 复核订正；2027-01-01 更新）｜ 对象：项目根 `AGENTS.md`

> 2027-01-01 更新：按开发者决定同步清理现行制度中的 AI 岗位角色表述（依据私有库决策笔记 `workflow-rules-without-ai-roles.md`），
> 上方分档结论仍按 2026-12-26 复核口径保留；文末新增「下一步门禁化候选」，供后续把硬门槛转成工具门禁时取用。

## 读法（四档强弱）

从强到弱：

- **机制**：结构上做不到——代码会拒绝、或只剩一种做法，想犯也犯不了。
- **检查**：有测试 / CI / 脚本，一犯就报错。
- **人眼**：机器不报错，但交差时有固定的人看（截图、报告、评审）。
- **文档**：只写在文件里；跳过它不会有任何反馈。
- **没人拦**：连「谁会看」都没有——违反了不进任何交付物、也进不了任何检查项。

> 台词一句：本台账自己也是**文档**，它不拦任何事；要真拦，得往左边一档搬。

| 规矩（原文要点） | 靠什么拦住（具体文件名 / 命令 / 机制） | 强度 | 备注 |
|---|---|---|---|
| 用户 / 开发者两个词不可混用 | 无 | 文档 | 写错不会被发现；只能靠读者纠正 |
| 永不修改用户输入文件（默认只读；授权后只移回收站；输出另建目录） | `huoban/writes.py` 的 `ensure_safe_target` / `atomic_write` 拒绝同文件与链接目标；`tests/test_writes.py`、`test_epub.py`、`test_gui.py`、`test_format.py` 的别名用例；0.4.2 的 17 个对抗场景 | 机制 | 写盘统一走一层，属于「没地方犯」 |
| 不提供、不引导任何小说获取渠道 | 无 | 没人拦 | 没有检查点；只有对外文案评审时可能被看到；无机器可判，已判靠人 |
| 库代码只返回数据，不 print；出口只有命令行与启动器 | `pyproject.toml` 全局启用 ruff `select = ["ALL"]`（含 T201），只豁免 `huoban/cli.py` 与 `gui/launcher.py`；另有 `tests/test_cleanreport.py` 的 `case_no_stdout` 与 `test_cli.py` 的 stdout 断言 | 检查（全量档） | CI 阻断档只跑 `--select F,E9,B`，不跑 T201；print 漏进库代码要靠全量 ruff 档拦住 |
| 参考实现可以读，代码行不能抄 | 发版只查许可文件齐不齐（`tools/check_package_assets.py`、`tests/test_project_meta.py`） | 文档 | 没有抄袭检测；靠人眼与自律 |
| 逐个脚本直跑，看末行 `N/M passed`，不用 pytest | CI workflow 的逐脚本循环；`tests/test_project_meta.py` 的 `case_ci_workflow_runs_the_project_gates` 断言命令里无 pytest | 检查 | 本地跑 pytest 不会报错，只有 CI 拦 |
| 新增判定规则必须配套用例，先红后绿 | 无（红证据只有报告自述） | 文档 | 没人复跑红证据；可要求交差附「注释掉实现再跑一次」的输出 |
| 不写会失效的值（行号、章节序号、测试条数、旧控件名） | 代码行号定位（文件名加 `:行号`）与 `§N` 由 `tools/check_doc_format.py` 扫现行规则文档 + `tests/test_check_doc_format.py`（CI 直跑） | 部分检查 | 测试条数与旧控件名属语义类仍靠人眼与定期审计；代码围栏、`docs/gui-design.md`、历史快照豁免 |
| 标题只写文字，不写序号 | `tools/check_doc_format.py` 扫标题行（豁免版本号标题与 `S1` 类代码键名）+ `tests/test_check_doc_format.py`（CI） | 检查（现行规则文档） | 历史快照与 `docs/gui-design.md` 不在清单内；其它文档标题仍靠人眼 |
| 引用章节写标题名，不写 `§N` / 「第 X 节」 | `tools/check_doc_format.py` 正则匹配 `§` 加数字与「第 N 节」（「第 N 步」不误拦）+ `tests/test_check_doc_format.py`（CI） | 检查（现行规则文档） | 其它非清单文档仍靠人眼 |
| 不按体积审计（20 KB 只属 DSH 契约层与知识层） | 无 | 文档 | 与 DSH 的边界靠人记 |
| 版本号四原则（x.y.z 语义、第三位可内部、第二位要用户可感知、第一位开发者定；只说发版未指版本号时仅 bug 修复可递增 z 位） | `tools/check_version.py`（与 CHANGELOG、tag 一致）；CI 的 tag 硬门禁；`tests/test_project_meta.py` | 检查 | 只查一致性；x/y/z 的语义与 z 位例外场景没有机器判据 |
| 改代码 / 跑测试前读 `docs/project-framework.md` | 无 | 没人拦 | 无法观测；无机器可判，已判靠人 |
| 「为什么这么定」先查 `docs/notes/`，查不到问开发者、不推断；代码里的「决定N」要指回对应笔记 | 待写 `tools/check_decision_refs.py`：扫 `huoban/`、`gui/`、`tools/`、`tests/` 里的 `决定N` → 对 `docs/notes/ui-round2-decisions.md` 编号表；缺号或笔记缺失时打印引用点并退出 1（本单只登记，脚本未写） | 检查（部分） | 只覆盖引用完整性；「先查不推断」仍靠人 |
| BUG 管理办法（定位→商定→写 todo→测试→验收→归档；没验收不算修完） | 部分：测试与冒烟可跑；流程本身无检查 | 文档 | `todo/` 不进 git，「没验收」没有机器判据 |
| 设计管理办法（三稿、评判、定稿、落地验收、资产同步） | 无 | 文档 | 自审清单与三稿靠人看 |
| `todo/` 当前版本条目全部解决后主动打包测试包 | `python -B tools/todo_state.py` 报未关闭条目；`tools/cut_tag.py` 本机预检强制所有 `x.y.z.md` 版本文件未关闭条目为 0（`--allow-open-todo` 开发者豁免除外） | 检查 | 2026-12-02 落地状态工具；2027-01-01 接入打 tag 前阻断，豁免须写进 `docs/release-record-<版本>.md` |
| GitHub release 必须与仓库代码版本一致（tag 指向相符提交、错位立刻收口） | `tools/check_version.py --require-tag` + CI tag 门禁 + `tests/test_project_meta.py`；远程 release 比对靠人 | 检查 | 最新 release 在远端，CI 不查；靠发版人比对页面 |
| 新增 / 替换设计资产必须登记、有母版的一并入库 | 登记有无由 `tools/check_design_assets.py` 对照 `gui/assets/` 与清单（根文件 / 底纹族表 / 背景主干 / 排除名单）+ `tests/test_check_design_assets.py`（CI）+ `cut_tag.py` 预检 | 部分检查 | 2027-01-01 落地漏登记阻断；母版是否入库与派生关系仍靠人眼 |
| 宣传资产规矩（私有库 `promo/`，成品不进任何仓库） | 无 | 文档 | 把成品放进公开仓库也不会红 |

## 「没人拦」清单（3 条：2 条纯靠人 + 1 条部分可查）

1. 不提供、不引导任何小说获取渠道。（无机器可判，靠人）
2. 改代码 / 跑测试前读 `docs/project-framework.md`。（无机器可判，靠人）
3. 「为什么这么定」先查 `docs/notes/`、不自己推断（含「决定N」要指回对应笔记）。引用完整性可机器查（见上表）；「先查」靠人。

另有一条**次一级**：宣传成品的位置规约——表里记「文档」，实际也接近没人拦（放错位置不会触发检查，只是理论上能被看到）。

前两条纯属「无法从产物看出来」；第 3 条只剩「先查不推断」靠人；次一级那条是「看得到但不有人固定看」。`todo/` 那条已由 `tools/todo_state.py` 抬到检查档。

## 三条被纠正的事：现在靠什么、还能不能更强

### CI 红了 48 小时没人看

- 现在靠什么：`docs/release-package.md` 新写的「打 tag 之前必须看远端 CI」——**文档**档。
- 更强的拦法（可做，检查→机制）：
  - 加 `tools/check_remote_ci.py`：查 main 最近一次 CI 运行，非成功就退出非零（一条命令能跑）；
  - 更进一步：把「建 tag」收成 `tools/cut_tag.py`，先跑上面的检查、绿了才建 tag——**唯一入口即机制**。
  - 不用分支保护 / 仓库 hook（开发者已判这类做法不必提）。

### `todo/` 被 gitignore，把「`git status` 没变化」推断成「改回原样」

- 现在靠什么：`docs/release-package.md` 新写的「todo 不进 git，直接看文件本身」——**文档**档。
- 更强的拦法：
  - **机制（需开发者同意改布局）**：把现行 `todo/` 放进私有库 `huoban-notes`，项目里的 `todo/` 做联接点；这样改动在私有库 `git status` 里可见，不再靠推断。
  - **检查（代价小）**：加 `tools/todo_state.py` 打印每个 todo 文件的 mtime + sha256，交差时贴输出——至少能看出「有没有变」。

### `Get-Command` 扫 PATH 查不到就报「ruff 没装」

- 现在靠什么：`knowledge/host-env.md` 记了工具路径——**文档**档。
- 更强的拦法（检查）：
  - 加 `tools/check_env.py`：同时查 PATH 与 `host-env.md` 里登记的绝对路径，输出 found / missing 清单；
  - 定一条交差口径：凡报「某工具没装」，必须附这条命令的输出。
  - 不把绝对路径硬编码进所有脚本（路径会变，反而制造新的失败）。

> 首轮审计注记（2026-12-01 历史说明）：首轮只读 `AGENTS.md`、新增本台账；后续复核与 2027-01-01 同步更新已修订本台账。

## 门禁化进度与后续候选

> 2027-01-01 更新。第一批三项已落地为工具与门禁（依据私有库决策笔记 `release-gates-from-doc-rules.md`）：
> 设计资产登记对照（`tools/check_design_assets.py` + CI 测试 + `cut_tag.py` 预检）、现行文档硬格式（`tools/check_doc_format.py` + CI 测试 + `cut_tag.py` 预检）、
> `todo/` 版本文件未关闭阻断（`tools/todo_state.py` + `cut_tag.py` 预检，含 `--allow-open-todo` 显式豁免）。
> 下列是尚未落地的后续候选，**当前尚未写进工具脚本**；实现需另经开发者确认。

| 规矩（出处） | 可机器判的条件与建议落点 | 建议档位 | 不能机器判的部分 |
|---|---|---|---|
| 八尺寸回归防假绿（`docs/design-workflow.md`「落地与验收」） | 包装 `tools/ui_resize_check.js`：必传 URL、退出码为 0、末行报 8 个尺寸全过，且每档括号内地标数大于 0，缺一非零退出；仅在 `gui/ui.html` 有改动的发版核对触发 | 检查 | 「什么时候算改动界面」可由 `git diff` 路径判，审美仍靠开发者逐屏验收 |
| 先红后绿、同一份代码两次结果不同不当绿（`AGENTS.md`「测试约定」） | 提供一个统一的循环复跑入口：连跑指定脚本直到失败、每次保存完整输出到本机忽略目录并在汇报里给路径，替代各会话临时手写循环 | 检查（工具辅助；证据是否齐仍靠汇报与定期审计抽查） | 跨会话「先写用例还是先写实现」的次序不能靠单次绿证，仍需审计抽查 |
| 定稿、三稿豁免、视觉方向、版本号、开发者验收与发版授权 | 不做自动放行脚本；发版前核对清单显式列出这些人工确认项，缺确认即停 | 人眼（开发者本人） | 拍板权本身属于开发者，不交给脚本 |
