# 发试用包：流程

试用包 = `dist/huoban-<源码版本或提交>-win64.zip`，里面是 PyInstaller 的 onedir 产物
（`huoban/huoban.exe` + `huoban/_internal/`）。

**`dist/` 整个目录被 `.gitignore` 忽略**，所以这份流程文档放 `docs/`。

> **纯网页版版本**（例如 0.6.0）：没有桌面 zip 资产。仍然打 tag、建 GitHub Release 并写 Release 说明，但**不构建/上传 zip 与 `.sha256`**；下面以桌面 zip 为中心的打包步骤与包内自查不适用于这种版本，网页版自查走 `web/README.md` 的构建自检。

## 包里不带任何说明文件（2026-11-17 起）

2026-11-17 开发者定：**测试包里不放 `使用说明.txt`，`dist/` 里也不放，两边都不要**；
此要求适用于此后所有版本。包内只有 PyInstaller 产物，`dist/` 里同版只留 zip 与它的 `.sha256`。

历史沿革（只作背景）：`dist/` 曾同时躺着四份说明（`README-试用包.md`、`试用包说明.md`、
`使用说明.txt`、`_zip_readme.txt`），2026-11-06 收敛为与当时那一版一致的一份
`使用说明.txt`（旧三份移到 `backups/trash-20261106/dist-readmes/`，没删）；2026-11-17 连这一份
也取消。**旧 zip 里带的说明是历史产物，别拿它当现行口径。**

## 两个坑仍在（原来写在说明里的那两条）

说明文件取消了，但这两件事仍然成立，用户遇到时按此解释：

1. **解压到工作区之外**。不要解压在开发目录（源码所在的那一层）里面 —— Windows 会给带
   「低完整性等级」标记的目录里的 .NET 程序集上锁，程序一闪就退，报
   `Failed to resolve Python.Runtime.Loader.Initialize`。解压到桌面、D 盘或任何普通目录都行。
2. **别只把 exe 拖出来**。`huoban.exe` 旁边的 `_internal` 是整个运行时，必须一起待着；
   想挪地方就整个 `huoban` 文件夹一起挪。

这两条踩过两次，每次都像是「程序写坏了」——一次是解压到工作区导致 .NET 拒绝加载程序集、
exe 一闪就退；一次是只拖了 exe 出来、缺 `_internal`。它们跟界面无关，但用户第一反应一定是
「界面坏了」。

## 打包步骤

    cd <项目根>
    python -m PyInstaller build/gui.spec --noconfirm --clean

然后：

1. 确认 `dist/huoban/huoban.exe --selftest` 通过。
2. 把 `dist/huoban/` 打成 zip，**保留 `huoban/` 这一层目录**，文件名
   `huoban-<版本号或提交>-win64.zip`，放 `dist/`。
3. 生成 `.sha256`（与 zip 同名 + `.sha256`）。
4. 在 `CHANGELOG.md` 对应版本条目末尾补一句：**本节试用包是哪个文件、随本版构建**，
   例如「桌面试用包为 `huoban-<版本号>-win64.zip`，随本版一起构建。」
   **必须写出包名** —— 只写「试用包随本版构建」看不出是哪个文件，
   读者没法拿它去对 `dist/` 里的压缩包。

**可用性自查**（发出去之前跑一遍）：

- `dist/huoban/_internal/fonts/` 里应当有 **2 个 `.otf` + 1 个 `.ttf`**，以及 **4 份许可证
  `.txt`**（`OFL-NotoSerifCJK.txt` / `OFL-HanaMinB.txt` / `Hanazono-Font-License.txt` /
  `OFL-LXGWWenKai.txt`）。
  缺了就是 `build/gui.spec` 的许可证收集段出了问题 —— SIL OFL 1.1 要求分发字体副本时附带许可证。
- zip 文件名里的版本号与 `huoban/__init__.py` 的 `__version__` **两方一致**。
- 包内与 `dist/` 根下都没有任何说明文件（2026-11-17 新口径）。

