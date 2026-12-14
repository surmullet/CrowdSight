#!/usr/bin/env python3
"""Stop hook: run the fast check before the agent finishes.

Runs ruff + mypy + semantic lint + `pytest -q -x`, and `tsc --noEmit` when web/
files changed. Exit 2 sends the agent back to fix what broke.

Respects `stop_hook_active` so a failing check cannot loop forever.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))


def python_exe() -> str:
    for candidate in (
        PROJECT_DIR / ".venv" / "Scripts" / "python.exe",
        PROJECT_DIR / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def venv_tool(name: str) -> list[str]:
    """Invoke a tool as `python -m <tool>` using the project venv interpreter.

    Console-script shims (.venv/Scripts/*.exe) embed an absolute interpreter
    path at install time and break if the venv is moved or renamed, so resolve
    through the interpreter instead.
    """
    return [python_exe(), "-m", name]


def run(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd or PROJECT_DIR),
            capture_output=True,
            text=True,
            check=False,
            timeout=900,
        )
    except subprocess.TimeoutExpired:
        return 1, f"TIMEOUT: {' '.join(cmd)}"
    except (OSError, FileNotFoundError) as exc:
        return 0, f"SKIPPED ({exc}): {' '.join(cmd)}"
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def changed_files() -> list[str]:
    paths: set[str] = set()
    for args in (
        ["diff", "--name-only", "HEAD"],
        ["diff", "--name-only", "--cached"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        code, out = run(["git", *args])
        if code == 0:
            paths.update(line.strip() for line in out.splitlines() if line.strip())
    return sorted(paths)


def tail(text: str, lines: int = 30) -> str:
    kept = [ln for ln in text.strip().splitlines() if ln.strip()]
    return "\n".join(kept[-lines:])


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        payload = {}

    # Critical: prevent an infinite stop -> fail -> stop loop.
    if payload.get("stop_hook_active"):
        return 0

    changed = changed_files()
    if not changed:
        return 0

    py_changed = any(p.endswith(".py") for p in changed)
    web_changed = any(p.startswith("web/") and p.endswith((".ts", ".tsx")) for p in changed)

    failures: list[str] = []

    if py_changed:
        code, out = run(venv_tool("ruff") + ["check", "src/crowdsight/service", "tests"])
        if code != 0:
            failures.append(f"ruff:\n{tail(out)}")

        code, out = run(venv_tool("mypy") + ["src/crowdsight/service"])
        if code != 0:
            failures.append(f"mypy (strict):\n{tail(out)}")

    code, out = run([python_exe(), "scripts/semantic_lint.py"])
    if code != 0:
        failures.append(f"semantic lint:\n{tail(out)}")

    if py_changed:
        code, out = run(venv_tool("pytest") + ["-q", "-x"])
        if code != 0:
            failures.append(f"pytest:\n{tail(out, 40)}")

    if web_changed:
        web_dir = PROJECT_DIR / "web"
        npx = "pnpm.cmd" if os.name == "nt" else "pnpm"
        code, out = run([npx, "run", "typecheck"], cwd=web_dir)
        if code != 0:
            failures.append(f"tsc --noEmit:\n{tail(out)}")

    if failures:
        sys.stderr.write(
            "Fast check FAILED - do not stop yet. Fix these, then re-verify "
            "with `bash scripts/ai/verify.sh --fast`:\n\n"
            + "\n\n".join(failures)
            + "\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
