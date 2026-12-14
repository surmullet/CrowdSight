---
name: backend-testing
description: Use when writing or fixing Python tests for CrowdSight under tests/. Covers conftest fixtures, create_app() with TestClient, temp SQLite setup, the synthetic detector, Hypothesis property patterns, and testing the job runner without real video.
---

# Backend testing

Layout: `tests/unit/` (most), `tests/property/` (Hypothesis invariants), `tests/e2e/` (synthetic pipeline). `pytest.ini_options` sets `asyncio_mode = "auto"`, so `async def` tests need no decorator.

## Hard rules

- **Never** touch a real database or `DATABASE_URL`, and never run the Supabase loaders. In-memory or `tmp_path` SQLite only.
- **Never** run real model inference or decode real video. Use `service/pipeline/synthetic.py` and the `contracts/v1` fixtures.
- For a bug fix, **write the failing test first** and show it failing before the fix.

## App + DB fixture (copy this)

The canonical pattern, from `tests/unit/test_auth_rbac.py`:

```python
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from crowdsight.service.api.app import create_app
from crowdsight.service.api.deps import get_db
from crowdsight.service.auth.security import seed_default_users_if_empty
from crowdsight.service.storage.models import Base


@pytest.fixture
def client() -> TestClient:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,          # required: one shared in-memory DB
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_default_users_if_empty(session)

    app = create_app()                  # always the factory, never the module-level `app`

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)
```

- `StaticPool` + `check_same_thread=False` keeps a single in-memory DB across connections. Without it, each connection gets an empty database.
- Use `tmp_path` instead of `:memory:` when the test needs a real file (retention, proxy, media paths).
- Seeded users: `admin` / `admin123` (role `ADMIN`). Log in via `POST /api/v1/auth/login`, then send `Authorization: Bearer <token>`.

## Contract fixtures

`tests/conftest.py` already provides session-scoped fixtures — just request them:

```python
def test_unknown_never_counts_zero(fixture_unknown: dict[str, Any]) -> None: ...
def test_all_qualities(all_six_fixtures: list[tuple[str, dict[str, Any]]]) -> None: ...
```

Available: `schema_path`, `schema_dict`, `fixture_valid`, `fixture_zero`, `fixture_partial`, `fixture_unknown`, `fixture_stale`, `fixture_tracked`, `all_six_fixtures`. Deep-copy before mutating a session-scoped dict.

## Job runner without real video

Drive `jobs/runner.py` through the synthetic detector and a fake/short frame source — never a real file. Cover the whole lifecycle: **create -> progress -> complete**, plus **cancel**, **fail**, and **recovery after restart** (see `tests/unit/test_job_runner_recovery.py`). Assert on persisted job state, not just the return value, and assert that failures produce actionable error states rather than silent zero counts.

## Hypothesis property tests

Put invariants in `tests/property/` (see `test_aggregation_properties.py`):

```python
from hypothesis import given, strategies as st

@given(counts=st.lists(st.integers(min_value=0, max_value=500), min_size=1))
def test_aggregate_never_negative(counts: list[int]) -> None:
    ...
```

Good invariants here: aggregation never yields a negative count; `UNKNOWN`/`STALE` never produce a numeric count; `PARTIAL` counts exactly the fully observed zones; zone geometry containment is stable under valid polygon transforms; trend buckets preserve totals.

Keep strategies bounded so the suite stays fast, and prefer `@given` over loops for geometry/aggregation edges.

## Typing and style

- Tests are type-annotated (`-> None` on every test) — ruff checks `tests/` too, and `from __future__ import annotations` is the house style.
- mypy strict runs on `src/crowdsight/service` only, not on `tests/`.
- Name tests for the behaviour: `test_unknown_quality_does_not_yield_zero_count`.

## Verify

```bash
.venv/Scripts/python.exe -m pytest tests/unit/test_x.py -v           # one file
bash scripts/ai/verify.sh --fast --no-web                            # iterating
bash scripts/ai/verify.sh --full                                     # coverage gate
```
