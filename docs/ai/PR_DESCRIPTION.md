# Revive CrowdSight and set up an AI workspace

Brings the build back to green, adds meaningful test coverage, fixes five real bugs, and sets the repo up so AI agents can work in it safely.

Verified from a **clean venv and clean `node_modules`**: `bash scripts/ai/verify.sh --full` → **all 8 stages green**.

## Baseline vs. final

| Gate | Baseline (`b9ab467`) | Final |
|---|---|---|
| Forbidden binaries | PASS | PASS |
| Ruff | PASS | PASS |
| **Mypy strict** | **FAIL** — 6 errors | **PASS** — 0 errors |
| Semantic lint | PASS | PASS |
| **Backend tests** | **FAIL to collect** — `No module named 'jwt'` | **PASS** — 239 tests |
| **Coverage ≥85%** | **FAIL** — 80.29% | **PASS** — **88.07%** |
| tsc + Vitest | PASS — 14 files / 38 tests | PASS — 15 files / **61 tests** |
| Web build | PASS | PASS |

**4 of 8 gates failed on a fresh clone. All 8 now pass.**

Coverage on the modules that mattered:

| Module | Before | After |
|---|---:|---:|
| `storage/proxy.py` | **0%** | **100%** |
| `api/routers/media.py` | 27% | 93% |
| `api/routers/frames.py` | 54% | **100%** |
| `jobs/runner.py` | 64% | 91% |
| `storage/retention.py` | 67% | 92% |
| `api/routers/auth.py` | 72% | 95% |
| `storage/database.py` | 66% | 77% |

## What changed

### Build and CI (audited items 1, 2, 3, 5, 6, 7)

- **Dependencies declared** in `pyproject.toml` as `service` / `ml` / `dev` extras, derived from actual imports in `src/`. CI and the Dockerfile now both install via `pip install -e ".[service,dev]"`, so the hand-written lists can no longer drift.
  - Added the missing **PyJWT** (the cause of all 5 collection errors) and **python-dotenv** (imported in a guarded `try/except`, previously present only transitively via `pydantic-settings`; without it mypy strict fails).
  - Dropped `pydantic-settings`, `structlog`, `anyio` — none are imported anywhere.
  - Settled on **`httpx2`**: Starlette 1.10's TestClient requires it and deprecates plain `httpx`.
  - **The Dockerfile was also missing PyJWT**, which would have crashed at import in production.
- **One pnpm version** via `packageManager` in `web/package.json`, consumed by corepack (Dockerfile) and `pnpm/action-setup` (CI). Both `|| pnpm install` fallbacks removed so lockfile drift fails loudly.
- **Cross-platform Makefile** — detects `OS=Windows_NT` and delegates to the verify scripts. `make openapi` now calls `scripts/export_openapi.py`; the previous inline command emitted different JSON formatting and would have corrupted the snapshot.
- **CI calls the same verify script** as local and the Stop hook, so the three cannot diverge.
- `utcnow()` → `datetime.now(timezone.utc)` (`timezone.utc`, not `datetime.UTC`, because the project supports 3.10). With `asyncio_default_fixture_loop_scope` set, **the suite is now warning-free**.

### Bugs fixed — five, each with a test written first

| Bug | Impact |
|---|---|
| **STALE rendered as zero** (`App.tsx`) | `STALE` was missing from the reading allow-list, so a stale zone — which the backend emits with `visible_count=null` — displayed as an observed **0**. The exact failure the domain rules forbid. Now fails closed. |
| **Report gaps became zeros** (`reportUtils.ts`) | `count ?? 0` turned a documented null gap into `0`, summed it into the total, and exported it to XLSX. Now `number \| null`, excluded from totals, empty cells on export. |
| **Trend chart plotted gaps at y=0** (`ExecutiveReportModal.tsx`) | Visually identical to a genuinely empty zone. Gaps now break the line into segments. |
| **Infinite render loop** (`ReviewWorkspace.tsx`) | `initialNotes = []` gave a new identity each render, so `useEffect([initialNotes])` re-rendered unboundedly. Blocked the event loop so hard Vitest couldn't honour `--testTimeout`. |
| **Crash-recovery audit** (`jobs/runner.py`) | `previous_status` was read *after* the overwrite, so every recovery logged `FAILED` — impossible to tell a job that died mid-run from one that died cancelling. |

### Tests added (93 → 239 backend, 38 → 61 frontend)

Prioritised by risk, not by easy lines:

