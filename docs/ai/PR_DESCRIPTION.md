# Revive CrowdSight: green CI, security fixes, test coverage, AI workspace

Brings the build back to green, closes a critical unauthenticated-deletion hole, fixes 16 real bugs with tests written first, adds README screenshots, and sets the repo up so AI agents can work in it safely.

Verified from a **clean venv and clean `node_modules`**: `bash scripts/ai/verify.sh --full` → **all 8 stages green**.

## Baseline vs. final

| Gate | Baseline (`b9ab467`) | Final |
|---|---|---|
| Forbidden binaries | PASS | PASS |
| Ruff | PASS | PASS |
| **Mypy strict** | **FAIL**: 6 errors | **PASS**: 0 errors |
| Semantic lint | PASS | PASS |
| **Backend tests** | **FAIL to collect**: `No module named 'jwt'` | **PASS**: 346 tests |
| **Coverage ≥85%** | **FAIL**: 80.29% | **PASS**: **88.2%** |
| tsc + Vitest | PASS: 14 files / 38 tests | PASS: 15 files / **66 tests** |
| Web build | PASS | PASS |

**4 of 8 gates failed on a fresh clone. All 8 now pass.**

| Module | Before | After |
|---|---:|---:|
| `storage/proxy.py` | **0%** | **100%** |
| `api/routers/media.py` | 27% | 93% |
| `api/routers/frames.py` | 54% | **100%** |
| `jobs/runner.py` | 64% | 91% |
| `storage/retention.py` | 67% | 92% |
| `api/routers/auth.py` | 72% | 95% |

## Security: one critical and two high findings closed

| Finding | Before | After |
|---|---|---|
| **F-01** (Critical) | 29 of 34 routes needed no token. An anonymous `DELETE /api/v1/sessions/{id}` returned 200 and destroyed a session with full cascade (reproduced). | Auth attached at each `include_router` mount point, so new routes are **guarded by default**. Writes also need ADMIN/OPERATOR. |
| **F-02** (High) | Committed fallback JWT secret `...-2026-prod`: anyone with repo access could mint admin tokens. | No default. Startup fails in production/staging without `CROWDSIGHT_JWT_SECRET`; keys under 32 bytes are rejected. |
| **F-03** (High) | `allow_origins=["*"]` with credentials. | Explicit origins, configurable via `CROWDSIGHT_CORS_ORIGINS`. |
| **F-08** (Medium) | Uploads had no size limit. | 413 when over the cap, checked early and while streaming; `CROWDSIGHT_MAX_UPLOAD_BYTES`. |
| **F-09** (Low) | Upload errors echoed exception text with server paths. | Logged on the server; clients get a generic message. |
| **F-07** (Medium) | Every empty database, production included, got `admin/admin123` and two other demo accounts. | Demo accounts in development only; production creates one admin from `CROWDSIGHT_ADMIN_PASSWORD`, or none. |
| **F-14** (Low) | The stored hash chose the pbkdf2 digest and iteration count, so md5 or 1 iteration was accepted. | sha256 pinned, minimum 100,000 iterations. |

`tests/unit/test_route_authorization.py` (77 tests) enumerates the **live** route table and fails on any unguarded route, so F-01 cannot silently regress. **66 of them failed before the fix.**

The order mattered: the frontend made 20 raw `fetch()` calls with no `Authorization` header, so enforcing server-side first would have broken the UI. Tokens were plumbed through the client first (`8eca18e`) as a no-op, then enforcement landed (`015458b`), so every commit stays green.

The regenerated OpenAPI diff is **purely additive**: an `Authorization` parameter on 32 routes, with zero path, schema, or `operationId` changes (checked explicitly).

## Bugs fixed, each with a test written first

| Bug | Impact |
|---|---|
| **STALE rendered as zero** (`App.tsx`) | `STALE` was missing from the status allow-list, so a stale zone, which the API sends with `visible_count=null`, showed as an observed **0**. Now fails closed. |
| **Report gaps became zeros** (`reportUtils.ts`) | `count ?? 0` turned a documented null gap into `0`, summed it into totals, and exported it to XLSX. Now `number \| null`, excluded from totals, empty cells on export. |
| **Trend chart plotted gaps at y=0** (`ExecutiveReportModal.tsx`) | This looked exactly like a genuinely empty zone. Gaps now break the line. |
| **Infinite render loop** (`ReviewWorkspace.tsx`) | `initialNotes = []` created a new array identity on every render, so `useEffect([initialNotes])` re-rendered without end. It blocked the event loop so hard that Vitest could not honour `--testTimeout`. |
| **Crash-recovery audit** (`jobs/runner.py`) | `previous_status` was read *after* the overwrite, so every recovery logged `FAILED`. |
| **Model status provenance** (F-15) | The profile SHA-256 slot showed the checkpoint hash; the page claimed "CUDA ACTIVE · RTX 4050" with nothing detecting a GPU, and hardcoded a 0.25 threshold while the server reports 0.18. Now uses real, distinct hashes and server values. |
| **Deployment config ignored** (F-16) | Compose set `CROWDSIGHT_DATABASE_URL` and the media/artifact paths, but the service read none of them, so the database sat outside the mounted volume and **every session was lost when the container was recreated**. Compose also lacked the now-required JWT secret. Both fixed. |
| **Security** | F-01, F-02, F-03, F-07, F-08, F-09, F-14 above. |

