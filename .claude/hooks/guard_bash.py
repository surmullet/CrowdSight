#!/usr/bin/env python3
"""PreToolUse hook: block dangerous Bash commands.

Reads the tool-call JSON on stdin. Exit 2 blocks with a reason on stderr.

Blocked:
  git push --force / -f          history rewrite on a shared branch
  rm -rf outside a temp dir      destructive
  load_supabase.* / test_db.*    real-database loaders
  anything containing supabase.co  real project endpoint
  git add of weights/video/.env  forbidden binaries (CI fails)
  git commit --no-verify         bypasses hooks
"""
from __future__ import annotations

import json
import re
import sys

# Temp-dir prefixes where `rm -rf` is acceptable.
TEMP_SAFE = (
    "/tmp/",
    "/var/tmp/",
    "/c/users/concu/appdata/local/temp/",
    "c:/users/concu/appdata/local/temp/",
    "$tmpdir/",
    "${tmpdir}/",
    "%temp%",
    "$env:temp",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "htmlcov",
    "node_modules",
    "dist",
    "__pycache__",
    ".coverage",
)

FORBIDDEN_ADD_EXT = (".pt", ".pth", ".onnx", ".mp4", ".avi", ".mov")


def check_force_push(cmd: str) -> str | None:
    if not re.search(r"\bgit\b[^;|&]*\bpush\b", cmd):
        return None
    if re.search(r"--force(?!-with-lease)|(?<![\w-])-f(?![\w-])", cmd):
        return (
            "Force-pushing rewrites shared history. Push normally, or ask the "
            "maintainer if the branch truly needs a rewrite."
        )
    return None


def check_rm_rf(cmd: str) -> str | None:
    # Match rm with combined or separate recursive+force flags.
    for match in re.finditer(r"\brm\s+(-[a-zA-Z]+\s+|--\w+(?:=\S+)?\s+)*", cmd):
        flags = match.group(0).lower()
        recursive = "r" in flags.replace("--recursive", "r") or "--recursive" in flags
        forced = "f" in flags.replace("--force", "f") or "--force" in flags
        if not (recursive and forced):
            continue
        targets = cmd[match.end():].strip()
        if not targets:
            continue
        first = targets.split()[0].strip("\"'").lower()
        if any(seg in first for seg in TEMP_SAFE):
            continue
        return (
            f"`rm -rf {first}` targets a path outside a temp/cache directory. "
            "Delete specific files, or use a temp dir."
        )
    return None


def check_supabase(cmd: str) -> str | None:
    low = cmd.lower()
    if "supabase.co" in low:
        return "Commands must never reach a real Supabase project endpoint."
    if re.search(r"load_supabase(\.(py|bat|sh))?\b", low):
        return "load_supabase.* loads a real database and must not be run."
    if re.search(r"\btest_db(_connection)?(\.(py|bat|sh))?\b", low):
        return "test_db.* connects to a real database and must not be run."
    if "supabase_seeds" in low and not re.search(r"\b(ls|cat|head|grep|find|wc)\b", low):
        return "supabase_seeds/** holds real-data seeds; do not execute them."
    return None


def check_git_add(cmd: str) -> str | None:
    if not re.search(r"\bgit\b[^;|&]*\badd\b", cmd):
        return None
    for ext in FORBIDDEN_ADD_EXT:
        if re.search(rf"\S*{re.escape(ext)}(\s|$|['\"])", cmd, re.IGNORECASE):
            return (
                f"Staging a '{ext}' file is forbidden: weights and video must stay "
                "out of Git. CI fails on these."
            )
    if re.search(r"(^|[\s'\"/])\.env(\s|$|['\"])", cmd):
        return "Staging .env is forbidden: secrets must never be committed."
    return None


def check_no_verify(cmd: str) -> str | None:
    if re.search(r"\bgit\b[^;|&]*\b(commit|push)\b[^;|&]*--no-verify", cmd):
        return "Do not bypass hooks with --no-verify. Fix the underlying failure."
    return None


CHECKS = (check_force_push, check_rm_rf, check_supabase, check_git_add, check_no_verify)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0

    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not command.strip():
        return 0

    for check in CHECKS:
        reason = check(command)
        if reason:
            sys.stderr.write(
                f"BLOCKED: {command}\nReason: {reason}\n"
                "See the 'Never do' section of AGENTS.md.\n"
            )
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
