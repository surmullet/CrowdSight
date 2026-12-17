# CrowdSight

**Recorded fixed-camera video → per-zone counts of visible people, with explicit "unavailable" states.**

CrowdSight processes a recorded video with a YOLO person detector, aggregates detections into named image-space zones, and shows an operator replay with count trends and a relative heat map. It is an **experimental** system: operational alerts are disabled and no site-specific accuracy is claimed.

The unusual part of this project is what it *refuses* to do. A count here means "visible detected people in an observed zone" — nothing broader. When evidence is missing, the system says so rather than reporting zero. That rule is enforced by the type system, by a custom CI linter, and by property-based tests.

> **Why it is built this way:** a held-out diagnostic showed the detector finding **9 people against 651 annotated person locations**. The guardrails below exist because of that number, not in spite of it. The reasoning behind each one is in **[docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md)**.

![Operator review workspace: replay with person boxes, two image-space zones, and per-zone visible counts](docs/images/review-workspace.png)

**Missing evidence is never shown as zero.** The same two zones in three frame states:

| Fully observed, nobody there | Partially observed | No usable evidence |
|---|---|---|
| ![VALID frame: both zones show an affirmative 0, marked fully observed](docs/images/state-valid-zero.png) | ![PARTIAL frame: one zone counts 8, the obscured zone shows count unavailable](docs/images/state-partial.png) | ![UNKNOWN frame: both zones show no reliable observation, with no number](docs/images/state-unknown.png) |
| `VALID` — a genuine **0** | `PARTIAL` — counts only the observed zone | `UNKNOWN` — **no number at all** |

```
┌─────────────┐   BGR frames    ┌──────────────┐   detections   ┌─────────────────┐
│   Decoder   │ ──────────────► │   Detector   │ ─────────────► │   Zone          │
│  (OpenCV)   │  frame_index,   │   adapter    │  bbox + raw    │   aggregation   │
└─────────────┘  media_time_s   │ (YOLO11s)    │  score         │ (shapely)       │
                                └──────────────┘                └────────┬────────┘
                                                                         │
                     ┌───────────────────────────────────────────────────┘
                     ▼                      per-frame v1 observation
          ┌─────────────────────┐   + provenance hashes   ┌──────────────────────┐
          │  FastAPI service    │ ◄─────────────────────► │  SQLAlchemy storage  │
          │  JWT + RBAC         │                         │  SQLite / Postgres   │
          └──────────┬──────────┘                         └──────────────────────┘
                     │  app-v1 OpenAPI (snapshot-tested) → generated TS client
                     ▼
          ┌─────────────────────┐
          │  React operator UI  │  replay · zone counts · trends · IMAGE_SPACE heat map
          └─────────────────────┘
```

## Quickstart

Runs with a **synthetic detector** and bundled contract fixtures — no model weights or video needed.

```bash
git clone https://github.com/surmullet/CrowdSight && cd CrowdSight

python -m venv .venv
.venv/bin/pip install -e ".[service,dev]"        # Windows: .venv\Scripts\pip.exe
.venv/bin/python -m uvicorn crowdsight.service.api.app:app --port 8001

cd web && pnpm install --frozen-lockfile && pnpm dev   # → http://localhost:3000
```

Default development login is `admin` / `admin123`. Those demo accounts exist **only in development**. Copy `.env.example` to `.env` before deploying anywhere real: in production the service **refuses to start** without a JWT signing key, and it creates no demo accounts (set `CROWDSIGHT_ADMIN_PASSWORD` to bootstrap one admin).

Verify everything the way CI does:

```bash
bash scripts/ai/verify.sh --full     # ruff, mypy strict, semantic lint, pytest+coverage, tsc, vitest, build
```

## The domain rules

These are the product's safety contract, enforced mechanically rather than by convention:

| Frame quality | Meaning | Zone-count behaviour |
|---|---|---|
| `VALID` | Usable frame, every configured zone fully observed | A real count, **including a genuine zero** |
| `PARTIAL` | Only some zones fully observed | Count **only** those zones; others are unavailable |
| `UNKNOWN` | Unreadable, failed, or unusable observation | **No count.** Never zero. |
| `STALE` | Evidence older than the freshness policy | **No count.** Never zero. |

Plus: `confidence` is a raw, uncalibrated detector score (never shown as a percentage); heat maps are `IMAGE_SPACE` and never geographic; people-per-m² requires calibration that does not exist, so it stays unavailable; and model profile / checkpoint / tracker SHA-256 hashes are persisted alongside every result.

**How these are enforced** — five independent layers, because one type cannot protect data crossing a process boundary:

