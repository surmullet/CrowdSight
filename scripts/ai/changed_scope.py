#!/usr/bin/env python3
"""Print which verification checks are relevant for the current diff.

Keeps hooks fast: a docs-only change does not need pytest, and a backend-only
change does not need the web build.

Usage:
    python scripts/ai/changed_scope.py              # human-readable summary
    python scripts/ai/changed_scope.py --json       # machine-readable
    python scripts/ai/changed_scope.py --checks     # space-separated check names
    python scripts/ai/changed_scope.py --base main  # diff against another ref

Exit code is always 0; an empty scope simply means "nothing to check".
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# check name -> human description
CHECK_DESCRIPTIONS = {
    "ruff": "ruff check src/crowdsight/service tests",
    "mypy": "mypy src/crowdsight/service",
    "semantic": "python scripts/semantic_lint.py",
    "pytest": "pytest (backend suite)",
    "tsc": "cd web && pnpm run typecheck",
    "vitest": "cd web && pnpm test",
    "build": "cd web && pnpm run build",
    "openapi": "make openapi + pnpm codegen:api (contract regeneration)",
    "contract-fixtures": "validate contracts/v1 fixtures against the schema",
}

# Extensions the semantic linter inspects (mirrors semantic_lint_config.json).
SEMANTIC_EXTS = {".py", ".ts", ".tsx", ".md", ".json", ".csv", ".jsonl"}


def changed_files(base: str | None) -> list[str]:
    """Return paths changed vs. base (if given) plus any uncommitted changes."""
    paths: set[str] = set()

    def collect(args: list[str]) -> None:
        result = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            paths.update(line.strip() for line in result.stdout.splitlines() if line.strip())

    if base:
        # Three-dot: changes on this branch since it diverged from base.
        collect(["diff", "--name-only", f"{base}...HEAD"])
    collect(["diff", "--name-only", "HEAD"])      # unstaged
    collect(["diff", "--name-only", "--cached"])  # staged
    collect(["ls-files", "--others", "--exclude-standard"])  # untracked
    return sorted(paths)


def classify(paths: list[str]) -> tuple[set[str], dict[str, list[str]]]:
    """Map changed paths to the set of checks they require."""
    checks: set[str] = set()
    buckets: dict[str, list[str]] = {"py": [], "web": [], "contracts": [], "other": []}

    for path in paths:
        suffix = Path(path).suffix

        if path.startswith(("src/", "tests/", "scripts/")) and suffix == ".py":
            buckets["py"].append(path)
            checks.update({"ruff", "pytest"})
            # mypy only guards the service package.
            if path.startswith("src/crowdsight/service/"):
                checks.add("mypy")
            # A router or response model change implies the OpenAPI snapshot moves.
            if "/api/" in path or path.endswith("domain/models.py"):
                checks.add("openapi")

        elif path.startswith("web/"):
            buckets["web"].append(path)
            if suffix in {".ts", ".tsx"}:
                checks.update({"tsc", "vitest", "build"})
            elif suffix in {".json", ".yaml", ".lock"} or path.endswith("pnpm-lock.yaml"):
                checks.update({"tsc", "vitest", "build"})
            elif suffix in {".css", ".html"}:
                checks.add("build")

        elif path.startswith("contracts/"):
            buckets["contracts"].append(path)
            checks.add("pytest")  # snapshot + fixture tests live in the backend suite
            if path.startswith("contracts/v1/"):
                checks.add("contract-fixtures")
            if path.endswith("openapi.json"):
                checks.update({"openapi", "tsc", "build"})

        else:
            buckets["other"].append(path)

        if suffix in SEMANTIC_EXTS:
            checks.add("semantic")

    return checks, buckets


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=None, help="git ref to diff against (e.g. main)")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--checks", action="store_true", help="emit space-separated check names")
    args = parser.parse_args()

    paths = changed_files(args.base)
    checks, buckets = classify(paths)
    ordered = [c for c in CHECK_DESCRIPTIONS if c in checks]

    if args.checks:
        print(" ".join(ordered))
        return 0

    if args.json:
        print(json.dumps({
            "changed_files": paths,
            "buckets": {k: v for k, v in buckets.items() if v},
            "checks": ordered,
        }, indent=2))
        return 0

    if not paths:
        print("No changes detected. Nothing to verify.")
        return 0

    print(f"Changed files: {len(paths)}")
    for bucket, items in buckets.items():
        if items:
            print(f"  {bucket:10} {len(items)}")
            for item in items[:10]:
                print(f"             - {item}")
            if len(items) > 10:
                print(f"             ... and {len(items) - 10} more")

    print("\nRelevant checks:")
    if not ordered:
        print("  (none)")
    for check in ordered:
        print(f"  {check:18} {CHECK_DESCRIPTIONS[check]}")

    scope = "full" if {"pytest", "vitest"} & checks else "fast"
    print(f"\nSuggested: scripts/ai/verify.sh --{scope}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