All three zero-for-unknown bugs lived in `any`-typed code that bypassed the `ZoneReading` discriminated union, the one type designed to make that mistake impossible. See [`docs/DESIGN_DECISIONS.md`](../DESIGN_DECISIONS.md) #1.

## Build and CI (audited items 1, 2, 3, 5, 6, 7)

- **Dependencies are declared** in `pyproject.toml` as `service` / `ml` / `dev` extras, derived from real imports. CI and Docker both use `pip install -e ".[service,dev]"`.
  - Added the missing **PyJWT** (the cause of all 5 collection errors) and **python-dotenv** (previously present only transitively).
  - Removed `pydantic-settings`, `structlog`, and `anyio`, which are never imported. Settled on **`httpx2`**.
  - The **Dockerfile was also missing PyJWT**, which would have crashed at import in production.
- **One pnpm version**, set by `packageManager`. Both `|| pnpm install` fallbacks are gone, so lockfile drift fails loudly.
- **The Makefile now works cross-platform** and calls the verify scripts. `make openapi` now uses `scripts/export_openapi.py`; the old inline command formatted JSON differently and would have corrupted the snapshot.
- **CI runs the same verify script** as local runs and the Stop hook.
- `utcnow()` was replaced with `datetime.now(timezone.utc)`. The suite is now free of deprecation warnings.

## Tests added: 93 → 346 backend, 38 → 66 frontend

These were prioritised by risk, not by which lines were easiest to cover. They cover path traversal (6 encodings), range streaming, the frame quality-state rules, the job lifecycle and crash recovery, retention cascade, Postgres URL normalisation (with no driver needed), token and RBAC denial, live route-table authorization, 11 Hypothesis invariants, and the `ReviewWorkspace` safety behaviour.

## Still open

All critical and high findings are closed, and so are the ones that were waiting on a decision. Full details are in [`FINDINGS.md`](FINDINGS.md).

- **F-12, resolved as policy.** A person standing exactly on an edge shared by two zones is counted in both zones. This matches the existing rule for overlapping zones; the alternatives either depend on zone declaration order or under-count a zone. The validator now warns about shared edges, and a spreadsheet column that labelled the sum of zone counts as "total visible people" was renamed. See [decision #4](../DESIGN_DECISIONS.md).
- **[MEDIUM] F-10:** the client re-derives counts itself. This belongs with the `App.tsx` refactor.
- **[LOW] F-11:** timeline tooltip gap handling has not been audited.

Also worth knowing:
- Added **`python-dotenv`** as a `service` dependency (needed for mypy strict).
- **Un-ignored `/AGENTS.md`**, which `.gitignore` treated as a private prompt. It has to be committed to work as the shared agent contract.
- Added `.mailmap` to merge duplicate contributor identities.
- Added 7 README screenshots and `web/scripts/capture-screenshots.mjs`, which regenerates them from the running app.
- [`REFACTOR_PLAN.md`](REFACTOR_PLAN.md) is a **proposal only** and has not been carried out.

## AI workspace

`AGENTS.md` (single source of truth) + `CLAUDE.md` + `web/AGENTS.md`, **7 skills**, **9 subagents**, **5 hooks** (each demonstrated firing), `.mcp.json` (package names checked against the registry; the archived GitHub/Postgres npm servers were swapped out), and `scripts/ai/{verify.sh,verify.ps1,changed_scope.py}`.

```bash
python -m venv .venv && .venv/bin/pip install -e ".[service,dev]"
cd web && pnpm install --frozen-lockfile && cd ..

bash scripts/ai/verify.sh --fast     # while iterating
bash scripts/ai/verify.sh --full     # before claiming done (same as CI)
python scripts/ai/changed_scope.py   # which checks the current diff needs
```

## Verification

```
$ bash scripts/ai/verify.sh --full
--- PASS: Forbidden binaries
--- PASS: Ruff
--- PASS: Mypy (strict)
--- PASS: Semantic lint
Required test coverage of 85% reached. Total coverage: 88.2%
346 passed
--- PASS: Pytest + coverage gate
--- PASS: Frontend install (frozen lockfile)
 Test Files  15 passed (15)
      Tests  66 passed (66)
--- PASS: Frontend check (tsc + vitest)
--- PASS: Frontend build
RESULT: PASS - all stages green
```