## 发版后同步到 GitHub Release

**时间节点**：只在开发者**明确说「发版」之后**才动 GitHub。打包、提交、推送都不算发版，
不许自己判断「差不多了」就发。

**打 tag 之前必须看远端 CI**：推 main 后等这一次运行结束、**全部 job 绿了才允许打 tag**；
CI 红了先修，不许带着红打 tag，也不许带着红手动发 Release。

**CI 不建 Release**：workflow 里的发布上传步骤**已移除**。发版由人（管家）用**本地已经验过的那一份包**
手动做，Release 资产必须与本地包**字节数与 SHA256 一致**。理由：CI 另打一个包，会让
「Release 里是不是我验过的那份」无法回答。

**动作**（顺序固定）：

1. 打 tag：`v<版本号>`（如 `v0.3.0`），与 release 名「活板 <版本号>」对应；
2. 用 GitHub CLI 建 release：`gh release create`，说明取自 `CHANGELOG.md` 对应版本段落；
3. 桌面版版本上传两个文件：**本地已经验过的那一份** zip 与 `.sha256`——字节数与 SHA256 要与本地一致；
   **纯网页版版本没有 zip 资产，跳过上传文件这一步**，只保留 tag 与 Release 说明。

**硬约束**：上传到 GitHub 的 zip **不许包含 `使用说明.txt`**，与本地包同一口径——
包内只有 `huoban/` 一层目录。

**硬约束：GitHub 上的 release 必须与仓库当前的代码版本一致**（2026-11-22 开发者定）。
不许出现「仓库 `__version__` 是 X、最新 release 是 Y」的错位——release 声称的那一版，
必须就是仓库里代码的那一版。

- **tag 必须指向 `__version__` 恰好等于该版本号的那个提交**，不是 HEAD。
  实例（2026-11-17 踩过的真坑）：0.3.0 的 zip 构建于 20:40，21:17 又合入了 0.3.1 的修复，
  那时 HEAD 上的 `__version__` 已是 0.3.1；所以 `v0.3.0` 只能打在 `dd73e0d`
  （该提交里 `__version__` 是 0.3.0），打 HEAD 会让 v0.3.0 声称包含包里没有的修复。
  打 tag 前先在目标提交上读一次 `huoban/__init__.py` 的 `__version__` 核对，别凭记忆。
- **发版时版本号一致**：`huoban/__init__.py` 的 `__version__`、tag `v<版本号>`、
  release 名「活板 <版本号>」；有桌面 zip 时还包括 zip 文件名里的版本号。

**推论与收口**：版本号一旦超过最新 release 的版本号，**必须二选一收口**——
① 立刻发版；② 把版本号退回与最新 release 一致的值。**不许让仓库长期挂着
「已升版本、未发版」的状态**：那种状态下任何人打 tag 都可能指向错误提交，
下载的人也会把旧包当新版本。

**发版前核对**：上面「发版时版本号一致」逐项对过；`git status` 干净（除忽略项）。

**`todo/` 不进 git**：整个目录被 `.gitignore` 忽略（`/todo/`），所以 todo 下的改动**不会**出现在
公开仓库的 `git status` 里；要判断 todo 的改动有没有落盘，**直接看文件本身**，不要看 `git status`。

**工具现状**（少踩坑）：本机 `gh` 已登录 `ChineseRyan`、有 `repo` 权限，可直接
`gh release create`；项目 remote 是 SSH，推送与 release 走两套通道，互不影响。

## 发给别人时还要注意

- 不同版本的「已知限制」会变。当前这些属于**设计**不是 bug：AZW3 每次字节不同
  （文件里带生成时刻的时间戳，不是内容有差异）、整本糊成一行的 txt 切不出章节（归 M4）、一次只接一个文件、
  EPUB 导入是重排不是转换、封面按书名确定性轮转。用户问到别当 bug，也别按旧的说明文本答复。
- 旧 zip 不必删：`dist/` 里按版本留档，各自的产物原样保留，便于对照复现。
