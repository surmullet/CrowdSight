# AGENTS.md — CrowdSight

Single source of truth for AI agents (Codex, Cursor, Copilot, Gemini, Claude). Human-readable too.

## What this is

CrowdSight turns **recorded fixed-camera video** into YOLO person detections, then per-zone **visible counts**, trends, and an image-space heat map, with an operator review UI.
It is **experimental**: operational alerts are disabled and no site-specific accuracy is claimed.
Backend = FastAPI + SQLAlchemy + pydantic (Python >=3.10). Frontend = React 18 + Vite + TS + Tailwind + Zustand + React Query.

## Repo map

| Path | Responsibility |
|---|---|
| `src/crowdsight/service/api/` | FastAPI app, routers, deps, error envelope |
| `src/crowdsight/service/domain/` | Observation validator, aggregation, freshness, zones, models |
| `src/crowdsight/service/storage/` | SQLAlchemy models, DB engine/URL, media registry, proxy, retention |
| `src/crowdsight/service/jobs/` | Job manager + lifecycle/recovery |
| `src/crowdsight/service/pipeline/` | Decoder, model boundary, pipeline runner, **synthetic** detector |
| `src/crowdsight/service/analytics/` | Trends, peaks, summary, heat maps, exports |
| `src/crowdsight/detection/` | Model profile loader, detector/tracker adapter, applicability |
| `src/crowdsight/common/observations.py` | Shared observation serialization + quality checks |
| `contracts/v1/` | **Frozen-ish** per-frame producer JSON Schema + 6 fixtures |
| `contracts/app-v1/openapi.json` | App API snapshot — **generated**, snapshot-tested |
| `web/src/features/` | One folder per feature (wizard, jobs, player, zones, review, reports, sessions, timeline, model, auth, dev) |
| `web/src/shared/` | `api/client.ts`, i18n (EN+VI), geometry, state, ui |
| `web/src/contracts/api.ts` | **Generated** from openapi.json — never hand-edit |
| `tests/{unit,property,e2e}/` | Backend tests; `conftest.py` exposes the 6 contract fixtures |
| `scripts/semantic_lint.py` | Enforces domain language; config in `semantic_lint_config.json` |
| `scripts/ai/verify.{sh,ps1}` | The one verification entrypoint, mirrors CI |

## Exact commands

```bash
# Setup (backend)
python -m venv .venv
.venv/bin/pip install -e ".[service,dev]"        # Windows: .venv/Scripts/pip.exe

# Setup (frontend)
cd web && pnpm install --frozen-lockfile          # pnpm version comes from packageManager

# Run
make dev                 # uvicorn crowdsight.service.api.app:app --reload --port 8001
make web                 # vite dev server on :3000, proxies /api -> :8001

# Verify  (THE commands; hooks and CI call these)
bash scripts/ai/verify.sh --fast     # ruff + mypy + semantic lint + pytest -x
bash scripts/ai/verify.sh --full     # + coverage gate + tsc + vitest + web build
bash scripts/ai/verify.sh --py-min   # backend gates on Python 3.10 in Docker; run after dependency changes
pwsh scripts/ai/verify.ps1 --fast    # Windows equivalents
make check                           # cross-platform wrapper around verify
python scripts/ai/changed_scope.py   # which checks the current diff needs

# Contracts
make openapi             # regenerate contracts/app-v1/openapi.json
cd web && pnpm codegen:api   # regenerate web/src/contracts/api.ts from openapi.json
```

## Domain rules (verbatim — tests and `scripts/semantic_lint.py` enforce these)

- A count is **"visible detected people in an observed zone"**. It is **not** occupancy, attendance, capacity or density. UI copy is EN + VI (`web/src/shared/i18n/`).
- Frame quality is `VALID | PARTIAL | UNKNOWN | STALE`. `UNKNOWN`/`STALE` must **never** become a zero count.
- `confidence` is a **raw, uncalibrated score**. The heat map is `IMAGE_SPACE`, **never geographic**.
- Model profile/checkpoint/tracker SHA-256 hashes must be kept with persisted results.
- Clients must **never** pass arbitrary server filesystem paths.

Supporting detail:

- `VALID` = usable frame **and** `fully_observed_zones` covers every configured zone; a genuine zero is allowed.
- `PARTIAL` = count **only** IDs in `fully_observed_zones`; all other zones are unavailable.
- If no configured zone is fully observable -> `UNKNOWN`. `UNKNOWN`/`STALE` carry no detections and no zone counts.
- `registration_valid: false` -> geographic projection and people/m² density are **unavailable**.
- `frame_index` is zero-based; `media_time_s` is elapsed time in the source recording, not wall-clock.
- `bbox_xyxy` is original-frame pixels (right/bottom exclusive); `x,y` is the normalized bottom-centre anchor.

## Conventions

- **ruff**, line length 100, target py310. `ruff check src/crowdsight/service tests` must pass.
- **mypy strict** on `src/crowdsight/service` (0 errors). `detection/*` and `cv2` are excluded by config.
- Backend tests in `tests/{unit,property,e2e}/`; use `create_app()` + `TestClient` + temp SQLite, never a real DB.
- Frontend tests live **next to the feature**: `web/src/features/x/X.test.tsx`.
- EN and VI strings are added **together** in `web/src/shared/i18n/translations.ts`.
- Conventional commits (`feat:`, `fix:`, `chore:`, `docs:`, `test:`). Small, focused diffs.
- Don't reformat whole files or rename public APIs as a side effect.

## Never do

- Commit secrets/`.env*`, model weights (`.pt/.pth/.onnx`), or video (`.mp4/.avi/.mov`). CI fails on these.
- Run anything against a real `DATABASE_URL` or Supabase: no `load_supabase.*`, `test_db.bat`, `supabase_seeds/**`, nothing touching `supabase.co`.
- Run real model inference. Use `service/pipeline/synthetic.py` and the `contracts/v1/fixtures/`.
- Hand-edit `contracts/app-v1/openapi.json` or `web/src/contracts/api.ts` — regenerate them.
- Hand-edit `web/pnpm-lock.yaml` or `requirements/*.lock.txt`.
- Bypass hooks (`--no-verify`), `git push --force`, or `rm -rf` outside a temp dir.
- Change v1 contract semantics/field names, DB schema, or CI gates **without asking the maintainer first**.

## Definition of done

1. `scripts/ai/verify.sh --full` passes (ruff, mypy, semantic lint, coverage >=85%, tsc, vitest, build).
2. Tests were **added** for the change — and for a bug fix, the test failed *before* the fix.
3. If an API route or response model changed: `make openapi` + updated snapshot test + `pnpm codegen:api` + `client.ts` updated, and both sides tested.
4. If UI copy changed: EN **and** VI present, semantic lint green.
5. No forbidden file is staged.

## MCP servers (`.mcp.json`)

| Server | Use for | Default |
|---|---|---|
| `playwright` | Drive the Vite UI end-to-end: wizard, player, zone editor, role-based views. Replaces `scripts/test_browser_roles.js`. | enabled |
| `github` | Read CI runs/logs, open issues and the PR. (`gh` CLI works too.) | enabled |
| `context7` | Current docs for FastAPI, pydantic v2, SQLAlchemy 2, React Query v5, Vitest. | enabled |
| `postgres-readonly` | **Read-only**, local/dev DB only. Never a production or Supabase project. | **disabled** (see `docs/ai/MCP.md`) |

Secrets come only from `${ENV_VAR}` expansion — never commit a token. Setup, required env vars, and why the Postgres server stays off: [`docs/ai/MCP.md`](docs/ai/MCP.md).
