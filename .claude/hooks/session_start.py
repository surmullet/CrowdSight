#!/usr/bin/env python3
"""SessionStart hook: print branch, working-tree status, and where to look first."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))


def git(*args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(PROJECT_DIR),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def main() -> int:
    branch = git("rev-parse", "--abbrev-ref", "HEAD") or "(unknown)"
    status = git("status", "-sb")
    last = git("log", "-1", "--oneline")

    lines = [
        "=== CrowdSight ===",
        f"Branch: {branch}",
    ]
    if last:
        lines.append(f"Last commit: {last}")

    if status:
        status_lines = status.splitlines()
        lines.append("")
        lines.append("git status -sb:")
        lines.extend(f"  {ln}" for ln in status_lines[:25])
        if len(status_lines) > 25:
            lines.append(f"  ... and {len(status_lines) - 25} more")

    lines += [
        "",
        "Read first:  AGENTS.md (conventions, commands, domain rules)",
        "Baseline:    docs/ai/BASELINE.md (what passes and fails today)",
        "Findings:    docs/ai/FINDINGS.md",
        "Verify:      bash scripts/ai/verify.sh --fast | --full",
        "Scope:       python scripts/ai/changed_scope.py",
        "",
        "Reminders: UNKNOWN/STALE never become a zero count. Heat maps are",
        "IMAGE_SPACE. confidence is a raw score. UI copy is EN + VI.",
        "Never: real DB/Supabase, model weights, video, or hand-edited generated files.",
    ]

    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
