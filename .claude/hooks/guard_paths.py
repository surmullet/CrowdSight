#!/usr/bin/env python3
"""PreToolUse hook: block writes to protected paths.

Reads the tool-call JSON on stdin. Exits 2 with a reason on stderr to block
the edit; exits 0 to allow. Matches Edit | Write | MultiEdit.

Blocked:
  .env*                      secrets
  *.pt *.pth *.onnx          model weights
  *.mp4 *.avi *.mov          video
  contracts/app-v1/openapi.json   generated - run `make openapi`
  web/pnpm-lock.yaml         generated - run pnpm
  supabase_seeds/**          real-data seeds
  requirements/*.lock.txt    generated lockfiles
  web/src/contracts/api.ts   generated - run `pnpm codegen:api`
"""
from __future__ import annotations

import fnmatch
import json
import os
import sys
from pathlib import PurePosixPath

# (glob pattern, reason) - matched against the repo-relative POSIX path.
BLOCKED_PATTERNS: list[tuple[str, str]] = [
    (".env", "Secrets must never be written or committed."),
    (".env.*", "Secrets must never be written or committed."),
    ("*/.env", "Secrets must never be written or committed."),
    ("*/.env.*", "Secrets must never be written or committed."),
    ("*.pt", "Model weights must stay out of Git (CI fails on .pt files)."),
    ("*.pth", "Model weights must stay out of Git (CI fails on .pth files)."),
    ("*.onnx", "Model weights must stay out of Git (CI fails on .onnx files)."),
    ("*.mp4", "Video must stay out of Git (CI fails on .mp4 files)."),
    ("*.avi", "Video must stay out of Git (CI fails on .avi files)."),
    ("*.mov", "Video must stay out of Git (CI fails on .mov files)."),
    (
        "contracts/app-v1/openapi.json",
        "openapi.json is generated. Edit the FastAPI route, then run `make openapi`.",
    ),
    (
        "web/pnpm-lock.yaml",
        "Never hand-edit the lockfile. Change package.json and run pnpm.",
    ),
    (
        "web/src/contracts/api.ts",
        "api.ts is generated. Run `cd web && pnpm codegen:api` instead.",
    ),
    ("supabase_seeds/*", "supabase_seeds/** holds real-data seeds and is off limits."),
    ("supabase_seeds/**/*", "supabase_seeds/** holds real-data seeds and is off limits."),
    ("requirements/*.lock.txt", "Lockfiles are generated, not hand-edited."),
]

# .env.example is a committed template, not a secret.
ALLOWED_EXACT = {".env.example", "web/.env.example"}


def extract_paths(payload: dict) -> list[str]:
    """Pull every file path out of an Edit/Write/MultiEdit tool call."""
    tool_input = payload.get("tool_input") or {}
    paths: list[str] = []

    for key in ("file_path", "path", "notebook_path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            paths.append(value)

    # MultiEdit variants carry a list of per-file edits.
    for key in ("edits", "files"):
        items = tool_input.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    for sub in ("file_path", "path"):
                        value = item.get(sub)
                        if isinstance(value, str) and value:
                            paths.append(value)
    return paths


def to_repo_relative(path: str) -> str:
    """Normalise an absolute or relative path to a repo-relative POSIX path."""
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())
    try:
        abs_path = os.path.abspath(path)
        rel = os.path.relpath(abs_path, os.path.abspath(project_dir))
    except (ValueError, OSError):
        # Different drive on Windows, or an unusable path: fall back to the raw value.
        rel = path
    return PurePosixPath(rel.replace(os.sep, "/")).as_posix()


def check(path: str) -> str | None:
    rel = to_repo_relative(path)
    if rel in ALLOWED_EXACT or PurePosixPath(rel).name == ".env.example":
        return None
    name = PurePosixPath(rel).name
    for pattern, reason in BLOCKED_PATTERNS:
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(name, pattern):
            return reason
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # Never block on a malformed payload.

    for path in extract_paths(payload):
        reason = check(path)
        if reason:
            sys.stderr.write(
                f"BLOCKED: write to '{path}' is not allowed.\n"
                f"Reason: {reason}\n"
                "See the 'Never do' section of AGENTS.md.\n"
            )
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
