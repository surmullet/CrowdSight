#!/usr/bin/env bash
# CrowdSight verification entrypoint. Mirrors .github/workflows/ci.yml exactly.
# Usage: scripts/ai/verify.sh [--fast|--full|--py-min] [--no-web]
#
#   --fast    ruff + mypy + semantic lint + pytest -q -x (no coverage gate, no web)
#   --full    everything CI runs, including the >=85% coverage gate and the web build
#   --py-min  backend gates in a clean python:3.10 container (needs Docker); run
#             after any dependency change, since a newer local Python can resolve
#             versions that do not exist for 3.10
#
# Exit code is nonzero if any stage fails. Stages run in CI order.
set -uo pipefail

MODE="full"
RUN_WEB=1
for arg in "$@"; do
  case "$arg" in
    --fast) MODE="fast" ;;
    --full) MODE="full" ;;
    --no-web) RUN_WEB=0 ;;
    --py-min) exec bash "$(dirname "${BASH_SOURCE[0]}")/verify_min_python.sh" ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 64 ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

# Locate the venv bin dir cross-platform (Windows venvs use Scripts/).
if [ -x ".venv/Scripts/python.exe" ]; then
  VENV_BIN=".venv/Scripts"; PY=".venv/Scripts/python.exe"
elif [ -x ".venv/bin/python" ]; then
  VENV_BIN=".venv/bin"; PY=".venv/bin/python"
else
  VENV_BIN=""; PY="$(command -v python3 || command -v python)"
  echo "warning: no .venv found, falling back to $PY" >&2
fi
run_py() { "$PY" "$@"; }
# Invoke tools via `python -m <tool>` rather than the console-script shims.
# Shims hardcode an absolute interpreter path at install time and break if the
# venv is moved or renamed; `python -m` always resolves against $PY.
run_tool() {
  local tool="$1"; shift
  "$PY" -m "$tool" "$@"
}

FAILED=()
STARTED=$(date +%s)

stage() {
  local name="$1"; shift
  echo ""
  echo "=== $name ==="
  if "$@"; then
    echo "--- PASS: $name"
  else
    echo "--- FAIL: $name" >&2
    FAILED+=("$name")
  fi
}

# 0. Invariant: no weights, video, or .env committed (same expression as CI).
check_forbidden() {
  local forbidden
  forbidden=$(git ls-files | grep -E '\.(pt|pth|onnx|mp4|avi|mov)$|(^|/)\.env$' || true)
  if [ -n "$forbidden" ]; then
    echo "Forbidden files tracked in git:" >&2
    echo "$forbidden" >&2
    return 1
  fi
  echo "Git tree is clean of weights, video, and .env."
}

stage "Forbidden binaries" check_forbidden
stage "Ruff" run_tool ruff check src/crowdsight/service tests
stage "Mypy (strict)" run_tool mypy src/crowdsight/service
stage "Semantic lint" run_py scripts/semantic_lint.py

if [ "$MODE" = "fast" ]; then
  stage "Pytest (fast, fail-fast)" run_tool pytest -q -x
else
  stage "Pytest + coverage gate" run_tool pytest \
    --cov=src/crowdsight/service --cov-report=term-missing --cov-fail-under=85
fi

if [ "$RUN_WEB" -eq 1 ] && [ -d web ]; then
  if ! command -v pnpm >/dev/null 2>&1; then
    echo "" >&2; echo "warning: pnpm not on PATH, skipping web stages" >&2
  elif [ "$MODE" = "fast" ]; then
    stage "Frontend typecheck" bash -c "cd web && pnpm run typecheck"
  else
    stage "Frontend install (frozen lockfile)" bash -c "cd web && pnpm install --frozen-lockfile"
    stage "Frontend check (tsc + vitest)" bash -c "cd web && pnpm run check"
    stage "Frontend build" bash -c "cd web && pnpm run build"
  fi
fi

echo ""
echo "================================================"
printf 'verify.sh --%s finished in %ss\n' "$MODE" "$(( $(date +%s) - STARTED ))"
if [ ${#FAILED[@]} -eq 0 ]; then
  echo "RESULT: PASS - all stages green"
  exit 0
fi
echo "RESULT: FAIL - ${#FAILED[@]} stage(s) failed:" >&2
for f in "${FAILED[@]}"; do echo "  - $f" >&2; done
exit 1
