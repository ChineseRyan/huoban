#!/usr/bin/env python3
r"""建 tag 的唯一入口：远端 CI 绿 + 版本对得上，两道都过才建 annotated tag。

用法：
    python -B tools/cut_tag.py --dry-run      # 只检查，不建
    python -B tools/cut_tag.py                # 全部门过了才建
    python -B tools/cut_tag.py --allow-open-todo   # 开发者明确豁免 todo 未关闭条目时

门（顺序执行，任一道没过就退出，什么都不建）：

  0. **本机规则门禁**（先于远端检查，本地秒级失败）：
     - `tools/check_design_assets.py`：`gui/assets/` 与 `docs/design-assets.md` 登记对照；
     - `tools/check_doc_format.py`：现行制度文档硬格式；
     - `todo/` 版本文件未关闭核对（本机存在 `todo/` 时才查）：任何 `x.y.z.md` 仍有未关闭
       条目都拒绝建 tag；开发者确认豁免须显式传 `--allow-open-todo` 并在汇报中说明。
  1. **远端 CI**：跑 `tools/check_remote_ci.py --branch <branch>`（默认 main）。
     红、还在跑、查不到都算没过 —— 别拿本地绿当远端绿（台账里「CI 红了 48
     小时没人看」那一条就是靠这一步从文档档抬到检查档）。
  2.5 **发版前七条链路**：跑 `tools/check_release_links.py`
     （`docs/release-link-checklist.md`）。任何「自动」项红就拒绝建 tag（和 CI
     不绿一样处理）；人工项（第 1、4、6 条的人工半段）只打印提醒、不拦；
     第 7 条没找到发行包是「跳过」，不当通过、不拦。
  2. **版本**：跑 `tools/check_version.py`（`__version__` 必须与 CHANGELOG
     最新条目一致），再核对 tag 名 == `v<__version__>`、且这个 tag 还没建过。

  为什么不直接跑 `check_version.py --require-tag`：它要求
  `refs/tags/<tag>` **已经存在且指向 HEAD** —— 那是建完 tag 之后 CI 才跑得
  通的门禁；建 tag 之前跑它必红（鸡生蛋）。所以这里用等价检查：版本一致 +
  tag 名对得上 + tag 还不存在。

建完打印 tag 名与它指向的提交短哈希。

退出码：
    0  建好了（`--dry-run`：两道都过，只打印会建什么）
    1  某道检查没过（CI 非绿 / 版本不一致 / tag 已存在），什么都没建
    2  环境或用法错误（找不到 git、检查脚本缺失、`git tag` 本身失败），什么都没建
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"


def _tool(name: str) -> dict:
    """按 PATH → host-env.md 的顺序找一个可执行文件（复用 check_env 的解析）。"""
    sys.path.insert(0, str(TOOLS))
    import check_env  # noqa: PLC0415 - 同目录脚本，按需导入

    return check_env.resolve_tool(name, check_env.load_tool_table())


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _echo(proc: subprocess.CompletedProcess) -> None:
    """把被调脚本说过的话原样转出来（别让用户猜是哪一道没过）。"""
    for stream in (proc.stdout, proc.stderr):
        text = (stream or "").strip()
        if text:
            print(text)


def _require_tools() -> tuple[dict[str, str], str]:
    """找齐 git / gh；缺任何一个都返回（空表, 人话原因）。"""
    found: dict[str, str] = {}
    for name in ("git", "gh"):
        info = _tool(name)
        if info["status"] != "found":
            return {}, f"找不到 {name} 命令（{info.get('reason', '未知原因')}）"
        found[name] = info["path"]
    return found, ""


def _missing_scripts() -> list[str]:
    names = (
        "check_remote_ci.py", "check_version.py", "check_release_links.py",
        "check_design_assets.py", "check_doc_format.py", "todo_state.py",
    )
    return [str(TOOLS / name) for name in names if not (TOOLS / name).is_file()]


def _remote_branch_sha(gh_path: str, branch: str) -> tuple[str, str]:
    """走 gh API（HTTPS）拿远端分支当前提交，不依赖 SSH 22 端口。"""
    remote = _run(
        [gh_path, "api", f"repos/{{owner}}/{{repo}}/commits/{branch}", "--jq", ".sha"],
    )
    if remote.returncode != 0:
        return "", "gh api 查不到远端分支提交：" + (
            remote.stderr.strip() or remote.stdout.strip()
        )
    sha = remote.stdout.strip()
    if not sha:
        return "", "gh api 没返回远端分支提交哈希"
    return sha, ""


def local_gate_errors(
    allow_open_todo: bool = False,
    root: Path = ROOT,
    tools_dir: Path = TOOLS,
) -> tuple[int, str]:
    """本机规则门禁：设计资产登记、现行文档硬格式、todo 版本文件未关闭核对。

    返回 (退出码, 输出文本)：0 通过（或显式豁免给警告），1 规则门禁未过，2 检查工具自身出错。
    `todo/` 不存在时跳过 todo 项；前置检查失败立即返回，不再往下跑。
    """
    logs: list[str] = []
    for name in ("check_design_assets.py", "check_doc_format.py"):
        proc = _run([sys.executable, "-B", str(tools_dir / name), "--root", str(root)])
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if out:
            logs.append(out)
        if proc.returncode != 0:
            return (1 if proc.returncode == 1 else 2), "\n".join(logs)

    todo_dir = Path(root) / "todo"
    if todo_dir.is_dir():
        proc = _run([
            sys.executable, "-B", str(tools_dir / "todo_state.py"),
            "--todo-dir", str(todo_dir), "--json",
        ])
        if proc.returncode != 0:
            logs.append((proc.stderr or proc.stdout or "todo_state.py 执行失败").strip())
            return 2, "\n".join(logs)
        data = json.loads(proc.stdout)
        bad = [f for f in data.get("files", []) if f.get("is_versioned") and f.get("open_entries", 0) > 0]
        if bad:
            detail = "、".join(f"{f['name']}（未关闭 {f['open_entries']} 条）" for f in bad)
            if not allow_open_todo:
                logs.append(f"本机 todo 门禁未过：版本文件仍有未关闭条目：{detail}；"
                            "先验收归档，或开发者确认豁免时加 --allow-open-todo。")
                return 1, "\n".join(logs)
            logs.append(f"警告：--allow-open-todo 已豁免未关闭版本文件：{detail}")
    return 0, "\n".join(logs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="建 tag 的唯一入口：本机规则门禁 + 远端 CI 绿 + 版本一致，全过才建",
    )
    parser.add_argument("--branch", default="main", help="查远端 CI 用的分支（默认 main）")
    parser.add_argument("--dry-run", action="store_true", help="只检查，不建 tag")
    parser.add_argument(
        "--allow-open-todo",
        action="store_true",
        help="开发者明确豁免 todo 版本文件未关闭条目（仅本次检查放行，需人工记录）",
    )
    parser.add_argument(
        "--message",
        default="",
        help="annotated tag 的说明（默认「活板 <版本>」）",
    )
    args = parser.parse_args(argv)

    tool_paths, tool_error = _require_tools()
    missing_scripts = _missing_scripts()
    if tool_error or missing_scripts:
        msg = tool_error or ("缺少检查脚本：" + "、".join(missing_scripts))
        print(msg, file=sys.stderr)
        return 2
    git_path = tool_paths["git"]
    gh_path = tool_paths["gh"]

    # ---- 第零道：本机规则门禁（资产登记、文档格式、todo 未关闭核对） ----
    gate_code, gate_msg = local_gate_errors(args.allow_open_todo)
    print(gate_msg)
    if gate_code:
        print(f"拒绝建 tag：本机规则门禁未过（退出码 {gate_code}）", file=sys.stderr)
        return gate_code

    # ---- 第一道：远端 CI ----
    ci = _run(
        [sys.executable, "-B", str(TOOLS / "check_remote_ci.py"), "--branch", args.branch],
    )
    _echo(ci)
    if ci.returncode != 0:
        print(
            f"拒绝建 tag：远端 CI 没绿（check_remote_ci.py 退出码 {ci.returncode}）",
            file=sys.stderr,
        )
        return 1

    # ---- 第 2.5 道：发版前七条链路（docs/release-link-checklist.md）----
    # 有任何「自动」项红就拒绝建 tag（和 CI 不绿一样处理）；人工项只打印提醒，不拦；
    # 第 7 条没找到发行包是「跳过」，不当通过，也不拦。`check_release_links.py` 已列出。
    links = _run([sys.executable, "-B", str(TOOLS / "check_release_links.py")])
    _echo(links)
    if links.returncode != 0:
        print(
            f"拒绝建 tag：发版链路检查有自动项红（check_release_links.py 退出码 {links.returncode}）",
            file=sys.stderr,
        )
        return 1

    # ---- 第二道：版本（--require-tag 的建 tag 前等价检查）----
    # 先确认本地 HEAD 就是远端那个提交：check_remote_ci 只保证「最近一次运行
    # = origin 当前提交」，本地若还有没推的提交，tag 会指向 CI 从没测过的东西。
    # 远端提交走 gh API（HTTPS），不依赖 SSH 22 端口。
    head_full = _run([git_path, "rev-parse", "HEAD"]).stdout.strip()
    remote_sha, remote_error = _remote_branch_sha(gh_path, args.branch)
    if remote_error:
        print("拒绝建 tag：" + remote_error, file=sys.stderr)
        return 2
    if head_full and head_full != remote_sha:
        print(
            f"拒绝建 tag：本地 HEAD {head_full[:7]} 与 origin/{args.branch} "
            f"{remote_sha[:7]} 不一致 —— tag 会指向没跑过 CI 的提交，先把提交推上去",
            file=sys.stderr,
        )
        return 1

    ver = _run([sys.executable, "-B", str(TOOLS / "check_version.py")])
    _echo(ver)
    if ver.returncode != 0:
        print("拒绝建 tag：版本检查没过（__version__ 与 CHANGELOG 不一致）", file=sys.stderr)
        return 1
    match = re.search(r"版本一致：([0-9]+\.[0-9]+\.[0-9]+)", ver.stdout)
    if match is None:
        print(f"拒绝建 tag：读不出版本号（check_version.py 输出变了）：{ver.stdout!r}", file=sys.stderr)
        return 2
    version = match.group(1)
    tag = f"v{version}"

    existing = _run([git_path, "rev-parse", "-q", "--verify", f"refs/tags/{tag}"])
    if existing.returncode == 0:
        short = (existing.stdout or "").strip()[:7]
        print(
            f"拒绝建 tag：{tag} 已经存在（指向 {short}）。"
            "要重打就先删旧 tag 或升版本号 —— 这一个入口不会覆盖已有 tag。",
            file=sys.stderr,
        )
        return 1

    head = _run([git_path, "rev-parse", "--short", "HEAD"])
    if head.returncode != 0:
        print("拒绝建 tag：拿不到 HEAD 的提交哈希", file=sys.stderr)
        return 2
    short_hash = (head.stdout or "").strip()

    if args.dry_run:
        print(f"两道门都过了（--dry-run，没有建）：会建 {tag} → {short_hash}")
        return 0

    message = args.message.strip() or f"活板 {version}"
    made = _run([git_path, "tag", "-a", tag, "-m", message])
    if made.returncode != 0:
        print("git tag 失败：" + (made.stderr.strip() or made.stdout.strip()), file=sys.stderr)
        return 2
    print(f"已建 tag {tag} → {short_hash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
