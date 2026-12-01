#!/usr/bin/env python3
r"""查远端 CI 绿不绿：只看 GitHub 上的记录，不从本地 diff 猜分支。

用法：
    python -B tools/check_remote_ci.py
    python -B tools/check_remote_ci.py --branch main
    python -B tools/check_remote_ci.py --json

判据（四条全满足才算绿）：
  1. `gh run list --branch <branch>` 拿得到最近一次运行；
  2. 这次运行 status=completed；
  3. 这次运行覆盖的提交 `headSha` 就是远端 `<branch>` 当前的提交
     （`git ls-remote origin refs/heads/<branch>`）—— 免得「绿的是旧提交、
     新提交还没跑过」被当成绿；
  4. 这次运行的**每一个 job** conclusion 都是 success。

已完成的运行如果被取消（cancelled）或有 job 非 success，一律按红处理。

`gh` / `git` 的路径不写死：先 PATH，再按 host-env.md 的登记找（复用同目录的
check_env.py），找不到就报清楚 —— 这也是「一份事实来源」的用途。

退出码：
    0  绿
    1  红：运行失败、有 job 非 success、或被取消
    2  查不到 / 还没跑完：没有运行记录、还在跑、gh 或 git 不可用、
       远端分支当前提交与最近一次运行不一致
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN_FIELDS = "databaseId,status,conclusion,headBranch,headSha,workflowName,createdAt,url"


def _tool(name: str) -> dict:
    """按 PATH → host-env.md 的顺序找一个可执行文件（复用 check_env 的解析）。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import check_env  # noqa: PLC0415 - 同目录脚本，按需导入避免顶层副作用

    table = check_env.load_tool_table()
    return check_env.resolve_tool(name, table)


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _short(sha: str) -> str:
    return (sha or "")[:7]


def check_remote_ci(branch: str = "main") -> dict:
    """跑完四道判据，返回 {"ok", "exit", "reason", "run", "jobs"}。

    不 raise：调用方（cut_tag.py 或命令行）只看返回的那个 exit。
    """
    result: dict = {"ok": False, "exit": 2, "branch": branch, "reason": "", "run": {}, "jobs": []}

    gh = _tool("gh")
    if gh["status"] != "found":
        result["reason"] = f"找不到 gh 命令（{gh.get('reason', '未知原因')}）"
        return result
    git = _tool("git")
    if git["status"] != "found":
        result["reason"] = f"找不到 git 命令（{git.get('reason', '未知原因')}）"
        return result

    listed = _run(
        [gh["path"], "run", "list", "--branch", branch, "--limit", "1", "--json", RUN_FIELDS],
    )
    if listed.returncode != 0:
        result["reason"] = "gh run list 失败：" + (listed.stderr.strip() or listed.stdout.strip())
        return result
    try:
        runs = json.loads(listed.stdout or "[]")
    except json.JSONDecodeError as exc:
        result["reason"] = f"gh run list 的输出不是 JSON：{exc}"
        return result
    if not runs:
        result["reason"] = f"origin/{branch} 上查不到任何 GitHub Actions 运行记录"
        return result

    run = runs[0]
    result["run"] = {
        "id": run.get("databaseId"),
        "url": run.get("url"),
        "headSha": run.get("headSha"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "workflowName": run.get("workflowName"),
        "createdAt": run.get("createdAt"),
    }
    if run.get("status") != "completed":
        result["reason"] = (
            f"最近一次运行（id={run.get('databaseId')}）还在跑：status={run.get('status')}"
        )
        return result

    remote = _run([git["path"], "ls-remote", "origin", f"refs/heads/{branch}"])
    if remote.returncode != 0:
        result["reason"] = "git ls-remote 失败：" + (remote.stderr.strip() or remote.stdout.strip())
        return result
    remote_sha = (remote.stdout.split() or [""])[0]
    if remote_sha and run.get("headSha") and remote_sha != run["headSha"]:
        result["reason"] = (
            f"最近一次运行测的是 {_short(run['headSha'])}，"
            f"origin/{branch} 现在指向 {_short(remote_sha)} —— 新提交还没跑过"
        )
        return result

    viewed = _run(
        [gh["path"], "run", "view", str(run.get("databaseId")), "--json", "status,conclusion,jobs"],
    )
    if viewed.returncode != 0:
        result["reason"] = "gh run view 失败：" + (viewed.stderr.strip() or viewed.stdout.strip())
        return result
    try:
        detail = json.loads(viewed.stdout or "{}")
    except json.JSONDecodeError as exc:
        result["reason"] = f"gh run view 的输出不是 JSON：{exc}"
        return result

    jobs = [
        {"name": job.get("name"), "conclusion": job.get("conclusion")}
        for job in (detail.get("jobs") or [])
    ]
    result["jobs"] = jobs
    if not jobs:
        result["reason"] = "这次运行里没有任何 job —— 没法判断绿不绿"
        return result

    bad = [job for job in jobs if job["conclusion"] != "success"]
    conclusion = detail.get("conclusion") or run.get("conclusion")
    if bad or conclusion != "success":
        names = "、".join(f"{job['name']}={job['conclusion']}" for job in bad) or "<无 job 明细>"
        result["exit"] = 1
        result["reason"] = f"最近一次运行不是全绿：result={conclusion}；未成功的 job：{names}"
        return result

    result["ok"] = True
    result["exit"] = 0
    result["reason"] = (
        f"origin/{branch} 最近一次运行 {run.get('databaseId')}"
        f"（{_short(run.get('headSha'))}，{run.get('workflowName')}）"
        f"的 {len(jobs)} 个 job 全部成功"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="查远端 GitHub Actions 最近一次运行是否全绿")
    parser.add_argument("--branch", default="main", help="远端分支名（默认 main）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    result = check_remote_ci(args.branch)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        prefix = "CI 绿" if result["ok"] else ("CI 红" if result["exit"] == 1 else "查不到")
        print(f"{prefix}：{result['reason']}")
        url = result["run"].get("url")
        if url:
            print(f"运行页：{url}")
    return result["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
