#!/usr/bin/env bash
# Run the backend gates on the project's MINIMUM supported Python, in a clean
# container, exactly as CI resolves dependencies.
#
# Why: the dev venv may run a much newer Python, where pip happily resolves
# package versions that do not exist for 3.10. That is how `httpx2>=2.18`
# passed locally and then broke CI (2.15+ requires Python >= 3.11).
#
# Usage: scripts/ai/verify_min_python.sh [python-version]   (default: 3.10)
# Requires Docker. Tests the committed tree (git archive HEAD) plus the
# working-tree pyproject.toml, so uncommitted dependency edits are covered.
set -euo pipefail

PY_VERSION="${1:-3.10}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "error: Docker is required and the engine must be running" >&2
  exit 2
fi

echo "=== Backend gates on python:${PY_VERSION}-slim (clean install from pyproject.toml) ==="

# Archive the committed tree, then append the working-tree pyproject.toml so
# uncommitted dependency edits are covered (later tar entries win on extract).
# Streamed via stdin rather than a volume mount: Git Bash on Windows rewrites
# host paths, which breaks `-v` mounts.
TMP_TAR="$(mktemp -t crowdsight-src.XXXXXX)"
trap 'rm -f "$TMP_TAR"' EXIT
git archive --format=tar -o "$TMP_TAR" HEAD
tar -rf "$TMP_TAR" pyproject.toml

docker run --rm -i "python:${PY_VERSION}-slim" bash -c '
  set -euo pipefail
  mkdir /w && cd /w && tar -x
  python --version
  export PIP_ROOT_USER_ACTION=ignore
  pip install -q --upgrade pip >/dev/null
  echo "--- pip install -e .[service,dev]"
  pip install -q -e ".[service,dev]"
  echo "--- ruff";          ruff check src/crowdsight/service tests
  echo "--- mypy (strict)"; mypy src/crowdsight/service
  echo "--- semantic lint"; python scripts/semantic_lint.py | grep "Result:"
  echo "--- pytest + coverage gate"
  pytest -q -p no:warnings --cov=src/crowdsight/service --cov-fail-under=85 | tail -3
' < "$TMP_TAR"
echo "RESULT: PASS - backend gates green on Python ${PY_VERSION}"
