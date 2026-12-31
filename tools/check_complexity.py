"""W212 complexity ratchet: C901 / PLR0912 for Ruff, per-function baseline registry.

Existing hits are explicitly registered in `.github/complexity-exemptions.json`.
The registry may shrink, never grow. Any currently emitted hit that is not registered
fails; any registered key no longer emitted fails so stale exemptions are removed.
No functions are split or refactored merely to satisfy these checks.

Run: python -B tools/check_complexity.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / ".github" / "complexity-exemptions.json"
RULES = ("C901", "PLR0912")
BASELINE_TOTAL = 116

HitKey = tuple[str, str, str]


def relative_file(filename: str) -> str:
    """Return a stable repository-relative POSIX path."""
    path = Path(filename)
    if path.is_absolute():
        rel = os.path.relpath(path, ROOT)
    else:
        rel = os.path.relpath(ROOT / path, ROOT)
    return rel.replace(os.sep, "/")


def function_name(hit: dict) -> str:
    """Ruff C901 puts the name in text; PLR0912 needs `noqa_row` source."""
    rel = relative_file(hit["filename"])
    source_path = ROOT / rel
    row = int(hit.get("noqa_row") or hit["location"]["row"])
    def_line = ""
    if source_path.is_file():
        lines = source_path.read_text(encoding="utf-8").splitlines()
        if 0 < row <= len(lines):
            def_line = lines[row - 1]
    match = re.search(r"\bdef\s+([A-Za-z_]\w*)", def_line)
    if match:
        return match.group(1)
    message_match = re.search(r"`([A-Za-z_]\w*)`", hit.get("message", ""))
    return message_match.group(1) if message_match else "<unknown>"


def hit_key(hit: dict) -> HitKey:
    return (relative_file(hit["filename"]), function_name(hit), hit["code"])


def registry_keys(registry: dict) -> list[HitKey]:
    return [(entry["file"], entry["function"], entry["rule"]) for entry in registry["entries"]]


def evaluate(hits: list[HitKey], registered: list[HitKey], max_exemptions: int = BASELINE_TOTAL) -> list[str]:
    """Pure comparison used by the CLI and by negative verification."""
    current = set(hits)
    known = set(registered)
    problems = [f"UNREGISTERED {key}" for key in sorted(current - known)]
    problems.extend(f"STALE_EXEMPTION {key}" for key in sorted(known - current))
    if len(known) != len(registered):
        problems.append(f"DUPLICATE_EXEMPTIONS {len(registered) - len(known)}")
    if len(registered) > min(max_exemptions, BASELINE_TOTAL):
        problems.append(
            f"EXEMPTIONS_GREW registered={len(registered)} max={min(max_exemptions, BASELINE_TOTAL)}"
        )
    if max_exemptions > BASELINE_TOTAL:
        problems.append(f"MAX_EXEMPTIONS_GREW max={max_exemptions} baseline={BASELINE_TOTAL}")
    return problems


def registry_limit(registry: dict) -> int:
    value = registry.get("max_exemptions", BASELINE_TOTAL)
    if not isinstance(value, int) or value < 0:
        return 0
    return min(value, BASELINE_TOTAL)


def registry_problems(registry: dict) -> list[str]:
    problems = evaluate(registry_keys(registry), registry_keys(registry), registry_limit(registry))
    # `evaluate(registry, registry)` checks duplicates/limits, not hit/stale; stale was intentionally absent.
    problems = [p for p in problems if not p.startswith(("UNREGISTERED", "STALE_EXEMPTION"))]
    baseline_total = registry.get("baseline_total", BASELINE_TOTAL)
    if not isinstance(baseline_total, int) or baseline_total > BASELINE_TOTAL:
        problems.append(f"BASELINE_TOTAL_GREW value={baseline_total!r} baseline={BASELINE_TOTAL}")
    max_exemptions = registry.get("max_exemptions", BASELINE_TOTAL)
    if not isinstance(max_exemptions, int) or max_exemptions > BASELINE_TOTAL:
        problems.append(f"MAX_EXEMPTIONS_GREW max={max_exemptions!r} baseline={BASELINE_TOTAL}")
    if isinstance(max_exemptions, int) and max_exemptions != len(registry["entries"]):
        problems.append(
            f"MAX_EXEMPTIONS_SLACK max={max_exemptions} entries={len(registry['entries'])}"
        )
    for entry in registry["entries"]:
        for field in ("file", "function", "rule", "reason"):
            if not entry.get(field):
                problems.append(f"MISSING_FIELD {field} in {entry!r}")
        if entry.get("rule") not in RULES:
            problems.append(f"UNKNOWN_RULE {entry!r}")
    return problems


def tracked_files() -> set[str]:
    """Repository-relative POSIX paths that Git actually tracks.

    Local untracked probes must not change the gate: CI checks out only tracked
    files, so an exemption for an untracked file would look stale there while
    passing locally. Filtering to tracked files keeps both environments equal.
    """
    process = subprocess.run(  # noqa: S603 - fixed argv, no shell; this checker itself is a CLI.
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(f"git ls-files exited {process.returncode}: {process.stderr}")
    return {name.replace("\\", "/") for name in process.stdout.split("\0") if name}


def run_ruff(tracked: set[str]) -> list[dict]:
    process = subprocess.run(  # noqa: S603 - fixed argv, no shell; this checker itself is a CLI.
        [sys.executable, "-m", "ruff", "check", "--select", ",".join(RULES), "--output-format", "json", "."],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if process.returncode not in (0, 1):
        print("Ruff could not run", file=sys.stderr)
        print(process.stdout, file=sys.stderr)
        print(process.stderr, file=sys.stderr)
        raise RuntimeError(f"ruff exited {process.returncode}")
    try:
        hits = json.loads(process.stdout or "[]")
    except json.JSONDecodeError as exc:
        print(process.stdout, file=sys.stderr)
        print(process.stderr, file=sys.stderr)
        raise RuntimeError("Ruff output was not JSON") from exc
    # 只留 Git 跟踪的文件：本地未跟踪的探针不该影响门禁，CI 上没有它们。
    return [hit for hit in hits if relative_file(hit["filename"]) in tracked]


def main() -> int:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    hits = [hit_key(hit) for hit in run_ruff(tracked_files())]
    registered = registry_keys(registry)
    problems = registry_problems(registry)
    problems.extend(evaluate(hits, registered, registry_limit(registry)))
    problems = sorted(set(problems))
    print(f"C901/PLR0912 current={len(set(hits))} registered={len(set(registered))} baseline={BASELINE_TOTAL}")
    if problems:
        print(f"FAILED {len(problems)} problem(s); exemptions may shrink, never grow.")
        for problem in problems:
            print(problem)
        return 1
    print("PASS existing complexity baseline; no new or stale exemptions; exemptions may shrink, never grow.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
