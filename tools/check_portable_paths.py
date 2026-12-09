"""Fail on hard-coded Windows drive-C paths in the standard-library core."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "huoban"
PATTERNS = (re.compile(r"\bC:\\", re.IGNORECASE), re.compile(r"\bC:/", re.IGNORECASE))


def main() -> int:
    problems: list[str] = []
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        for row, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if any(pattern.search(line) for pattern in PATTERNS):
                problems.append(f"{rel}:{row}: hard-coded C:\\ / C:/ path: {line.strip()}")
    if problems:
        print(f"FAILED {len(problems)} hard-coded Windows C path(s)")
        for problem in problems:
            print(problem)
        return 1
    print("PASS no hard-coded C:\\ / C:/ paths in huoban/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
