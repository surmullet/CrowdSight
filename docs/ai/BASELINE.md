# CrowdSight baseline (reproduced)

Audit re-verification of the §1 handoff table, run from a clean venv on this machine.

- **Commit:** `b9ab467` (branch `chore/revive-and-ai-workspace`, tree clean)
- **Platform:** Windows 11 Pro 26300, `bash` shell (audit baseline was Linux)
- **Python:** 3.15.2 (CI pins 3.10 — see "Environment deltas")
- **Node:** v26.14.0, **pnpm:** 9.15.4 via corepack (CI uses pnpm 12)
- **Date:** 2026-12-14

## How this was reproduced

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e .          # -> numpy + PyYAML ONLY
.venv/Scripts/python.exe -m pip install pytest pytest-cov pytest-asyncio hypothesis anyio \
    fastapi uvicorn pydantic pydantic-settings sqlalchemy opencv-python-headless numpy \
    shapely jsonschema structlog ruff mypy httpx httpx2   # CI's hand-written list, verbatim
```

Then, in CI order: ruff -> mypy -> `scripts/semantic_lint.py` -> pytest+coverage -> web.

## Results: CI stage by stage

| # | Stage | Command | Result |
|---|---|---|---|
| 0 | Forbidden binaries | `git ls-files \| grep -E '\.(pt\|pth\|onnx\|mp4\|avi\|mov)$\|(^\|/)\.env$'` | **PASS** (no matches) |
| 1 | Ruff | `ruff check src/crowdsight/service tests` | **PASS** — "All checks passed!" |
| 2 | Mypy strict | `mypy src/crowdsight/service` | **FAIL** — 6 errors in 4 files |
| 3 | Semantic lint | `python scripts/semantic_lint.py` | **PASS** — 142 files scanned |
| 4 | Pytest + coverage | `pytest --cov=... --cov-fail-under=85` | **FAIL** — 5 collection errors (`No module named 'jwt'`) |
| 4b | Pytest, after installing PyJWT | same | **FAIL on gate only** — 93 passed, coverage **80.29% < 85%** |
| 5 | pnpm install | `pnpm install --frozen-lockfile` | **PASS** (lockfile v9 matches pnpm 9) |
| 6 | Frontend check | `pnpm run check` | **PASS** — tsc clean, 14 files / 38 tests |
| 7 | Frontend build | `pnpm run build` | **PASS** — built in 8.54s, 688 kB chunk warning |

## §1 table: confirmed vs. corrected

| # | Claim | Verdict |
|---|---|---|
| 1 | Service runtime deps undeclared; `pyproject.toml` has only numpy + PyYAML | **Confirmed.** `pip install -e .` installs exactly those two. |
| 2 | PyJWT missing from CI's list -> API tests fail to collect | **Confirmed.** 5 collection errors, all `ModuleNotFoundError: No module named 'jwt'` from `service/auth/security.py:12`, via `api/__init__.py` -> `app.py` -> `deps.py` -> `auth/security.py`. Affected: `test_analytics_api_endpoints`, `test_api_endpoints`, `test_api_openapi_snapshot`, `test_api_sessions_and_frames`, `test_auth_rbac`. |
| 3 | `mypy --strict` fails: missing `types-PyYAML`, `types-jsonschema` | **Confirmed, with a correction.** 6 errors: 2x missing `yaml` stubs (`model_boundary.py:10`, `routers/model.py:8`), 1x missing `jsonschema.validators` stubs (`validator.py:14`), 1x `jwt` not found + 2x consequential `no-any-return` in `security.py:67,72`. After installing `PyJWT`+`types-PyYAML`+`types-jsonschema`: **0 errors**, not the "then 1" in the audit. The 2 `no-any-return` errors were artifacts of the missing `jwt` module, not separate bugs. |
| 4 | 93 tests pass, coverage 80%, gate is 85% | **Confirmed exactly.** 93 passed, **80.29%**. Weak modules reproduce (see below). |
| 5 | `datetime.utcnow()` deprecated; TestClient wants `httpx2` | **Confirmed, narrowed.** Exactly one site: `routers/sessions.py:448` (`details={"purged_at": datetime.utcnow().isoformat()}`). `httpx2` was already in CI's list, so no Starlette warning surfaced here. |
| 6 | pnpm drift: CI 12, Dockerfile 9.15.4, lockfile v9; `\|\| pnpm install` hides drift | **Confirmed.** `ci.yml` `version: 12`; `Dockerfile:10` `pnpm@9.15.4`; `pnpm-lock.yaml` `lockfileVersion: '9.0'`. Fallback present in `ci.yml` and `Dockerfile:14`. No `packageManager` field in `web/package.json`. |
| 7 | Makefile hard-codes `.venv/Scripts/*.exe` | **Confirmed.** 4 vars (`PYTHON`, `PYTEST`, `RUFF`, `MYPY`) are Windows-only; breaks on Linux/macOS/CI. |
| 8 | Very large files | **Confirmed.** `App.tsx` 1618, `ExecutiveReportModal` 737, `NewSessionWizard` 734, `routers/analytics.py` 724, `ZoneEditor` 719, `ReviewWorkspace` 615. (`web/src/contracts/api.ts` is 2325 but generated — exclude from refactor.) |
| ✓ | ruff, semantic lint, tsc, Vitest already green | **Confirmed.** |

## Coverage by module (baseline 80.29%, gate 85%)

Lowest-covered first; these drive the Phase 4 plan.

| Module | Stmts | Miss | Cover |
|---|---:|---:|---:|
| `storage/proxy.py` | 39 | 39 | **0%** |
| `api/routers/media.py` | 101 | 74 | **27%** |
| `api/routers/frames.py` | 57 | 26 | **54%** |
| `api/routers/sessions.py` | 237 | 97 | **59%** |
| `jobs/runner.py` | 117 | 42 | **64%** |
| `storage/database.py` | 74 | 25 | **66%** |
| `storage/retention.py` | 51 | 17 | **67%** |
| `api/routers/artifacts.py` | 25 | 7 | 72% |
| `api/routers/auth.py` | 76 | 21 | 72% |
| `storage/media_registry.py` | 104 | 28 | 73% |
| `api/app.py` | 54 | 13 | 76% |
| `analytics/heatmaps.py` | 90 | 21 | 77% |
| `api/routers/zone_sets.py` | 105 | 23 | 78% |
| `pipeline/model_boundary.py` | 140 | 22 | 84% |
| `api/deps.py` | 85 | 14 | 84% |
| `pipeline/runner.py` | 161 | 22 | 86% |
| `pipeline/decoder.py` | 79 | 10 | 87% |
| **TOTAL** | **2857** | **563** | **80.29%** |

Already at 100%: `storage/models.py`, `analytics/{exports,peaks,summary}.py`, `routers/health.py`.

> Audit said `media.py` 33%; measured **27%**. Minor drift (likely platform/version), direction unchanged.

## Warnings observed

1. `routers/sessions.py:448` — `DeprecationWarning: datetime.datetime.utcnow() is deprecated`. (Item 5)
2. `pytest_asyncio/plugin.py:306` — `PytestDeprecationWarning: "asyncio_default_fixture_loop_scope" is unset`. Not in the audit; fixable via `pyproject.toml`.
3. `ResourceWarning: unclosed database` in `test_media_registry.py` — sqlite connections not closed in fixtures.
4. Vite build: chunk >500 kB (688.09 kB). Pre-existing, not a gate failure.
5. Node: `ExperimentalWarning: localStorage is not available` in Vitest. Harmless.

## Environment deltas vs. CI

These make local runs *stricter* than CI, not weaker; worth noting when comparing numbers:

- **Python 3.15.2 locally vs. 3.10 in CI.** Dependency resolution picked much newer majors (mypy 2.4.1, pytest 9.2.0, starlette 1.10.0, fastapi 0.168.0, opencv 5.1.0). The mypy error *count* is therefore not guaranteed to match CI's older mypy.
- **No `ffmpeg` / `libgl1`** installed locally (CI apt-installs them). No test required them, since `opencv-python-headless` is used and no real video decoding runs.
- pnpm 9.15.4 locally (lockfile-correct) vs. pnpm 12 in CI.

Pinning the dev toolchain in `pyproject.toml` (Phase 3) will remove most of this drift.

## Baseline summary

| Gate | Baseline |
|---|---|
| Forbidden binaries | PASS |
| Ruff | PASS |
| Mypy strict | **FAIL** (6 errors) |
| Semantic lint | PASS |
| Backend tests | **FAIL to collect** (PyJWT); 93 pass once installed |
| Coverage >=85% | **FAIL** (80.29%) |
| tsc + Vitest | PASS (38 tests) |
| Web build | PASS |

**4 of 8 CI gates fail from a faithful clean-checkout install.** Root cause of two of them is a single missing declared dependency set.