| Layer | Mechanism |
|---|---|
| **Types** | `ZoneReading` is a discriminated union whose non-`COUNTED` variants have **no `count` field at all**, making a zero-for-missing-evidence *unrepresentable* in correctly-typed code |
| **Schema** | The v1 observation model rejects an `UNKNOWN`/`STALE` frame carrying detections, at construction time |
| **Database** | A `CHECK` constraint ties `visible_count` to `availability` |
| **Export** | CSV writes an empty cell, never `0`, when a zone is not counted |
| **CI** | [`scripts/semantic_lint.py`](scripts/semantic_lint.py) fails the build on forbidden terminology in **English and Vietnamese** |
| **Property tests** | Hypothesis checks invariants over generated inputs: counts are never negative, no detection is dropped, unavailable never becomes a number |

This is not theoretical. The audit found **three** zero-for-unknown bugs — and all three lived in `any`-typed code that had escaped the union. See [design decision #1](docs/DESIGN_DECISIONS.md#1-an-unavailable-count-is-not-zero--and-the-type-system-enforces-it).

## What's inside

| Area | Path |
|---|---|
| Observation contract (JSON Schema + 6 fixtures) | [`contracts/v1/`](contracts/v1/README.md) |
| App API (generated, snapshot-tested) | [`contracts/app-v1/openapi.json`](contracts/app-v1/openapi.json) |
| Detector / tracker adapter | [`src/crowdsight/detection/adapter.py`](src/crowdsight/detection/adapter.py) |
| Zone aggregation, freshness, validation | [`src/crowdsight/service/domain/`](src/crowdsight/service/domain/) |
| API, auth/RBAC, jobs, storage, analytics | [`src/crowdsight/service/`](src/crowdsight/service/) |
| React operator UI | [`web/src/features/`](web/src/features/) |
| Model evaluation tooling | [`scripts/`](scripts/) |

**Stack** — Python 3.10+, FastAPI, SQLAlchemy 2, pydantic v2, shapely, OpenCV · React 18, TypeScript (strict), Vite, Tailwind, Zustand, React Query · pytest + Hypothesis, Vitest + Testing Library

**Quality gates** — 320 backend tests at 88% coverage, 61 frontend tests, `mypy --strict` clean, and a CI check that fails if model weights or video are ever committed.

## Honest model evaluation

The detector is a YOLO11s checkpoint fine-tuned on Plaza and VisDrone. On a **held-out fixed-camera diagnostic it detected 9 people against 651 annotated person locations across 153 frames** — a severe undercount on crowded external scenes.

That result is why the system is built the way it is. Rather than quietly shipping the model, it is pinned at `EXPERIMENTAL_NO_APPROVAL`, operational alerts fail closed, and the UI surfaces model identity and applicability status to the operator.

![Model status: profile and checkpoint SHA-256 hashes, the raw uncalibrated score threshold, and the EXPERIMENTAL_NO_APPROVAL gate](docs/images/model-status.png) Upstream source independence is unresolved, so no Vietnam-site performance is claimed. See [`TEAMMATE_HANDOFF.md`](TEAMMATE_HANDOFF.md) for the full evaluation record and the evidence gate that would have to pass before operational use.

## Engineering notes

- **[`DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md)** — the seven decisions that shaped the system, each with the options considered, the choice, and what it cost
- [`ai/BASELINE.md`](docs/ai/BASELINE.md) — reproducible audit of what passed and failed before the revival pass
- [`ai/FINDINGS.md`](docs/ai/FINDINGS.md) — 14 triaged findings with severity, `file:line`, and reproduction steps
- [`ai/REFACTOR_PLAN.md`](docs/ai/REFACTOR_PLAN.md) — staged plan for splitting the oversized modules (proposal, not executed)

A representative example: Hypothesis found that zone containment accepts `contains() or touches()`, so a person standing exactly on a boundary between adjacent zones is counted in **both** zones. It was first pinned in a test and escalated rather than silently "fixed", because every tie-break rule changes what a count means. It was then decided as policy, consistent with the existing rule for overlapping zones. The validator now warns about shared edges, and a spreadsheet column that called the sum of zone counts "total visible people" was relabelled. See [decision #4](docs/DESIGN_DECISIONS.md#4-a-boundary-double-count-escalated-first-and-then-decided-as-policy).

## Contributors

Two-person university project.

| | Scope |
|---|---|
| **[@surmullet](https://github.com/surmullet)** (Lê Việt Hoàng) | AI/ML workstream — model evaluation and selection, the v1 observation contract and fixtures, detector/tracker adapter boundary, domain invariants and the semantic linter. Later led a repo-wide revival pass: dependency and CI repair, coverage 80% → 88%, and the security audit in `FINDINGS.md`. |
| **[@QuocThang1302](https://github.com/QuocThang1302)** (Đinh Phan Quốc Thắng) | Application workstream — FastAPI service, video pipeline, storage and retention, and the React operator UI. |

## License

[MIT](LICENSE)