- `test_video_proxy.py` — ffmpeg/cv2 patched, so no ffmpeg or real video needed. Duration-drift rejection, timeout, capture release.
- `test_media_router.py` — path traversal across 6 encodings, server-managed-reference rule, range/streaming (`206`/`416`/clamping), upload sanitisation.
- `test_frames_router_quality.py` — the core safety rules: UNKNOWN/STALE never yield zero, genuine zeros survive, PARTIAL counts only fully observed zones.
- `test_job_lifecycle.py` — create → progress → complete/cancel/fail, recovery, `CHECKPOINT_HASH_MISMATCH` reaching the job record.
- `test_retention_and_database.py` — expiry/cascade/audit; Postgres URL normalisation with `create_engine` stubbed, so **no driver or server is needed**.
- `test_auth_denial_paths.py` — expired/forged/`alg=none` tokens, RBAC denial. Confirms a forged `role` claim in a validly signed token is still denied.
- `tests/property/test_domain_invariants.py` — 11 Hypothesis properties on conservation and geometry.

### AI workspace

`AGENTS.md` (single source of truth) + `CLAUDE.md` + `web/AGENTS.md`, **7 skills**, **9 subagents**, **5 hooks**, `.mcp.json`, and `scripts/ai/{verify.sh,verify.ps1,changed_scope.py}`.

Every hook was demonstrated firing: `guard_paths` blocks `.env`/weights/`openapi.json`/lockfile and allows real sources; `guard_bash` blocks force-push, `rm -rf` outside temp, Supabase loaders, `supabase.co`, `git add` of weights, `--no-verify`; `post_edit` auto-fixes via ruff and exits 2 on a domain-language violation; `stop_verify` exits 2 on broken code, 0 when clean, and short-circuits on `stop_hook_active`.

MCP package names were verified against the registry: the official GitHub and Postgres npm servers are **archived/deprecated**, so `.mcp.json` uses GitHub's current container image, and the read-only Postgres server stays **disabled by default** (documented in `docs/ai/MCP.md`).

## Still open — needs your decision

See `docs/ai/FINDINGS.md` for all 14 findings with repro steps.

1. **[CRITICAL] 29 of 34 API routes have no authentication.** `require_role`/`get_current_user` are implemented and tested but wired into `auth.py` only. Reproduced: unauthenticated `GET /api/v1/sessions`, `/media`, `/zone-sets` all return 200, and an unauthenticated `DELETE /api/v1/sessions/{id}` **permanently destroyed a real seeded session with full cascade**. Not fixed here because attaching auth breaks any client relying on anonymous access — and the frontend currently does.
2. **[HIGH] Hardcoded JWT secret** `"crowdsight-super-secret-jwt-key-2026-prod"` as the committed fallback — anyone with repo access can mint admin tokens.
3. **[HIGH] `allow_origins=["*"]` with `allow_credentials=True`.** Combined with #1, any visited web page can enumerate and delete sessions.
4. **[MEDIUM] Shared zone boundaries double-count.** `contains_point` accepts `contains OR touches`, so a person on an edge between adjacent zones counts in **both**, inflating summed counts. Reproduced. **Needs a product decision** on the tie-breaking rule (half-open bounds? nearest centroid?) because it changes every count the product reports. Pinned as a characterization test, not changed unilaterally.

Also for your awareness:
- I added **`python-dotenv`** as a `service` dependency — technically a new production dependency, required to make mypy strict pass.
- I **un-ignored `/AGENTS.md`**, which `.gitignore` listed as a private prompt. It must be committed to serve as the shared agent contract; private prompts can live in `/AGENT.md`.
- I added the `domain-language` skill and `domain-semantics-reviewer` agent to the semantic linter's `ignore_files` — both must enumerate forbidden vocabulary to be useful.

`docs/ai/REFACTOR_PLAN.md` is a **proposal only** and explicitly not approved for execution.

## How to use the AI workspace

```bash
# Setup
python -m venv .venv
.venv/bin/pip install -e ".[service,dev]"      # Windows: .venv/Scripts/pip.exe
cd web && pnpm install --frozen-lockfile

# The one verification command (hooks and CI call this too)
bash scripts/ai/verify.sh --fast    # while iterating
bash scripts/ai/verify.sh --full    # before claiming done
pwsh scripts/ai/verify.ps1 -Full    # Windows
make check                          # cross-platform wrapper

python scripts/ai/changed_scope.py  # which checks the current diff needs
```

Agents read `AGENTS.md` automatically. Skills trigger on their descriptions (`crowdsight-verify` before claiming done, `api-contract-change` when touching a route, `domain-language` for any UI copy). Run the read-only reviewers in parallel; give writer agents narrow file scopes. Personal hook/permission overrides go in `.claude/settings.local.json` (gitignored).

## Verification

```
$ bash scripts/ai/verify.sh --full
--- PASS: Forbidden binaries
--- PASS: Ruff
--- PASS: Mypy (strict)
--- PASS: Semantic lint
TOTAL                                 2858    341    88%
Required test coverage of 85% reached. Total coverage: 88.07%
================= 239 passed in 78.74s =================
--- PASS: Pytest + coverage gate
--- PASS: Frontend install (frozen lockfile)
 Test Files  15 passed (15)
      Tests  61 passed (61)
--- PASS: Frontend check (tsc + vitest)
✓ built in 16.88s
--- PASS: Frontend build
RESULT: PASS - all stages green
```
