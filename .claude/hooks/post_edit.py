#!/usr/bin/env python3
"""PostToolUse hook: auto-lint the file that was just edited.

- .py                      -> `ruff check --fix <file>` (targeted, no full-file reformat)
- .py/.ts/.tsx/.md/.json    -> `scripts/semantic_lint.py`, violations fed back (exit 2)

Exit 2 returns the message to the agent so it can fix the violation.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SEMANTIC_EXTS = {".py", ".ts", ".tsx", ".md", ".json"}
PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))

# The semantic linter ignores these, so don't bother running it for them.
SEMANTIC_IGNORED = ("tests/", "node_modules/", "dist/", ".venv/")


def venv_tool(name: str) -> list[str]:
    """Invoke a tool as `python -m <tool>` using the project venv interpreter.

    Console-script shims (.venv/Scripts/*.exe) embed an absolute interpreter
    path at install time and break if the venv is moved or renamed, so resolve
    through the interpreter instead.
    """
    return [python_exe(), "-m", name]


def python_exe() -> str:
    for candidate in (
        PROJECT_DIR / ".venv" / "Scripts" / "python.exe",
        PROJECT_DIR / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def edited_paths(payload: dict) -> list[str]:
    tool_input = payload.get("tool_input") or {}
    paths = []
    for key in ("file_path", "path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            paths.append(value)
    items = tool_input.get("edits")
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                value = item.get("file_path") or item.get("path")
                if isinstance(value, str) and value:
                    paths.append(value)
    return paths


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, check=False, timeout=180
    )


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0

    paths = [p for p in edited_paths(payload) if Path(p).suffix in SEMANTIC_EXTS]
    if not paths:
        return 0

    messages: list[str] = []
    run_semantic = False

    for path in paths:
        abs_path = Path(path)
        if not abs_path.is_absolute():
            abs_path = PROJECT_DIR / path
        if not abs_path.is_file():
            continue

        # 1. ruff --fix on Python files (targeted at this file only).
        if abs_path.suffix == ".py":
            result = run(venv_tool("ruff") + ["check", "--fix", str(abs_path)], PROJECT_DIR)
            if result.returncode != 0:
                detail = (result.stdout or result.stderr).strip()
                if detail:
                    messages.append(f"ruff found unfixable issues in {path}:\n{detail}")

        # 2. Queue the semantic linter unless this path is outside its scope.
        try:
            rel = abs_path.relative_to(PROJECT_DIR).as_posix()
        except ValueError:
            rel = abs_path.as_posix()
        if not any(rel.startswith(prefix) or f"/{prefix}" in rel for prefix in SEMANTIC_IGNORED):
            if not rel.endswith((".test.ts", ".test.tsx")):
                run_semantic = True

    # 3. Semantic linter runs repo-wide (it has no single-file mode).
    if run_semantic:
        result = run([python_exe(), "scripts/semantic_lint.py"], PROJECT_DIR)
        if result.returncode != 0:
            messages.append(
                "Semantic lint FAILED - domain language violation:\n"
                + (result.stdout or result.stderr).strip()
                + "\n\nFix the wording. See the 'domain-language' skill for allowed terms."
            )

    if messages:
        sys.stderr.write("\n\n".join(messages) + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
