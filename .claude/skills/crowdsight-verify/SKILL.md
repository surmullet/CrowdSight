---
name: crowdsight-verify
description: Verify CrowdSight before claiming any task is done, fixed, or passing. Use when finishing a change, when asked whether tests pass, or when deciding between the fast and full check matrix. Explains how to read coverage output and which script to call.
---

# Verifying CrowdSight

**Never claim "done", "fixed", or "passing" without pasting real command output.**

## One entrypoint

```bash
bash scripts/ai/verify.sh --fast    # while iterating
bash scripts/ai/verify.sh --full    # before claiming done  (what CI runs)
```

Windows: `pwsh scripts/ai/verify.ps1 -Fast` / `-Full`. `make check` wraps the same script. CI calls it too, so local and CI cannot drift.

Add `--no-web` to skip frontend stages when you only touched Python.

**After any change to `pyproject.toml` dependencies, also run `bash scripts/ai/verify.sh --py-min`.** It installs from scratch in a clean `python:3.10` container (needs Docker). A newer local Python can resolve versions that don't exist for 3.10: `httpx2>=2.18` passed locally on 3.15 and broke CI, because httpx2 2.15+ needs Python 3.11.

## What each mode runs

| Stage | `--fast` | `--full` |
|---|---|---|
| Forbidden binaries (`.pt/.pth/.onnx/.mp4/.avi/.mov/.env`) | yes | yes |
| `ruff check src/crowdsight/service tests` | yes | yes |
| `mypy src/crowdsight/service` (strict, must be 0 errors) | yes | yes |
| `python scripts/semantic_lint.py` | yes | yes |
| `pytest -q -x` (fail fast, no gate) | yes | — |
| `pytest --cov=src/crowdsight/service --cov-fail-under=85` | — | yes |
| `pnpm run typecheck` | yes | — |
| `pnpm install --frozen-lockfile` + `pnpm run check` + `pnpm run build` | — | yes |

## Scoping to the diff

```bash
python scripts/ai/changed_scope.py           # which checks this diff needs
python scripts/ai/changed_scope.py --checks  # just the names, for scripting
```

Docs-only changes still need `semantic`. Anything under `src/crowdsight/service/api/` also needs `openapi` regeneration.

## Reading the coverage output

The gate is **total >= 85%**; the baseline was 80.29%. The `Missing` column lists uncovered line ranges — use it to target tests.

```
src\crowdsight\service\storage\proxy.py      39     39     0%   2-84
                                           ^      ^      ^     ^
                                           stmts  miss  cover  uncovered lines
```

- A failure reading `FAIL Required test coverage of 85% not reached` means the gate, not a broken test. Check the `passed` count on the last line too.
- Per-module HTML detail: `make test` writes `htmlcov/index.html`.
- Raise coverage by **risk**, not by easy lines — see the `backend-testing` skill.

## Expected baseline warnings (not failures)

- `asyncio_default_fixture_loop_scope` unset (pytest-asyncio).
- Vite chunk >500 kB in the build.
- jsdom `localStorage is not available` in Vitest.

Anything else new is yours to fix. Details and the recorded baseline: `docs/ai/BASELINE.md`.

## Before you report done

1. `verify.sh --full` is green.
2. You added tests; for a bug fix, the test failed before the fix.
3. API change -> `make openapi`, snapshot test updated, `pnpm codegen:api`, `client.ts` updated.
4. UI copy -> EN **and** VI present.
5. Nothing forbidden is staged (`git status --short`).
