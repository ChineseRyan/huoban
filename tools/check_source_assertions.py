"""Ratchet: source-text assertions in tests may shrink, never grow.

A source-text assertion reads interface source and asserts a literal shape
(`in src`, `not in src`, or `read_text()`). Behavior tests and unobservable-
property tests are never restricted. Only the four registered unobservable-
property cases may remain; unregistered, stale, or over-limit entries fail.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / ".github" / "source-assertion-exemptions.json"
SOURCE_PATTERN = re.compile(r"\bin src\b|\bnot in src\b|read_text\(\)")


def scan(tests_dir: Path) -> list[dict]:
    found = []
    for path in sorted(tests_dir.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("case_"):
                continue
            segment = ast.get_source_segment(source, node) or ""
            if SOURCE_PATTERN.search(segment):
                found.append({"file": path.name, "function": node.name})
    return found


def load_registry(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("registry must be a JSON object")
    exemptions = data.get("exemptions")
    if not isinstance(exemptions, list):
        raise ValueError("registry.exemptions must be a list")
    for entry in exemptions:
        if not isinstance(entry, dict) or not entry.get("file") or not entry.get("function"):
            raise ValueError("each exemption needs file and function")
    return data


def check(tests_dir: Path, registry_path: Path) -> list[str]:
    registry = load_registry(registry_path)
    found = scan(tests_dir)
    registered = [(entry["file"], entry["function"]) for entry in registry["exemptions"]]
    present = [(entry["file"], entry["function"]) for entry in found]
    errors = []

    if len(present) != len(set(present)):
        errors.append(f"DUPLICATE_SCAN: {present}")
    if len(registered) != len(set(registered)):
        errors.append(f"DUPLICATE_EXEMPTIONS: {registered}")

    for entry in present:
        if entry not in registered:
            errors.append(f"UNREGISTERED: {entry}")
    for entry in registered:
        if entry not in present:
            errors.append(f"STALE_EXEMPTION: {entry}")
    if len(found) > registry["baseline_total"]:
        errors.append(f"BASELINE_TOTAL_GREW: {len(found)} > {registry['baseline_total']}")
    if len(registered) > registry["max_exemptions"]:
        errors.append(f"MAX_EXEMPTIONS_GREW: {len(registered)} > {registry['max_exemptions']}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tests-dir", type=Path, default=ROOT / "tests")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    args = parser.parse_args(argv)
    try:
        errors = check(args.tests_dir, args.registry)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"check_source_assertions: {exc}", file=sys.stderr)
        return 1
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("check_source_assertions: PASS (source-text assertions may shrink, never grow)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
